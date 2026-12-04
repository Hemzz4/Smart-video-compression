import unittest
from fastapi.testclient import TestClient
from app.main import app
try:
    import pytest
except ImportError:
    pytest = None

client = TestClient(app)

def test_health_check():
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"

def test_list_jobs():
    response = client.get("/api/jobs/")
    assert response.status_code == 200
    assert isinstance(response.json(), list)

def test_status_not_found():
    response = client.get("/api/videos/status/invalid-id")
    assert response.status_code == 404

def test_context_compression_strategy():
    from app.services.ai_optimization import compute_context_strategy

    # Test 1: Code and tutorial context (prioritizes stillimage and crisp CRF)
    strat_code = compute_context_strategy(
        category="Code & Screencast",
        context_text="Programming screencast in VSCode, keep font crisp",
        priority="crisp_text",
        width=1920,
        height=1080,
        fps=30
    )
    assert strat_code["context_applied"] is True
    assert strat_code["tune"] == "stillimage"
    assert strat_code["crf"] == "24"
    assert "sharp" in strat_code["global_reason"].lower() or "code" in strat_code["global_reason"].lower()

    # Test 2: Gaming high action context (prioritizes film and fluid motion)
    strat_game = compute_context_strategy(
        category="Gaming & Action",
        context_text="High motion gameplay, fast camera movement",
        priority="smooth_motion",
        width=1920,
        height=1080,
        fps=60
    )
    assert strat_game["context_applied"] is True
    assert strat_game["tune"] == "film"
    assert strat_game["preset"] == "fast"

    # Test 3: Lecture and slides context (preserves diagrams and compresses speech)
    strat_lecture = compute_context_strategy(
        category="Lecture & Slides",
        context_text="University math lecture slides and chalkboard",
        priority="crisp_text",
        width=1920,
        height=1080,
        fps=30
    )
    assert strat_lecture["context_applied"] is True
    assert strat_lecture["tune"] == "stillimage"
    assert strat_lecture["target_audio_bitrate"] == "96k"

    # Test 4: Custom freeform context without preset category ("or no need we only give context so it will compress")
    strat_custom = compute_context_strategy(
        category="",
        context_text="Keep text and diagram numbers readable, compress rest",
        priority="crisp_text",
        width=1920,
        height=1080,
        fps=30
    )
    assert strat_custom["context_applied"] is True
    assert strat_custom["crf"] in ["24", "25"]
    assert strat_custom["tune"] == "stillimage"

def test_upload_with_context():
    import json
    import io
    from app.jobs import manager

    dummy_content = b"fake video content for test"
    settings = json.dumps({
        "context_mode": True,
        "context": "Focus on keeping code readable in screen recording",
        "context_category": "Code & Screencast",
        "context_priority": "crisp_text",
        "codec": "libx264"
    })

    response = client.post(
        "/api/videos/upload",
        files={"file": ("test_code.mp4", io.BytesIO(dummy_content), "video/mp4")},
        data={"settings": settings}
    )
    assert response.status_code == 200
    data = response.json()
    assert "job_id" in data
    job_id = data["job_id"]

    job = manager.get_job(job_id)
    assert job is not None
    assert job.metadata is not None
    assert "context_compression" in job.metadata
    assert job.metadata["context_compression"]["enabled"] is True
    assert "code readable" in job.metadata["context_compression"]["context"]
    assert job.metadata["context_compression"]["category"] == "Code & Screencast"


class ApiUnittestWrapper(unittest.TestCase):
    def test_health_check_u(self):
        test_health_check()

    def test_list_jobs_u(self):
        test_list_jobs()

    def test_status_not_found_u(self):
        test_status_not_found()

    def test_context_compression_strategy_u(self):
        test_context_compression_strategy()

    def test_upload_with_context_u(self):
        test_upload_with_context()
