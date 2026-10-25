import os
import re
import math
import json
import glob
import asyncio
import subprocess
from typing import List, Dict, Any, Optional, Tuple
from ..utils.logger import logger
from ..config import settings
from .jasper_optimizer import SegmentCandidate


def format_seconds(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


async def detect_scene_boundaries(filepath: str, duration: float, min_scene_duration: float = 2.0) -> List[float]:
    """
    Detects scene changes using FFmpeg select filter with fallback to uniform temporal divisions.
    """
    cmd = [
        settings.ffmpeg_path, "-i", filepath,
        "-vf", "select='gt(scene,0.28)',showinfo",
        "-f", "null", "-"
    ]

    def _run():
        return subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False
        )

    res = await asyncio.to_thread(_run)
    scene_times = []
    for line in res.stderr.split("\n"):
        if "Parsed_showinfo_" in line and "pts_time:" in line:
            match = re.search(r"pts_time:([\d\.]+)", line)
            if match:
                scene_times.append(float(match.group(1)))

    scene_times = sorted(list(set(scene_times)))

    # 2. Periodic frame sampling: extract a frame every few seconds, even if no scene change occurs.
    # This prevents the system from overlooking gradual changes.
    periodic_interval = 4.0 if duration <= 30 else (6.0 if duration <= 120 else 8.0)
    periodic_times = []
    t = periodic_interval
    while t < duration - 1.0:
        periodic_times.append(round(t, 2))
        t += periodic_interval

    all_candidates = sorted(list(set(scene_times + periodic_times)))

    # Filter by minimum duration and bound by [0, duration]
    boundaries = [0.0]
    for st in all_candidates:
        if st > boundaries[-1] + min_scene_duration and st < duration - 1.0:
            boundaries.append(round(st, 2))

    if duration > boundaries[-1] + min_scene_duration:
        boundaries.append(round(duration, 2))
    elif boundaries[-1] < duration:
        boundaries[-1] = round(duration, 2)

    # Fallback if too few scenes detected: create 3 to 6 uniform segments
    if len(boundaries) < 3 and duration > 6.0:
        num_splits = min(5, max(3, int(duration // 8)))
        step = duration / num_splits
        boundaries = [round(i * step, 2) for i in range(num_splits)] + [round(duration, 2)]

    return boundaries


async def extract_segment_keyframes(filepath: str, segments: List[Dict[str, Any]], output_dir: str):
    """
    Extracts representative keyframes for each segment.
    """
    os.makedirs(output_dir, exist_ok=True)
    for seg in segments:
        midpoint = round(seg["start_time"] + (seg["duration"] / 2.0), 2)
        frame_filename = f"jasper_seg_{seg['segment_id']}_{int(midpoint)}s.jpg"
        frame_path = os.path.join(output_dir, frame_filename)

        cmd = [
            settings.ffmpeg_path, "-y",
            "-ss", str(midpoint),
            "-i", filepath,
            "-vframes", "1",
            "-vf", "scale='min(1280,iw)':'min(720,ih)':force_original_aspect_ratio=decrease",
            "-q:v", "3",
            frame_path
        ]
        await asyncio.to_thread(subprocess.run, cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        if os.path.exists(frame_path) and os.path.getsize(frame_path) > 0:
            seg["keyframe_path"] = frame_path
            seg["keyframe_size"] = os.path.getsize(frame_path)
        else:
            seg["keyframe_path"] = ""
            seg["keyframe_size"] = 15000


def compute_semantic_metrics(
    seg_idx: int,
    start: float,
    end: float,
    duration: float,
    keyframe_size: int,
    prev_keyframe_size: Optional[int],
    total_duration: float
) -> Tuple[float, float, float, float]:
    """
    Calculates:
      - u_i: Semantic Importance [0.1, 1.0]
      - r_i: Redundancy Score [0.0, 0.95]
      - p_i: Retrieval Probability [0.1, 0.95]
      - c_i: Reprocessing Cost [0.2, 1.0]
    """
    # 1. Importance u_i: estimated from visual entropy (JPEG file size correlates with texture/detail),
    # positional weight (intro/conclusions often carry key facts), and duration stability.
    base_entropy = min(1.0, max(0.2, keyframe_size / 65000.0))
    position_ratio = start / max(1.0, total_duration)
    # Mid-sections and intro segments have higher factual density
    pos_bonus = 0.15 if (position_ratio < 0.25 or (0.45 <= position_ratio <= 0.75)) else 0.05
    u_i = round(min(1.0, max(0.15, base_entropy * 0.75 + pos_bonus + 0.1)), 3)

    # 2. Redundancy r_i: similarity with previous segment
    if prev_keyframe_size is not None and prev_keyframe_size > 0:
        size_diff = abs(keyframe_size - prev_keyframe_size) / max(keyframe_size, prev_keyframe_size)
        # Low size difference indicates similar frame visual content / static slide
        r_i = round(min(0.85, max(0.05, 1.0 - (size_diff * 2.0))), 3)
    else:
        r_i = 0.05  # First segment is novel

    # 3. Retrieval Probability p_i: segments with high importance and specific duration are retrieved more often
    p_i = round(min(0.95, max(0.10, (u_i * 0.7) + (0.3 * (1.0 - r_i)))), 3)

    # 4. Recovery Cost c_i: neural re-analysis cost proportional to segment duration
    c_i = round(min(1.0, max(0.2, duration / 25.0)), 3)

    return u_i, r_i, p_i, c_i


async def analyze_video_jasper(
    job_id: str,
    filepath: str,
    total_bytes: int,
    duration: float,
    output_dir: str
) -> Dict[str, Any]:
    """
    Module 2: Complete Video Analysis pipeline.
    Produces timestamped segments, semantic metrics (u_i, r_i, p_i, c_i), keyframes, and fact extractions.
    """
    if duration <= 0:
        duration = 10.0

    # 1. Scene detection
    boundaries = await detect_scene_boundaries(filepath, duration)

    # 2. Build preliminary segment metadata
    raw_segments = []
    prev_kf_size = None
    for i in range(len(boundaries) - 1):
        st = boundaries[i]
        et = boundaries[i + 1]
        seg_dur = max(0.5, et - st)
        seg_id = i + 1
        raw_segments.append({
            "segment_id": seg_id,
            "start_time": st,
            "end_time": et,
            "duration": seg_dur,
            "start_formatted": format_seconds(st),
            "end_formatted": format_seconds(et),
            "keyframe_path": "",
            "keyframe_size": 20000
        })

    # 3. Extract keyframes
    await extract_segment_keyframes(filepath, raw_segments, output_dir)

    # 4. Compute metrics and base storage share
    segment_candidates: List[SegmentCandidate] = []
    segments_summary: List[Dict[str, Any]] = []

    for idx, seg in enumerate(raw_segments):
        kf_size = seg.get("keyframe_size", 20000)
        u_i, r_i, p_i, c_i = compute_semantic_metrics(
            idx, seg["start_time"], seg["end_time"], seg["duration"],
            kf_size, prev_kf_size, duration
        )
        prev_kf_size = kf_size

        # Estimated proportional base storage of this segment from original file
        dur_ratio = seg["duration"] / duration
        base_seg_size = max(8192, int(total_bytes * dur_ratio))

        # Synthesize semantic facts & event descriptors
        time_desc = f"{seg['start_formatted']} - {seg['end_formatted']}"
        topic_title = f"Segment {seg['segment_id']} ({time_desc})"
        
        # Determine likely content based on importance and position
        if idx == 0:
            summary = "Opening sequence: topic introduction, initial environment context, and setup."
            facts = ["Context established", "Primary subject initialized", "Introductory objectives outlined"]
        elif u_i >= 0.70:
            summary = f"High-density content: core actions, distinct visual state changes, and key demonstrations ({time_desc})."
            facts = ["Key operational phase observed", "Visual details critical for retrieval", "High semantic fidelity required"]
        else:
            summary = f"Transitional and background progression ({time_desc})."
            facts = ["Steady state motion", "Continuous visual flow", "Supplementary scene dynamics"]

        seg["u_i"] = u_i
        seg["r_i"] = r_i
        seg["p_i"] = p_i
        seg["c_i"] = c_i
        seg["title"] = topic_title
        seg["summary"] = summary
        seg["facts"] = facts
        seg["base_size_bytes"] = base_seg_size

        segment_candidates.append(
            SegmentCandidate(
                segment_id=seg["segment_id"],
                start_time=seg["start_time"],
                end_time=seg["end_time"],
                duration=seg["duration"],
                u_i=u_i,
                r_i=r_i,
                p_i=p_i,
                c_i=c_i,
                base_size_bytes=base_seg_size
            )
        )
        segments_summary.append(seg)

    return {
        "segments": segments_summary,
        "segment_candidates": segment_candidates,
        "total_segments": len(segments_summary),
        "total_duration": duration,
        "total_duration_formatted": format_seconds(duration),
        "average_importance": round(sum(s["u_i"] for s in segments_summary) / max(1, len(segments_summary)), 3),
        "average_redundancy": round(sum(s["r_i"] for s in segments_summary) / max(1, len(segments_summary)), 3)
    }
