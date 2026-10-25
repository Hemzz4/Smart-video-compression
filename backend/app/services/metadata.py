from ..jobs import manager
from ..utils.ffmpeg import extract_metadata
from ..utils.logger import logger


async def process_metadata_extraction(job_id: str, filepath: str):
    """
    Background task to run FFprobe and update job state.
    """
    try:
        manager.update_job(
            job_id,
            stage_number=2,
            progress=10,
            message="Extracting video information..."
        )

        metadata = await extract_metadata(filepath)

        job = manager.get_job(job_id)
        existing_metadata = job.metadata if job and job.metadata else {}
        merged_metadata = {**existing_metadata, **metadata}

        manager.update_job(
            job_id,
            stage_number=2,
            progress=100,
            message="Video information extracted successfully.",
            metadata=merged_metadata
        )

        # Trigger Phase 2 automatically
        import asyncio
        from .scene_analysis import analyze_scenes
        asyncio.create_task(analyze_scenes(job_id, filepath))

    except Exception as e:
        logger.error(f"METADATA ERROR for job {job_id}: {type(e).__name__}: {e}", exc_info=True)

        manager.update_job(
            job_id,
            stage_number=2,
            progress=0,
            error=f"{type(e).__name__}: {e}",
            message="Unable to read video information."
        )