import os
import json
import aiofiles
from fastapi import APIRouter, UploadFile, File, Form, BackgroundTasks, HTTPException
from ..utils.validation import validate_upload_file, generate_job_id, is_safe_filename
from ..jobs import manager
from ..services.metadata import process_metadata_extraction

router = APIRouter()

@router.post("/upload")
async def upload_video(
    background_tasks: BackgroundTasks, 
    file: UploadFile = File(...),
    settings: str = Form(None)
):
    if not is_safe_filename(file.filename):
        raise HTTPException(status_code=400, detail="Invalid filename")
    
    # Simple size check via seeking (for larger files this might need config in server)
    # We'll rely on the utils validation which might need exact size
    file.file.seek(0, 2)
    file_size = file.file.tell()
    file.file.seek(0)
    
    ext = validate_upload_file(file.filename, file_size, file.content_type)
    
    job_id = generate_job_id()
    job_dir = os.path.join("../storage/jobs", job_id)
    os.makedirs(job_dir, exist_ok=True)
    
    safe_filename = f"input.{ext}"
    filepath = os.path.join(job_dir, safe_filename)
    
    try:
        async with aiofiles.open(filepath, 'wb') as out_file:
            while content := await file.read(1024 * 1024):  # 1MB chunks
                await out_file.write(content)
    except Exception as e:
        raise HTTPException(status_code=500, detail="Failed to save file")
    
    job = manager.create_job(job_id)
    
    settings_dict = None
    if settings:
        try:
            settings_dict = json.loads(settings)
        except json.JSONDecodeError:
            pass
            
    initial_meta = {}
    if settings_dict and isinstance(settings_dict, dict):
        initial_meta["expert_settings"] = settings_dict
        if settings_dict.get("context_mode"):
            initial_meta["context_compression"] = {
                "enabled": True,
                "context": settings_dict.get("context", ""),
                "category": settings_dict.get("context_category", ""),
                "priority": settings_dict.get("context_priority", "")
            }

    manager.update_job(
        job_id, 
        input_file=filepath, 
        message="Upload complete, preparing for analysis.",
        metadata=initial_meta if initial_meta else None
    )
    
    background_tasks.add_task(process_metadata_extraction, job_id, filepath)
    
    return {
        "job_id": job_id,
        "filename": file.filename,
        "status": "uploaded"
    }
