import os
import asyncio
import base64
from typing import Optional
from pydantic import BaseModel
from fastapi import APIRouter, HTTPException
import google.generativeai as genai
from ..jobs import manager
from ..config import settings
from ..utils.logger import logger
from ..services.nvidia_video_ai import ask_nvidia_vision

router = APIRouter()

class ChatRequest(BaseModel):
    message: str
    provider: Optional[str] = "nvidia"
    api_key: Optional[str] = None
    model: Optional[str] = None

def encode_image(image_path):
    with open(image_path, "rb") as image_file:
        return base64.b64encode(image_file.read()).decode('utf-8')

@router.post("/chat/{job_id}")
async def chat_with_video(job_id: str, payload: ChatRequest):
    job = manager.get_job(job_id)
    if not job or not job.metadata:
        raise HTTPException(status_code=404, detail="Job or metadata not found.")

    # 1. Obtain rich multi-timestamp timeline frames across the video
    frame_objs = []
    job_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), f"../../../storage/jobs/{job_id}"))
    qa_dir = os.path.join(job_dir, "qa_frames")
    
    video_file = job.input_file if (job.input_file and os.path.exists(job.input_file)) else job.output_file
    if video_file and not os.path.isabs(video_file):
        video_file = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", video_file))

    if video_file and os.path.exists(video_file):
        try:
            from ..services.nvidia_video_ai import extract_qa_frames
            qa_res = await extract_qa_frames(video_file, qa_dir, target_frame_count=8)
            frame_objs = qa_res.get("frames", [])
        except Exception as ef:
            logger.warning(f"Could not extract multi-sample QA frames: {ef}")

    # Fallback to representative_frames from scene analysis
    if not frame_objs:
        scene_analysis = job.metadata.get("scene_analysis", {})
        frames = scene_analysis.get("representative_frames", [])
        if not frames:
            raise HTTPException(status_code=404, detail="No representative frames available for this video.")
        for i, fp in enumerate(frames):
            frame_objs.append({
                "index": i,
                "filename": os.path.basename(fp),
                "filepath": fp,
                "timestamp": float(i * 5),
                "timestamp_formatted": f"00:{i*5:02d}"
            })

    nvidia_key = (payload.api_key or "").strip() or settings.nvidia_api_key.strip() or os.environ.get("NVIDIA_API_KEY", "").strip()

    # Use NVIDIA API if requested or key is available
    if payload.provider == "nvidia" or nvidia_key:
        if nvidia_key:
            try:
                result = await ask_nvidia_vision(
                    frames=frame_objs,
                    message=payload.message,
                    video_metadata=job.metadata,
                    api_key=nvidia_key,
                    model=payload.model or settings.nvidia_model
                )
                return {
                    "response": result["response"],
                    "model": result.get("model", settings.nvidia_model),
                    "provider": "nvidia"
                }
            except Exception as nvidia_err:
                logger.error(f"NVIDIA Chat API Error: {nvidia_err}", exc_info=True)
                # If Gemini is configured, allow fallback with warning
                if not settings.gemini_keys_list:
                    msg = str(nvidia_err)
                    detail = msg if msg.startswith("NVIDIA API Error") else f"NVIDIA API Error: {msg}"
                    raise HTTPException(status_code=500, detail=detail)
                logger.info("Falling back to Gemini API...")

    # Fallback / Gemini provider
    keys = settings.gemini_keys_list
    if not keys:
        raise HTTPException(
            status_code=500, 
            detail="Neither NVIDIA API key nor Gemini API key is configured. Please provide an NVIDIA API key."
        )

    try:
        prompt = (
            "You are an expert Educational and Conceptual Video Intelligence AI. "
            "I am providing you with sequentially sampled frames from a video. "
            "Your primary task is to explain the CONCEPTS, topics, formulas, equations, code, or ideas being taught or presented in this video. "
            "Do not merely describe visual appearances like clothing or furniture; read the text and board writing, identify the subject matter (e.g. algorithms, math, science, tutorials), "
            "and provide an in-depth, clear, educational explanation of the concepts.\n\n"
            f"User's request: {payload.message}"
        )

        content = [prompt]
        for f in frame_objs:
            fp = f.get("filepath")
            if fp and os.path.exists(fp):
                content.append({
                    "mime_type": "image/jpeg",
                    "data": encode_image(fp)
                })

        for key_idx, key in enumerate(keys):
            try:
                genai.configure(api_key=key)
                model = genai.GenerativeModel('gemini-3.6-flash')
                response = await asyncio.to_thread(model.generate_content, content)
                return {
                    "response": response.text,
                    "model": "gemini-3.6-flash",
                    "provider": "gemini"
                }
            except Exception as api_err:
                error_str = str(api_err)
                error_type = type(api_err).__name__
                if "429" in error_str or "ResourceExhausted" in error_type:
                    if key_idx < len(keys) - 1:
                        logger.warning(f"Chat rate limit hit. Rotating to Gemini key {key_idx+2}/{len(keys)}...")
                        continue
                raise api_err

    except Exception as e:
        logger.error(f"Chat API Error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to get a response from AI provider.")
