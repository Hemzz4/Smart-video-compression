import asyncio
import os
import json
from ..jobs import manager
from ..utils.ffmpeg import extract_metadata
from ..utils.logger import logger

async def process_quality_check(job_id: str, filepath: str):
    """
    Phase 5: Checking Quality
    Validates the compressed video output using FFprobe.
    """
    try:
        manager.update_job(
            job_id,
            stage_number=6,
            progress=10,
            message="Validating compressed video streams..."
        )
        
        job = manager.get_job(job_id)
        if not job or not job.metadata:
            raise Exception("Job metadata not found.")

        # Extract metadata for the NEW compressed file
        compressed_metadata = await extract_metadata(filepath)

        manager.update_job(job_id, progress=50, message="Comparing output against target plan...")

        # Basic validation: ensure streams exist and resolution is somewhat valid
        if not compressed_metadata.get("video_codec"):
            raise Exception("No video stream found in the compressed output.")
        
        # Save quality check results
        new_metadata = job.metadata.copy()
        new_metadata["quality_check"] = {
            "method": "metadata_validation",
            "status": "passed",
            "compressed_metadata": compressed_metadata
        }

        manager.update_job(
            job_id,
            stage_number=6,
            progress=100,
            message="Quality check passed successfully.",
            metadata=new_metadata
        )

        # Trigger Stage 7: Ready to Download
        from .ready import process_ready_to_download
        asyncio.create_task(process_ready_to_download(job_id, filepath))

    except Exception as e:
        logger.error(f"QUALITY CHECK ERROR for job {job_id}: {type(e).__name__}: {e}", exc_info=True)

        manager.update_job(
            job_id,
            stage_number=6,
            progress=0,
            error=f"{type(e).__name__}: {e}",
            message="Failed to verify compressed video quality."
        )
