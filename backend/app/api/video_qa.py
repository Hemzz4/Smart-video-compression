import os
import glob
import json
import uuid
import aiofiles
from typing import List, Optional, Dict, Any
from pydantic import BaseModel
from fastapi import APIRouter, UploadFile, File, Form, HTTPException, Query
from fastapi.responses import FileResponse

from ..config import settings
from ..utils.logger import logger
from ..utils.validation import is_safe_filename, validate_upload_file, validate_url
from ..services.nvidia_video_ai import (
    extract_qa_frames,
    ask_nvidia_vision,
    format_seconds,
    resolve_vision_model,
    DEFAULT_FAST_VISION_MODEL,
    DEFAULT_FLAGSHIP_VISION_MODEL,
    DEFAULT_OMNI_VISION_MODEL,
)
from ..services.video_downloader import download_video
from ..jobs import manager

router = APIRouter()

STORAGE_BASE = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../storage/video_qa"))
os.makedirs(STORAGE_BASE, exist_ok=True)


class ChatRequest(BaseModel):
    session_id: str
    message: str
    history: Optional[List[Dict[str, str]]] = None
    api_key: Optional[str] = None
    model: Optional[str] = None


class SaveKeyRequest(BaseModel):
    api_key: str


class UrlQAUrlRequest(BaseModel):
    url: str


def get_session_dir(session_id: str) -> str:
    # Sanitize session_id to prevent directory traversal
    safe_id = "".join([c for c in session_id if c.isalnum() or c in "-_"])
    return os.path.join(STORAGE_BASE, safe_id)


def _resolve_job_file(file_path: Optional[str]) -> Optional[str]:
    if not file_path:
        return None
    if os.path.isabs(file_path) and os.path.exists(file_path):
        return file_path
    if os.path.exists(file_path):
        return os.path.abspath(file_path)
    clean_path = file_path.replace("../", "").replace("..\\", "")
    candidates = [
        os.path.abspath(os.path.join(os.path.dirname(__file__), "../../..", clean_path)),
        os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../storage", clean_path.replace("storage/", "").replace("storage\\", ""))),
    ]
    for cand in candidates:
        if os.path.exists(cand):
            return cand
    return None


def load_session(session_id: str) -> Optional[Dict[str, Any]]:
    session_dir = get_session_dir(session_id)
    session_file = os.path.join(session_dir, "session.json")
    if os.path.exists(session_file):
        try:
            with open(session_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.error(f"Error reading session {session_id}: {e}")

    # Check if session_id is an existing compression job
    job = manager.get_job(session_id)
    if job:
        video_file = _resolve_job_file(job.input_file) or _resolve_job_file(job.output_file)
        if not video_file:
            cand_default = os.path.abspath(os.path.join(os.path.dirname(__file__), f"../../../storage/jobs/{session_id}/input.mp4"))
            if os.path.exists(cand_default):
                video_file = cand_default

        if video_file and os.path.exists(video_file):
            job_dir = os.path.dirname(video_file)
            qa_dir = os.path.join(job_dir, "qa_frames")
            
            # Find frames in qa_frames or job_dir
            frame_files = sorted(glob.glob(os.path.join(qa_dir, "qa_frame_*.jpg")))
            if not frame_files:
                frame_files = sorted(glob.glob(os.path.join(job_dir, "frame_*.jpg")))

            frames = []
            for i, fp in enumerate(frame_files):
                frames.append({
                    "index": i,
                    "filename": os.path.basename(fp),
                    "filepath": fp,
                    "timestamp": float(i * 5),
                    "timestamp_formatted": format_seconds(float(i * 5)),
                    "size_bytes": os.path.getsize(fp)
                })

            meta = job.metadata or {}
            duration = float(meta.get("duration", 0) or 0)
            return {
                "session_id": session_id,
                "filename": meta.get("filename") or os.path.basename(video_file),
                "filepath": video_file,
                "metadata": meta,
                "duration": duration,
                "duration_formatted": format_seconds(duration),
                "resolution": meta.get("resolution", "1920x1080"),
                "frames": frames,
                "history": []
            }

    return None


def save_session(session_data: Dict[str, Any]):
    session_id = session_data["session_id"]
    session_dir = get_session_dir(session_id)
    os.makedirs(session_dir, exist_ok=True)
    session_file = os.path.join(session_dir, "session.json")
    with open(session_file, "w", encoding="utf-8") as f:
        json.dump(session_data, f, indent=2)


@router.get("/config")
async def get_config():
    """Returns NVIDIA configuration state and model options."""
    configured_key = settings.nvidia_api_key or os.environ.get("NVIDIA_API_KEY", "")
    has_key = bool(configured_key.strip())
    masked_key = ""
    if has_key:
        clean = configured_key.strip()
        masked_key = clean[:7] + "..." + clean[-4:] if len(clean) > 12 else "configured"

    return {
        "has_nvidia_key": has_key,
        "masked_key": masked_key,
        "default_model": resolve_vision_model(settings.nvidia_model),
        "available_models": [
            {
                "id": DEFAULT_FLAGSHIP_VISION_MODEL,
                "name": "Nemotron 3.5 Super VL 120B",
                "tag": "Flagship Vision",
                "description": "NVIDIA flagship vision-language model for deep multimodal reasoning and keyframe analysis."
            },
            {
                "id": DEFAULT_FAST_VISION_MODEL,
                "name": "Nemotron 3.5 Bolt E4B",
                "tag": "Recommended (Fast)",
                "description": "Fast multimodal model with lower latency for agile video keyframe inspection."
            },
            {
                "id": DEFAULT_OMNI_VISION_MODEL,
                "name": "Nemotron 3 Nano Omni 30B",
                "tag": "Balanced Omni",
                "description": "Balanced omni multimodal reasoning model for technical and conceptual queries."
            }
        ]
    }


@router.post("/save-key")
async def save_api_key(payload: SaveKeyRequest):
    """Save NVIDIA API Key into .env and runtime settings."""
    key = payload.api_key.strip()
    if not key:
        raise HTTPException(status_code=400, detail="API key cannot be empty.")

    # Update in-memory settings
    settings.nvidia_api_key = key
    os.environ["NVIDIA_API_KEY"] = key

    # Persist to .env file
    env_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../.env"))
    try:
        content = ""
        if os.path.exists(env_path):
            with open(env_path, "r", encoding="utf-8") as f:
                content = f.read()

        lines = content.splitlines()
        found = False
        new_lines = []
        for line in lines:
            if line.startswith("NVIDIA_API_KEY="):
                new_lines.append(f"NVIDIA_API_KEY={key}")
                found = True
            else:
                new_lines.append(line)

        if not found:
            new_lines.append(f"NVIDIA_API_KEY={key}")

        with open(env_path, "w", encoding="utf-8") as f:
            f.write("\n".join(new_lines) + "\n")

        return {
            "success": True,
            "message": "NVIDIA API Key saved successfully to server configuration!"
        }
    except Exception as e:
        logger.error(f"Failed to save NVIDIA API Key to .env: {e}")
        return {
            "success": True,
            "message": "Key updated in current session, but writing to .env encountered an issue."
        }


@router.post("/upload")
async def upload_video_for_qa(
    file: UploadFile = File(...)
):
    """
    Upload any video file to start an instant Video Q&A session.
    Extracts representative frames and metadata immediately without running compression.
    """
    if not is_safe_filename(file.filename):
        raise HTTPException(status_code=400, detail="Invalid filename format.")

    # Determine size
    file.file.seek(0, 2)
    file_size = file.file.tell()
    file.file.seek(0)

    ext = validate_upload_file(file.filename, file_size, file.content_type)
    session_id = str(uuid.uuid4())
    session_dir = get_session_dir(session_id)
    os.makedirs(session_dir, exist_ok=True)

    video_filepath = os.path.join(session_dir, f"video.{ext}")

    try:
        async with aiofiles.open(video_filepath, "wb") as out_file:
            while chunk := await file.read(1024 * 1024):
                await out_file.write(chunk)
    except Exception as e:
        logger.error(f"Failed to write uploaded video: {e}")
        raise HTTPException(status_code=500, detail="Failed to save video on server.")

    # Extract frames & metadata
    frames_dir = os.path.join(session_dir, "frames")
    try:
        extraction_result = await extract_qa_frames(video_filepath, frames_dir, target_frame_count=8)
    except Exception as e:
        logger.error(f"Frame extraction failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to extract video frames: {str(e)}")

    metadata = extraction_result.get("metadata", {})
    frames = extraction_result.get("frames", [])

    # Format frames for response
    formatted_frames = []
    for f in frames:
        formatted_frames.append({
            "index": f["index"],
            "filename": f["filename"],
            "timestamp": f["timestamp"],
            "timestamp_formatted": f["timestamp_formatted"],
            "url": f"/api/video-qa/frame/{session_id}/{f['filename']}"
        })

    session_data = {
        "session_id": session_id,
        "filename": file.filename,
        "filepath": video_filepath,
        "metadata": metadata,
        "duration": metadata.get("duration", 0),
        "duration_formatted": extraction_result.get("duration_formatted", "00:00"),
        "resolution": metadata.get("resolution", "1920x1080"),
        "fps": metadata.get("fps", 30),
        "frames": frames,
        "formatted_frames": formatted_frames,
        "history": []
    }

    save_session(session_data)

    return {
        "session_id": session_id,
        "filename": file.filename,
        "duration": metadata.get("duration", 0),
        "duration_formatted": session_data["duration_formatted"],
        "resolution": session_data["resolution"],
        "fps": session_data["fps"],
        "video_url": f"/api/video-qa/video/{session_id}",
        "frames": formatted_frames
    }


@router.post("/url")
async def import_url_for_qa(payload: UrlQAUrlRequest):
    """
    Import video from YouTube or direct URL for instant Video Q&A session.
    """
    url = payload.url.strip()
    validate_url(url)

    session_id = str(uuid.uuid4())
    session_dir = get_session_dir(session_id)
    os.makedirs(session_dir, exist_ok=True)

    try:
        video_filepath = await download_video(url, session_dir, session_id)
    except Exception as e:
        logger.error(f"Failed to download video from URL {url}: {e}")
        raise HTTPException(status_code=400, detail=f"Could not download video: {str(e)}")

    # Extract frames & metadata
    frames_dir = os.path.join(session_dir, "frames")
    try:
        extraction_result = await extract_qa_frames(video_filepath, frames_dir, target_frame_count=8)
    except Exception as e:
        logger.error(f"Frame extraction failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to extract video frames: {str(e)}")

    metadata = extraction_result.get("metadata", {})
    frames = extraction_result.get("frames", [])

    formatted_frames = []
    for f in frames:
        formatted_frames.append({
            "index": f["index"],
            "filename": f["filename"],
            "timestamp": f["timestamp"],
            "timestamp_formatted": f["timestamp_formatted"],
            "url": f"/api/video-qa/frame/{session_id}/{f['filename']}"
        })

    session_data = {
        "session_id": session_id,
        "filename": os.path.basename(video_filepath),
        "filepath": video_filepath,
        "metadata": metadata,
        "duration": metadata.get("duration", 0),
        "duration_formatted": extraction_result.get("duration_formatted", "00:00"),
        "resolution": metadata.get("resolution", "1920x1080"),
        "fps": metadata.get("fps", 30),
        "frames": frames,
        "formatted_frames": formatted_frames,
        "history": []
    }

    save_session(session_data)

    return {
        "session_id": session_id,
        "filename": session_data["filename"],
        "duration": metadata.get("duration", 0),
        "duration_formatted": session_data["duration_formatted"],
        "resolution": session_data["resolution"],
        "fps": session_data["fps"],
        "video_url": f"/api/video-qa/video/{session_id}",
        "frames": formatted_frames
    }


@router.post("/chat")
async def chat_with_video(payload: ChatRequest):
    """
    Ask a question about the video using NVIDIA Vision API.
    """
    session = load_session(payload.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Video Q&A session not found.")

    frames = session.get("frames", [])
    valid_frames = [f for f in frames if os.path.exists(f.get("filepath", ""))]
    if not valid_frames:
        video_file = session.get("filepath")
        if not (video_file and os.path.exists(video_file)):
            for candidate in [
                os.path.abspath(os.path.join(STORAGE_BASE, payload.session_id, session.get("filename", "input.mp4"))),
                os.path.abspath(os.path.join(STORAGE_BASE, "..", "jobs", payload.session_id, session.get("filename", "input.mp4"))),
                os.path.abspath(os.path.join(STORAGE_BASE, "..", "jobs", payload.session_id, "input.mp4")),
                os.path.abspath(os.path.join(STORAGE_BASE, "..", "uploads", session.get("filename", "input.mp4")))
            ]:
                if os.path.exists(candidate):
                    video_file = candidate
                    break
        if video_file and os.path.exists(video_file):
            qa_dir = os.path.join(STORAGE_BASE, payload.session_id, "frames")
            qa_res = await extract_qa_frames(video_file, qa_dir, target_frame_count=8)
            if qa_res.get("frames"):
                frames = qa_res["frames"]
                session["frames"] = frames
                session["filepath"] = video_file
                save_session(session)

    if not frames:
        raise HTTPException(status_code=400, detail="No frames available for this video.")

    raw_history = payload.history or session.get("history", [])
    history = [h for h in raw_history if "NVIDIA API Error" not in h.get("content", "") and "API Error" not in h.get("content", "")]

    try:
        result = await ask_nvidia_vision(
            frames=frames,
            message=payload.message,
            video_metadata=session.get("metadata"),
            conversation_history=history,
            api_key=payload.api_key,
            model=payload.model
        )

        # Update and save session conversation history
        session_history = session.get("history", [])
        session_history.append({"role": "user", "content": payload.message})
        session_history.append({"role": "assistant", "content": result["response"]})
        session["history"] = session_history
        save_session(session)

        return {
            "response": result["response"],
            "model": result.get("model"),
            "frames_count": result.get("frames_count", len(frames))
        }

    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except RuntimeError as re:
        raise HTTPException(status_code=502, detail=str(re))
    except Exception as e:
        logger.error(f"Unexpected chat error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error querying NVIDIA API: {str(e)}")


@router.get("/sessions")
async def list_sessions():
    """List recent video Q&A sessions."""
    sessions = []
    if os.path.exists(STORAGE_BASE):
        for entry in os.listdir(STORAGE_BASE):
            session_file = os.path.join(STORAGE_BASE, entry, "session.json")
            if os.path.exists(session_file):
                try:
                    with open(session_file, "r", encoding="utf-8") as f:
                        data = json.load(f)
                        sessions.append({
                            "session_id": data.get("session_id"),
                            "filename": data.get("filename"),
                            "duration_formatted": data.get("duration_formatted"),
                            "resolution": data.get("resolution"),
                            "history_count": len(data.get("history", []))
                        })
                except Exception:
                    pass
    return {"sessions": sessions}


@router.get("/session/{session_id}")
async def get_session_details(session_id: str):
    """Retrieve full details of an active session including frames and chat history."""
    session = load_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")

    formatted_frames = []
    for f in session.get("frames", []):
        formatted_frames.append({
            "index": f.get("index", 0),
            "filename": f.get("filename"),
            "timestamp": f.get("timestamp", 0),
            "timestamp_formatted": f.get("timestamp_formatted", "00:00"),
            "url": f"/api/video-qa/frame/{session_id}/{f.get('filename')}"
        })

    return {
        "session_id": session_id,
        "filename": session.get("filename"),
        "duration": session.get("duration", 0),
        "duration_formatted": session.get("duration_formatted", "00:00"),
        "resolution": session.get("resolution", "1920x1080"),
        "fps": session.get("fps", 30),
        "video_url": f"/api/video-qa/video/{session_id}",
        "frames": formatted_frames,
        "history": session.get("history", [])
    }


@router.get("/frame/{session_id}/{frame_name}")
async def get_frame_image(session_id: str, frame_name: str):
    """Serve a frame image."""
    # Check session directory
    session_dir = get_session_dir(session_id)
    frame_path = os.path.join(session_dir, "frames", frame_name)
    if os.path.exists(frame_path):
        return FileResponse(frame_path, media_type="image/jpeg")

    # Check direct in session_dir
    alt_path = os.path.join(session_dir, frame_name)
    if os.path.exists(alt_path):
        return FileResponse(alt_path, media_type="image/jpeg")

    # Check compression job directory and qa_frames
    cand_frame_dirs = [
        os.path.abspath(os.path.join(os.path.dirname(__file__), f"../../../storage/jobs/{session_id}")),
        os.path.abspath(os.path.join(os.path.dirname(__file__), f"../../../storage/jobs/{session_id}/qa_frames"))
    ]
    for d in cand_frame_dirs:
        cand_p = os.path.join(d, frame_name)
        if os.path.exists(cand_p):
            return FileResponse(cand_p, media_type="image/jpeg")

    raise HTTPException(status_code=404, detail="Frame not found.")


@router.get("/video/{session_id}")
async def get_video_stream(session_id: str):
    """Serve video file for playback."""
    session = load_session(session_id)
    if session and "filepath" in session and os.path.exists(session["filepath"]):
        return FileResponse(session["filepath"], media_type="video/mp4")

    # Check jobs directory
    job = manager.get_job(session_id)
    if job:
        video_file = _resolve_job_file(job.input_file) or _resolve_job_file(job.output_file)
        if video_file and os.path.exists(video_file):
            return FileResponse(video_file, media_type="video/mp4")

    raise HTTPException(status_code=404, detail="Video file not found.")
