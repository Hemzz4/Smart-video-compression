import asyncio
from ..jobs import manager
from ..utils.logger import logger

async def process_ready_to_download(job_id: str, filepath: str):
    """
    Stage 7: Ready to Download
    Finalizes the job and marks it as completed.
    """
    try:
        manager.update_job(
            job_id,
            stage_number=7,
            progress=10,
            message="Finalizing optimized video file..."
        )

        await asyncio.sleep(0.5)

        # Now output_file actually exists in our DB schema
        manager.update_job(
            job_id,
            stage_number=7,
            progress=100,
            status="completed",
            output_file=filepath, # This is the compressed filepath from compression.py
            message="Your optimized video is ready to download."
        )

    except Exception as e:
        logger.error(f"READY TO DOWNLOAD ERROR for job {job_id}: {type(e).__name__}: {e}", exc_info=True)

        manager.update_job(
            job_id,
            stage_number=7,
            progress=0,
            error=f"{type(e).__name__}: {e}",
            message="Failed to finalize the video."
        )
