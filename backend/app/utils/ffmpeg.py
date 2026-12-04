import functools
import json
import os
import platform
import re
import asyncio
import subprocess
from typing import Any, Dict, List, Optional

from ..config import settings


def probe_format_info(filepath: str) -> Optional[Dict[str, Any]]:
    """
    Runs a dedicated FFprobe call reading format.size and format.duration
    independently of os.stat() or cached job metadata.
    """
    if not filepath or not os.path.isfile(filepath):
        return None
    cmd = [
        settings.ffprobe_path,
        "-v", "error",
        "-show_entries", "format=size,duration",
        "-of", "json",
        filepath,
    ]
    res = subprocess.run(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        shell=False,
        check=False,
    )
    if res.returncode != 0 or not (res.stdout or "").strip():
        return None
    try:
        fmt = json.loads(res.stdout).get("format", {})
        size_val = int(float(fmt["size"])) if fmt.get("size") not in (None, "N/A") else None
        dur_val = float(fmt["duration"]) if fmt.get("duration") not in (None, "N/A") else None
        return {"size_bytes": size_val, "duration": dur_val}
    except (ValueError, TypeError, json.JSONDecodeError):
        return None


@functools.lru_cache(maxsize=1)
def get_encoder_environment() -> Dict[str, str]:
    """
    Probes actual FFmpeg version, libx264 core version, default libvmaf model,
    CPU model, and OS platform once per process.
    """
    ffmpeg_ver = "unknown"
    vmaf_model = settings.vmaf_model
    x264_ver = "unknown"

    try:
        r = subprocess.run(
            [settings.ffmpeg_path, "-version"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False
        )
        if r.returncode == 0 and r.stdout:
            ffmpeg_ver = r.stdout.splitlines()[0].strip()
    except Exception:
        pass

    try:
        r_vmaf = subprocess.run(
            [settings.ffmpeg_path, "-h", "filter=libvmaf"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False
        )
        m = re.search(r'default\s+"?version=([^\s"\)]+)"?', (r_vmaf.stdout or "") + "\n" + (r_vmaf.stderr or ""))
        if m:
            vmaf_model = m.group(1).strip()
    except Exception:
        pass

    try:
        # Encode a tiny 1-frame H.264 stream to extract exact embedded x264 core build SEI string
        r_x264 = subprocess.run(
            [
                settings.ffmpeg_path, "-nostdin", "-v", "error",
                "-f", "lavfi", "-i", "color=c=black:s=16x16:d=0.04",
                "-frames:v", "1", "-c:v", "libx264", "-f", "h264", "-"
            ],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False
        )
        if r_x264.returncode == 0 and r_x264.stdout:
            m_x = re.search(rb"x264 - core \d+[^\x00\r\n]*", r_x264.stdout)
            if m_x:
                x264_ver = m_x.group(0).decode("ascii", errors="ignore").strip()
    except Exception:
        pass

    return {
        "ffmpeg_version": ffmpeg_ver,
        "x264_version": x264_ver,
        "vmaf_model": vmaf_model,
        "cpu_model": platform.processor() or platform.machine() or "unknown",
        "os": platform.platform(),
    }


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
            stdin=subprocess.DEVNULL,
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


def compute_bitrate_kbps(
    meta: Optional[Dict[str, Any]] = None,
    size_bytes: Optional[int] = None,
    duration: Optional[float] = None,
) -> Optional[float]:
    """
    Single canonical video bitrate calculation (kbps, rounded to 1 decimal place).
    Prefers FFprobe video stream bit_rate, falling back to format bit_rate or container bytes/duration.
    """
    if meta:
        vb = meta.get("video_bitrate") or meta.get("bitrate")
        if vb is not None and float(vb) > 0:
            return round(float(vb) / 1000.0, 1)
    if size_bytes and duration and float(duration) > 0:
        return round((float(size_bytes) * 8.0) / (float(duration) * 1000.0), 1)
    return None


def probe_stream_path_metrics(
    original_path: str,
    output_path: str,
) -> Dict[str, Any]:
    """
    Verifies frame count match, PTS start offset, and PTS/timeline drift between original and compressed streams.
    """
    def _probe_pts(filepath: str) -> Optional[List[float]]:
        cmd = [
            settings.ffprobe_path,
            "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "packet=pts_time",
            "-of", "csv=p=0",
            filepath,
        ]
        res = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            shell=False,
            check=False,
        )
        if res.returncode != 0:
            return None
        pts_vals: List[float] = []
        for line in res.stdout.splitlines():
            s = line.strip().rstrip(",")
            if not s or s == "N/A":
                continue
            try:
                pts_vals.append(float(s))
            except ValueError:
                continue
        return pts_vals

    orig_pts = _probe_pts(original_path)
    out_pts = _probe_pts(output_path)
    if not orig_pts or not out_pts:
        return {
            "probed": False,
            "original_frames": len(orig_pts) if orig_pts else None,
            "output_frames": len(out_pts) if out_pts else None,
            "frame_count_match": None,
            "pts_offset_s": None,
            "pts_drift_s": None,
        }

    orig_frames = len(orig_pts)
    out_frames = len(out_pts)
    orig_start = min(orig_pts)
    out_start = min(out_pts)
    orig_span = max(orig_pts) - orig_start
    out_span = max(out_pts) - out_start

    pts_offset_s = round(out_start - orig_start, 4)
    pts_drift_s = round(abs(out_span - orig_span), 4)
    frame_count_match = (orig_frames == out_frames)

    return {
        "probed": True,
        "original_frames": orig_frames,
        "output_frames": out_frames,
        "frame_count_match": frame_count_match,
        "pts_offset_s": pts_offset_s,
        "pts_drift_s": pts_drift_s,
    }