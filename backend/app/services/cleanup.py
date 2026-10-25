import os
import shutil
from datetime import datetime
from ..jobs import manager
from ..config import settings
from ..utils.logger import logger

def cleanup_storage():
    """
    Deletes physical job directories and database rows for jobs older than JOB_RETENTION_DAYS.
    Ensures active jobs are not deleted.
    """
    retention_days = settings.job_retention_days
    
    # Clean up old database records
    manager.cleanup_old_jobs(retention_days)
    
    # Now sync the filesystem: delete job directories that no longer have a DB record
    # (Since cleanup_old_jobs only deleted non-processing old jobs)
    
    jobs_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../storage/jobs"))
    if not os.path.exists(jobs_dir):
        return
        
    for job_id_dir in os.listdir(jobs_dir):
        job_path = os.path.join(jobs_dir, job_id_dir)
        
        # Only process directories
        if not os.path.isdir(job_path):
            continue
            
        # Check if job still exists in DB
        job = manager.get_job(job_id_dir)
        
        if not job:
            # Job is no longer in DB (meaning it was cleaned up or never valid)
            try:
                shutil.rmtree(job_path)
                logger.info(f"Cleaned up old job directory: {job_id_dir}")
            except Exception as e:
                logger.error(f"Failed to clean up directory {job_path}: {e}")
