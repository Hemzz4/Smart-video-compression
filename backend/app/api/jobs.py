from fastapi import APIRouter, HTTPException, BackgroundTasks
from ..jobs import manager
from ..services.metadata import process_metadata_extraction
from ..utils.logger import logger
import shutil
import os

router = APIRouter()

@router.get("/stats")
async def get_stats():
    jobs = manager.list_jobs()
    total_videos = 0
    total_original_bytes = 0
    total_compressed_bytes = 0
    total_important_scenes = 0
    total_normal_scenes = 0

    for job in jobs:
        if job.status == "completed" and job.metadata and "compression_results" in job.metadata:
            total_videos += 1
            total_original_bytes += job.metadata["compression_results"].get("original_size_bytes", 0)
            total_compressed_bytes += job.metadata["compression_results"].get("compressed_size_bytes", 0)
            
            if "scene_analysis" in job.metadata:
                total_important_scenes += job.metadata["scene_analysis"].get("important_scenes", 0)
                total_scenes = job.metadata["scene_analysis"].get("total_scenes", 0)
                total_normal_scenes += (total_scenes - job.metadata["scene_analysis"].get("important_scenes", 0))

    return {
        "total_videos_compressed": total_videos,
        "total_original_size_bytes": total_original_bytes,
        "total_compressed_size_bytes": total_compressed_bytes,
        "total_bytes_saved": total_original_bytes - total_compressed_bytes,
        "total_important_scenes": total_important_scenes,
        "total_normal_scenes": total_normal_scenes
    }

@router.get("/")
async def list_jobs():
    jobs = manager.list_jobs()
    return [
        {
            "job_id": job.job_id,
            "status": job.status,
            "stage": job.stage,
            "progress": job.progress,
            "message": job.message,
            "created_at": job.created_at,
            "updated_at": job.updated_at,
            "error": job.error,
            "metadata": job.metadata
        } for job in jobs
    ]

@router.post("/{job_id}/retry")
async def retry_job(job_id: str, background_tasks: BackgroundTasks):
    job = manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
        
    if job.status not in ["failed", "interrupted"]:
        raise HTTPException(status_code=400, detail="Only failed or interrupted jobs can be retried")
        
    job_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), f"../../../storage/jobs/{job_id}"))
    source_url = (job.metadata or {}).get("source_url")

    # If the job failed during URL download and has a source_url, restart the download
    if (not job.input_file or not os.path.exists(job.input_file)) and source_url:
        manager.update_job(
            job_id,
            status="processing",
            stage_number=1,
            progress=0,
            message="Retrying video download...",
            clear_error=True
        )
        from .process import process_url_download
        background_tasks.add_task(process_url_download, job_id, source_url, job_dir)
        return {"status": "retrying"}

    if not job.input_file or not os.path.exists(job.input_file):
        raise HTTPException(status_code=404, detail="Input file missing, cannot retry. Please upload or import again.")
        
    manager.update_job(
        job_id,
        status="processing",
        stage_number=1,
        progress=0,
        message="Retrying job...",
        clear_error=True
    )
    
    background_tasks.add_task(process_metadata_extraction, job_id, job.input_file)
    
    return {"status": "retrying"}

@router.delete("/{job_id}")
async def delete_job(job_id: str):
    job = manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
        
    manager.delete_job(job_id)
    
    job_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), f"../../../storage/jobs/{job_id}"))
    if os.path.exists(job_dir):
        try:
            shutil.rmtree(job_dir)
        except Exception as e:
            logger.error(f"Failed to delete directory for job {job_id}: {e}")
            
    return {"status": "deleted"}
