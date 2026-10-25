import json
import asyncio
import subprocess

from ..config import settings


async def extract_metadata(filepath: str) -> dict:
    """
    Extract video metadata using FFprobe.
    Uses subprocess.run in a background thread for Windows compatibility.
    """

    command = [
        settings.ffprobe_path,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        filepath,
    ]

    def run_ffprobe():
        return subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            shell=False,
            check=False,
        )

    result = await asyncio.to_thread(run_ffprobe)

    if result.returncode != 0:
        raise Exception(
            f"FFprobe failed (exit code {result.returncode}): "
            f"{result.stderr.strip() or 'Unknown FFprobe error'}"
        )

    if not result.stdout.strip():
        raise Exception("FFprobe returned empty output.")

    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as e:
        raise Exception(f"Invalid FFprobe JSON output: {e}")

    format_info = data.get("format", {})
    streams = data.get("streams", [])

    video_stream = next(
        (s for s in streams if s.get("codec_type") == "video"),
        None,
    )

    audio_stream = next(
        (s for s in streams if s.get("codec_type") == "audio"),
        None,
    )

    if not video_stream:
        raise Exception("No video stream found in the uploaded file.")

    width = video_stream.get("width") or 0
    height = video_stream.get("height") or 0

    if width <= 0 or height <= 0:
        raise Exception("Invalid video resolution (width or height is zero or missing).")

    # Safely calculate FPS
    fps = 0.0
    frame_rate = video_stream.get("r_frame_rate")

    if frame_rate and "/" in frame_rate:
        try:
            numerator, denominator = frame_rate.split("/", 1)
            numerator = float(numerator)
            denominator = float(denominator)

            if denominator != 0:
                fps = round(numerator / denominator, 2)

        except (ValueError, ZeroDivisionError):
            fps = 0.0

    def safe_int(value, default=0):
        try:
            if value is None or value == "N/A":
                return default
            return int(float(value))
        except (ValueError, TypeError):
            return default

    def safe_float(value, default=0.0):
        try:
            if value is None or value == "N/A":
                return default
            return float(value)
        except (ValueError, TypeError):
            return default

    duration = safe_float(format_info.get("duration"))
    if duration <= 0:
        raise Exception("Invalid video duration (zero or negative).")

    return {
        "filename": filepath.replace("\\", "/").split("/")[-1],

        "size_bytes": safe_int(
            format_info.get("size")
        ),

        "duration": duration,

        "width": width,
        "height": height,
        "resolution": f"{width}x{height}",

        "fps": fps,

        "video_codec": video_stream.get(
            "codec_name",
            "unknown"
        ),

        "video_bitrate": safe_int(
            video_stream.get("bit_rate")
        ),

        "pixel_format": video_stream.get(
            "pix_fmt",
            "unknown"
        ),

        "audio_codec": (
            audio_stream.get("codec_name", "unknown")
            if audio_stream
            else "none"
        ),

        "audio_bitrate": (
            safe_int(audio_stream.get("bit_rate"))
            if audio_stream
            else 0
        ),
    }