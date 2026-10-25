import os
import uuid
import mimetypes
from urllib.parse import urlparse
from fastapi import HTTPException
from ..config import settings

def is_safe_filename(filename: str) -> bool:
    if not filename:
        return False
    if ".." in filename or "/" in filename or "\\" in filename:
        return False
    return True

def generate_job_id() -> str:
    return str(uuid.uuid4())

def get_safe_extension(filename: str) -> str:
    _, ext = os.path.splitext(filename)
    return ext.lower().replace(".", "")

def validate_upload_file(filename: str, size: int, content_type: str) -> str:
    ext = get_safe_extension(filename)
    if ext not in settings.allowed_extensions_list:
        raise HTTPException(status_code=400, detail=f"Unsupported video format: {ext}")
    
    if size > settings.max_upload_size_mb * 1024 * 1024:
        raise HTTPException(status_code=413, detail=f"File too large. Maximum size is {settings.max_upload_size_mb} MB.")
        
    return ext

def validate_url(url: str) -> bool:
    try:
        result = urlparse(url)
        if result.scheme not in ["http", "https"]:
            raise HTTPException(status_code=400, detail="Unsupported URL protocol.")
        
        # Basic check to prevent localhost/internal IPs SSRF in a production env. 
        # For Phase 1 we'll allow basic parsing, but block obvious localhosts.
        if result.hostname in ["localhost", "127.0.0.1", "0.0.0.0"]:
            raise HTTPException(status_code=400, detail="Local addresses are not allowed.")
            
        return True
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid URL format.")
