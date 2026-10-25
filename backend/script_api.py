import httpx
import sys

def test_upload():
    filename = "test_video.mp4"
    url = "http://127.0.0.1:8000/api/videos/upload"
    with open(filename, "rb") as f:
        files = {"file": (filename, f, "video/mp4")}
        response = httpx.post(url, files=files)
        print("Upload Response:", response.json())
        
        job_id = response.json().get("job_id")
        if job_id:
            import time
            while True:
                status_url = f"http://127.0.0.1:8000/api/videos/status/{job_id}"
                status_response = httpx.get(status_url)
                print(status_response.json())
                if status_response.json().get("stage_number") >= 3 and status_response.json().get("progress") == 100:
                    break
                time.sleep(2)

if __name__ == "__main__":
    test_upload()
