import os
import sqlite3
import json
from datetime import datetime
from typing import Dict, Any, Optional, List
from pydantic import BaseModel

class Job(BaseModel):
    job_id: str
    status: str
    stage: str
    stage_number: int
    total_stages: int = 7
    progress: int
    message: str
    input_file: Optional[str] = None
    output_file: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None
    created_at: datetime
    updated_at: datetime
    error: Optional[str] = None

STAGES = {
    1: "video_ready",
    2: "understanding_video",
    3: "finding_important_content",
    4: "ai_optimization",
    5: "compressing_video",
    6: "checking_quality",
    7: "ready_to_download"
}

DB_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../storage/jobs.db"))

def _get_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with _get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS jobs (
                job_id TEXT PRIMARY KEY,
                status TEXT,
                stage TEXT,
                stage_number INTEGER,
                total_stages INTEGER,
                progress INTEGER,
                message TEXT,
                input_file TEXT,
                output_file TEXT,
                metadata TEXT,
                created_at TIMESTAMP,
                updated_at TIMESTAMP,
                error TEXT
            )
        """)
        # If the server crashed, any processing jobs should be marked as interrupted
        conn.execute("""
            UPDATE jobs 
            SET status = 'interrupted', message = 'Processing was interrupted. Please retry this job.' 
            WHERE status = 'processing'
        """)
        conn.commit()

# Call init immediately on import
init_db()

def _row_to_job(row: sqlite3.Row) -> Job:
    d = dict(row)
    if d['metadata']:
        d['metadata'] = json.loads(d['metadata'])
    else:
        d['metadata'] = None
    
    # SQLite returns strings for timestamps if using default connect
    if isinstance(d['created_at'], str):
        d['created_at'] = datetime.fromisoformat(d['created_at'])
    if isinstance(d['updated_at'], str):
        d['updated_at'] = datetime.fromisoformat(d['updated_at'])
        
    return Job(**d)

def create_job(job_id: str) -> Job:
    now = datetime.utcnow()
    job = Job(
        job_id=job_id,
        status="processing",
        stage=STAGES[1],
        stage_number=1,
        progress=0,
        message="Initializing job...",
        created_at=now,
        updated_at=now
    )
    with _get_db() as conn:
        conn.execute("""
            INSERT INTO jobs (job_id, status, stage, stage_number, total_stages, progress, message, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            job.job_id, job.status, job.stage, job.stage_number, job.total_stages, 
            job.progress, job.message, job.created_at.isoformat(), job.updated_at.isoformat()
        ))
        conn.commit()
    return job

def get_job(job_id: str) -> Optional[Job]:
    with _get_db() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        if row:
            return _row_to_job(row)
    return None

def update_job(
    job_id: str, 
    status: str = None, 
    stage_number: int = None, 
    progress: int = None, 
    message: str = None, 
    input_file: str = None,
    output_file: str = None,
    metadata: dict = None,
    error: str = None,
    clear_error: bool = False
) -> Optional[Job]:
    
    # We use a try...except here to avoid locking issues in multi-threaded environments
    try:
        job = get_job(job_id)
        if not job:
            return None
        
        if status is not None:
            job.status = status
        if stage_number is not None and stage_number in STAGES:
            job.stage_number = stage_number
            job.stage = STAGES[stage_number]
        if progress is not None:
            job.progress = progress
        if message is not None:
            job.message = message
        if input_file is not None:
            job.input_file = input_file
        if output_file is not None:
            job.output_file = output_file
        if metadata is not None:
            job.metadata = metadata
            
        if clear_error:
            job.error = None
        elif error is not None:
            job.error = error
            job.status = "failed"
        
        job.updated_at = datetime.utcnow()
        
        with _get_db() as conn:
            conn.execute("""
                UPDATE jobs SET 
                    status = ?, stage = ?, stage_number = ?, progress = ?, message = ?, 
                    input_file = ?, output_file = ?, metadata = ?, updated_at = ?, error = ?
                WHERE job_id = ?
            """, (
                job.status, job.stage, job.stage_number, job.progress, job.message,
                job.input_file, job.output_file, 
                json.dumps(job.metadata) if job.metadata else None, 
                job.updated_at.isoformat(), job.error, job_id
            ))
            conn.commit()
            
        return job
    except Exception as e:
        print(f"Error updating job {job_id}: {e}")
        return None

def list_jobs() -> List[Job]:
    with _get_db() as conn:
        rows = conn.execute("SELECT * FROM jobs ORDER BY created_at DESC").fetchall()
        return [_row_to_job(r) for r in rows]

def delete_job(job_id: str):
    with _get_db() as conn:
        conn.execute("DELETE FROM jobs WHERE job_id = ?", (job_id,))
        conn.commit()

def cleanup_old_jobs(retention_days: int):
    # This deletes rows from the DB. 
    # Deleting physical files should be handled in a cleanup service.
    with _get_db() as conn:
        conn.execute("""
            DELETE FROM jobs 
            WHERE status != 'processing' 
            AND updated_at < datetime('now', ?)
        """, (f'-{retention_days} days',))
        conn.commit()
