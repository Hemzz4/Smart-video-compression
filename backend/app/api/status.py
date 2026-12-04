from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse
from typing import Optional
import os
import re
import asyncio
import subprocess
import json
from ..jobs import manager
from ..config import settings
from ..utils.logger import logger

router = APIRouter()

@router.get("/status/{job_id}")
async def get_status(job_id: str):
    job = manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    
    response = {
        "job_id": job.job_id,
        "status": job.status,
        "stage": job.stage,
        "stage_number": job.stage_number,
        "total_stages": job.total_stages,
        "progress": job.progress,
        "message": job.message
    }
    
    if job.metadata:
        meta = dict(job.metadata)
        cr = meta.get("compression_results")
        if isinstance(cr, dict):
            cr = dict(cr)
            orig_b = cr.get("original_size_bytes")
            comp_b = cr.get("compressed_size_bytes")
            if cr.get("budget_bytes") is None and orig_b is not None:
                cr["budget_bytes"] = int(orig_b)
            if cr.get("budget_met") is None and cr.get("budget_bytes") is not None and comp_b is not None:
                cr["budget_met"] = bool(int(comp_b) <= int(cr["budget_bytes"]))
            if cr.get("size_reduction_pct") is None and orig_b and comp_b is not None and orig_b > 0:
                cr["size_reduction_pct"] = round(((orig_b - comp_b) / orig_b) * 100.0, 2)
            meta["compression_results"] = cr
            qc = meta.get("quality_check")
            if isinstance(qc, dict) and isinstance(qc.get("result_validation"), dict):
                rv = dict(qc["result_validation"])
                cm = dict(rv.get("calculated_metrics") or {})
                if cm.get("budget_bytes") is None and cr.get("budget_bytes") is not None:
                    cm["budget_bytes"] = cr["budget_bytes"]
                if cm.get("budget_met") is None and cr.get("budget_met") is not None:
                    cm["budget_met"] = cr["budget_met"]
                rv["calculated_metrics"] = cm
                meta["quality_check"] = {**qc, "result_validation": rv}
        response["metadata"] = meta
        
    if job.error:
        response["error"] = job.error
        
    return response

@router.get("/stream/{job_id}")
async def stream_status(job_id: str):
    async def event_generator():
        # Keep track of last state to avoid sending redundant updates
        last_state_str = None
        
        while True:
            job = manager.get_job(job_id)
            if not job:
                yield f"data: {json.dumps({'error': 'Job not found'})}\n\n"
                break
                
            response = {
                "job_id": job.job_id,
                "status": job.status,
                "stage": job.stage,
                "stage_number": job.stage_number,
                "total_stages": job.total_stages,
                "progress": job.progress,
                "message": job.message
            }
            if job.metadata:
                response["metadata"] = job.metadata
            if job.error:
                response["error"] = job.error
                
            # Convert to JSON string
            current_state_str = json.dumps(response)
            
            # Always yield the current state on every tick so the client knows it's alive,
            # but ideally you'd only send it if it changed. For simplicity we'll just stream it.
            yield f"data: {current_state_str}\n\n"
            
            if job.status in ["completed", "failed", "interrupted"]:
                break
                
            await asyncio.sleep(1)
            
    return StreamingResponse(event_generator(), media_type="text/event-stream")

@router.get("/download/{job_id}")
async def download_video(job_id: str):
    job = manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
        
    if job.status != "completed":
        raise HTTPException(status_code=409, detail="Job is not complete")
        
    if not job.output_file or not os.path.exists(job.output_file):
        raise HTTPException(status_code=404, detail="Optimized video file not found")
        
    # Security: Ensure the file path belongs to the storage directory
    # and is specifically in this job's directory to prevent path traversal
    job_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), f"../../../storage/jobs/{job_id}"))
    out_path = os.path.abspath(job.output_file)
    
    if not out_path.startswith(job_dir):
        raise HTTPException(status_code=403, detail="Access denied")
        
    return FileResponse(out_path, media_type="video/mp4", filename=f"optimized_{job_id[:8]}.mp4")

@router.get("/download/original/{job_id}")
async def download_original_video(job_id: str):
    job = manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
        
    if not job.input_file or not os.path.exists(job.input_file):
        raise HTTPException(status_code=404, detail="Original video file not found")
        
    # Security check
    job_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), f"../../../storage/jobs/{job_id}"))
    in_path = os.path.abspath(job.input_file)
    
    if not in_path.startswith(job_dir):
        raise HTTPException(status_code=403, detail="Access denied")
        
    # Just returning the file as mp4 for simplicity
    return FileResponse(in_path, media_type="video/mp4", filename=f"original_{job_id[:8]}.mp4")
@router.get("/download/highlight/{job_id}")
async def download_highlight(job_id: str):
    job = manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
        
    if not job.metadata or "highlight_file" not in job.metadata:
        raise HTTPException(status_code=404, detail="Highlight reel not found")
        
    highlight_path = os.path.abspath(job.metadata["highlight_file"])
    job_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), f"../../../storage/jobs/{job_id}"))
    
    if not highlight_path.startswith(job_dir):
        raise HTTPException(status_code=403, detail="Access denied")
        
    return FileResponse(highlight_path, media_type="video/mp4", filename=f"highlight_{job_id[:8]}.mp4")
@router.get("/download/segment/{job_id}")
async def download_video_segment(
    job_id: str,
    start_time: float = Query(0.0, ge=0.0, description="Start time in seconds"),
    end_time: float = Query(..., gt=0.0, description="End time in seconds"),
    title: Optional[str] = Query("topic_clip", description="Topic title for filename")
):
    job = manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    job_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), f"../../../storage/jobs/{job_id}"))

    # Prefer optimized video if completed; fallback to input file so clips can be cut anytime
    source_file = None
    if job.output_file and os.path.exists(job.output_file):
        source_file = job.output_file
    elif job.input_file and os.path.exists(job.input_file):
        source_file = job.input_file
    else:
        raise HTTPException(status_code=404, detail="Video file not found for segment extraction")

    # Validate timing boundaries
    duration = float(job.metadata.get("duration", 0.0)) if (job.metadata and "duration" in job.metadata) else 0.0
    if duration > 0 and end_time > duration + 1.0:
        end_time = duration

    if start_time >= end_time:
        raise HTTPException(status_code=400, detail="start_time must be less than end_time")

    segments_dir = os.path.join(job_dir, "segments")
    os.makedirs(segments_dir, exist_ok=True)

    # Sanitize title for filename
    clean_title = re.sub(r'[^a-zA-Z0-9_\-]', '_', (title or "topic").strip())
    clean_title = re.sub(r'_+', '_', clean_title).strip('_')[:50] or "topic"

    seg_filename = f"Topic_{clean_title}_{int(start_time)}s_to_{int(end_time)}s.mp4"
    segment_output_path = os.path.join(segments_dir, f"seg_{int(start_time)}_{int(end_time)}.mp4")

    # If cached file exists and has size, serve immediately
    if not os.path.exists(segment_output_path) or os.path.getsize(segment_output_path) == 0:
        clip_duration = max(0.5, end_time - start_time)
        pre_seek = max(0.0, start_time - 5.0)
        fine_seek = start_time - pre_seek

        # Universal Windows & Cross-Platform H.264 Main Profile:
        # - Profile Main, level 3.1
        # - YUV420p pixel format (Mandatory for Windows Media Player & Films & TV)
        # - Even dimensions scale (prevents odd-width decoder crashes)
        # - Standard 44.1kHz stereo AAC audio
        # - +faststart moves MOOV atom to header for instant playback
        cmd = [
            settings.ffmpeg_path,
            "-y",
            "-ss", str(pre_seek),
            "-i", source_file,
            "-ss", str(fine_seek),
            "-t", str(clip_duration),
            "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p",
            "-c:v", "libx264",
            "-profile:v", "main",
            "-level", "3.1",
            "-preset", "fast",
            "-crf", "22",
            "-c:a", "aac",
            "-b:a", "128k",
            "-ar", "44100",
            "-ac", "2",
            "-movflags", "+faststart",
            segment_output_path
        ]
        
        proc = await asyncio.to_thread(
            subprocess.run,
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False
        )
        if proc.returncode != 0 or not os.path.exists(segment_output_path):
            logger.error(f"FFmpeg segment extraction failed: {proc.stderr}")
            raise HTTPException(status_code=500, detail="Failed to cut topic segment")

    return FileResponse(
        segment_output_path,
        media_type="video/mp4",
        filename=seg_filename,
        headers={
            "Accept-Ranges": "bytes",
            "Content-Disposition": f'attachment; filename="{seg_filename}"'
        }
    )


@router.get("/preview/segment/{job_id}")
async def preview_video_segment(
    job_id: str,
    start_time: float = Query(0.0, ge=0.0, description="Start time in seconds"),
    end_time: float = Query(..., gt=0.0, description="End time in seconds")
):
    # Generates or fetches universal segment and serves inline for browser playback
    job = manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    job_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), f"../../../storage/jobs/{job_id}"))
    source_file = job.output_file if (job.output_file and os.path.exists(job.output_file)) else job.input_file
    if not source_file or not os.path.exists(source_file):
        raise HTTPException(status_code=404, detail="Video file not found")

    segments_dir = os.path.join(job_dir, "segments")
    os.makedirs(segments_dir, exist_ok=True)
    segment_output_path = os.path.join(segments_dir, f"seg_{int(start_time)}_{int(end_time)}.mp4")

    if not os.path.exists(segment_output_path) or os.path.getsize(segment_output_path) == 0:
        clip_duration = max(0.5, end_time - start_time)
        pre_seek = max(0.0, start_time - 5.0)
        fine_seek = start_time - pre_seek

        cmd = [
            settings.ffmpeg_path,
            "-y",
            "-ss", str(pre_seek),
            "-i", source_file,
            "-ss", str(fine_seek),
            "-t", str(clip_duration),
            "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p",
            "-c:v", "libx264",
            "-profile:v", "main",
            "-level", "3.1",
            "-preset", "fast",
            "-crf", "22",
            "-c:a", "aac",
            "-b:a", "128k",
            "-ar", "44100",
            "-ac", "2",
            "-movflags", "+faststart",
            segment_output_path
        ]
        prev_proc = await asyncio.to_thread(
            subprocess.run, cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False
        )
        if prev_proc.returncode != 0 or not os.path.exists(segment_output_path) or os.path.getsize(segment_output_path) == 0:
            logger.error(f"FFmpeg preview segment extraction failed (exit {prev_proc.returncode}): {prev_proc.stderr}")
            raise HTTPException(status_code=500, detail="Failed to cut preview segment")

    return FileResponse(
        segment_output_path,
        media_type="video/mp4",
        headers={
            "Accept-Ranges": "bytes",
            "Content-Disposition": "inline"
        }
    )


@router.get("/frames/{job_id}/{scene_number}")
async def get_frame(job_id: str, scene_number: int):
    # Scene numbers are 1-indexed, but filenames are 0-indexed (frame_0.jpg, frame_1.jpg)
    frame_index = scene_number - 1
    
    job_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), f"../../../storage/jobs/{job_id}"))
    frame_path = os.path.join(job_dir, f"frame_{frame_index}.jpg")
    
    if not os.path.exists(frame_path):
        raise HTTPException(status_code=404, detail="Frame not found")
        
    out_path = os.path.abspath(frame_path)
    if not out_path.startswith(job_dir):
        raise HTTPException(status_code=403, detail="Access denied")
        
    return FileResponse(out_path, media_type="image/jpeg")
