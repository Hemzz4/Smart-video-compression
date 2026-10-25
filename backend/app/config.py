from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import List

class Settings(BaseSettings):
    gemini_api_key: str = ""
    gemini_api_keys: str = ""
    groq_api_key: str = ""
    nvidia_api_key: str = ""
    nvidia_base_url: str = "https://integrate.api.nvidia.com/v1"
    nvidia_model: str = "meta/llama-3.2-11b-vision-instruct"
    max_upload_size_mb: int = 2000
    youtube_max_height: int = 1080
    allowed_video_extensions: str = "mp4,mkv,mov,webm,avi"
    ffmpeg_path: str = "ffmpeg"
    ffprobe_path: str = "ffprobe"
    job_retention_days: int = 7
    poll_interval_seconds: int = 2

    @property
    def allowed_extensions_list(self) -> List[str]:
        return [ext.strip().lower() for ext in self.allowed_video_extensions.split(",") if ext.strip()]

    @property
    def gemini_keys_list(self) -> List[str]:
        keys = []
        if self.gemini_api_key:
            keys.append(self.gemini_api_key.strip())
        if self.gemini_api_keys:
            keys.extend([k.strip() for k in self.gemini_api_keys.split(",") if k.strip()])
        return list(dict.fromkeys(keys))

    model_config = SettingsConfigDict(env_file="../.env", env_file_encoding="utf-8", extra="ignore")

settings = Settings()
