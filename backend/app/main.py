import os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from .api import health, upload, process, status, jobs, chat, video_qa, jasper

app = FastAPI(
    title="Smart Video Compression System",
    description="AI-Powered Content-Aware Smart Video Compression System API",
    version="1.0.0"
)

# Configure CORS
origins = [
    "http://localhost:5173", # Default Vite React port
    "http://127.0.0.1:5173",
    "http://localhost:5174",
    "http://127.0.0.1:5174",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

from .services.cleanup import cleanup_storage
import threading

def run_cleanup():
    cleanup_storage()

@app.on_event("startup")
def startup_event():
    # Run cleanup in a background thread so we don't block startup
    threading.Thread(target=run_cleanup, daemon=True).start()

# Include routers
app.include_router(health.router, prefix="/api", tags=["Health"])
app.include_router(jobs.router, prefix="/api/jobs", tags=["Jobs"])
app.include_router(upload.router, prefix="/api/videos", tags=["Videos"])
app.include_router(process.router, prefix="/api/videos", tags=["Videos"])
app.include_router(status.router, prefix="/api/videos", tags=["Videos"])
app.include_router(chat.router, prefix="/api", tags=["Chat"])
app.include_router(video_qa.router, prefix="/api/video-qa", tags=["Video QA"])
app.include_router(jasper.router, prefix="/api/jasper", tags=["JASPER"])

# Create base storage directories if they don't exist
storage_dirs = [
    "../storage/uploads",
    "../storage/temp",
    "../storage/outputs",
    "../storage/jobs",
    "../storage/video_qa",
    "../storage/jasper"
]

for dir_path in storage_dirs:
    os.makedirs(dir_path, exist_ok=True)
