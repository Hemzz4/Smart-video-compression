import os
from typing import Optional
from pydantic import BaseModel
from fastapi import APIRouter, BackgroundTasks, HTTPException
from ..utils.validation import generate_job_id, validate_url
from ..jobs import manager
from ..services.video_downloader import download_video
from ..services.metadata import process_metadata_extraction

router = APIRouter()

class UrlInput(BaseModel):
    url: str
    settings: Optional[dict] = None

async def process_url_download(job_id: str, url: str, job_dir: str):
    try:
        manager.update_job(job_id, message="Downloading video...")
        filepath = await download_video(url, job_dir, job_id)
        
        manager.update_job(job_id, input_file=filepath, message="Download complete, preparing for analysis.")
        
        # Chain to the next stage
        await process_metadata_extraction(job_id, filepath)
        
    except Exception as e:
        manager.update_job(
            job_id,
            error=str(e),
            message="We couldn't import this video URL."
        )

@router.post("/url")
async def import_url(payload: UrlInput, background_tasks: BackgroundTasks):
    validate_url(payload.url)
    
    job_id = generate_job_id()
    job_dir = os.path.join("../storage/jobs", job_id)
    os.makedirs(job_dir, exist_ok=True)
    
    job = manager.create_job(job_id)
    initial_meta = {"source_url": payload.url}
    if payload.settings and isinstance(payload.settings, dict):
        initial_meta["expert_settings"] = payload.settings
            
    manager.update_job(job_id, metadata=initial_meta)
    
    background_tasks.add_task(process_url_download, job_id, payload.url, job_dir)
    
    return {
        "job_id": job_id,
        "status": "accepted"
    }
