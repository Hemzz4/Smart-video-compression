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
from .jasper_optimizer import JasperOptimizer, SegmentCandidate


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
        settings.ffmpeg_path, "-nostdin", "-i", filepath,
        "-vf", "select='gt(scene,0.28)',showinfo",
        "-f", "null", "-"
    ]

    def _run():
        return subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False
        )

    res = await asyncio.to_thread(_run)
    if res.returncode != 0:
        logger.warning(f"FFmpeg scene boundary detection returned code {res.returncode}: {(res.stderr or '').strip()[-200:]}")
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

    # Fallback if too few scenes detected: create 2 to 5 uniform segments when duration >= 4s
    if len(boundaries) < 3 and duration >= 4.0:
        num_splits = min(5, max(2, int(duration // 3.0)))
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
            settings.ffmpeg_path, "-nostdin", "-y",
            "-ss", str(midpoint),
            "-i", filepath,
            "-vframes", "1",
            "-vf", "scale='min(1280,iw)':'min(720,ih)':force_original_aspect_ratio=decrease",
            "-q:v", "3",
            frame_path
        ]
        kf_res = await asyncio.to_thread(
            subprocess.run, cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False
        )
        if kf_res.returncode != 0:
            logger.warning(f"Keyframe extraction failed for segment {seg['segment_id']} (exit {kf_res.returncode}).")

        if kf_res.returncode == 0 and os.path.exists(frame_path) and os.path.getsize(frame_path) > 0:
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


async def populate_segment_contexts(
    allocations: List[Dict[str, Any]],
    model_name: Optional[str] = None,
    api_key: Optional[str] = None,
    caption_cache: Optional[Dict[Tuple[int, int], Tuple[str, List[str]]]] = None,
) -> None:
    """
    Populates each segment's `summary` and `facts` proportionally to its allocated
    context token budget `z_i`:
      - z_i == 0 (`source_only`): stores no visual description (metadata pointer only).
      - z_i >= 50: extracts real visual details from the segment keyframe capped at `z_i` tokens.
    """
    import base64
    import httpx
    from .nvidia_video_ai import resolve_vision_model, DEFAULT_FLAGSHIP_VISION_MODEL, DEFAULT_FAST_VISION_MODEL

    effective_key = (api_key or "").strip() or settings.nvidia_api_key.strip() or os.environ.get("NVIDIA_API_KEY", "").strip()
    target_model = resolve_vision_model(model_name or DEFAULT_FLAGSHIP_VISION_MODEL)
    cache = caption_cache if caption_cache is not None else {}

    for alloc in allocations:
        seg_id = int(alloc.get("segment_id", 0))
        z_i = int(alloc.get("z_i", 0))
        kf_path = alloc.get("keyframe_path", "")
        time_desc = f"{alloc.get('start_formatted', '')} - {alloc.get('end_formatted', '')}".strip(" -")

        if z_i <= 0:
            alloc["summary"] = ""
            alloc["facts"] = []
            continue

        cached = cache.get((seg_id, z_i))
        if cached is not None:
            alloc["summary"], alloc["facts"] = cached
            continue

        summary_text = ""
        if effective_key and kf_path and os.path.exists(kf_path):
            word_cap = max(12, int(z_i * 0.70))
            if z_i <= 60:
                detail_hint = f"Write ONLY 1 ultra-brief high-level gist sentence (at most {word_cap} words); omit small background details."
            elif z_i <= 180:
                detail_hint = f"Write a concise factual summary in ~{min(word_cap, 90)} words covering the main subjects, actions, clothing/objects, and setting."
            else:
                detail_hint = f"Write a detailed factual visual log (up to {word_cap} words) naming specific clothing colors, objects, sky/lighting colors, pavement/foreground markings, vehicles/vessels, and distant skyline landmarks."

            prompt = (
                f"Describe this video segment frame ({time_desc}) factually for retrieval.\n"
                f"{detail_hint}\n"
                f"Return plain concise sentences of observable facts only."
            )
            with open(kf_path, "rb") as f:
                b64 = base64.b64encode(f.read()).decode("utf-8")

            url = f"{settings.nvidia_base_url.rstrip('/')}/chat/completions"
            headers = {"Authorization": f"Bearer {effective_key}", "Content-Type": "application/json"}
            for cand in [target_model, DEFAULT_FAST_VISION_MODEL]:
                try:
                    payload = {
                        "model": cand,
                        "messages": [{"role": "user", "content": [
                            {"type": "text", "text": prompt},
                            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                        ]}],
                        "max_tokens": max(32, z_i),
                        "temperature": 0.0,
                        "chat_template_kwargs": {"enable_thinking": False},
                    }
                    async with httpx.AsyncClient(timeout=25.0) as client:
                        resp = await client.post(url, headers=headers, json=payload)
                        if resp.status_code == 200:
                            msg_obj = resp.json()["choices"][0]["message"]
                            raw = (msg_obj.get("content") or msg_obj.get("reasoning_content") or "").strip()
                            if raw:
                                words = raw.split()
                                if len(words) > word_cap:
                                    raw = " ".join(words[:word_cap]).rstrip(".,;:") + "."
                                summary_text = raw
                                break
                except Exception as exc:
                    logger.warning(f"Segment context captioning failed on {cand}: {exc}")

        if summary_text:
            sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", summary_text) if s.strip()]
            alloc["summary"] = summary_text
            alloc["facts"] = sentences[:8]
            cache[(seg_id, z_i)] = (summary_text, sentences[:8])
        else:
            alloc["summary"] = alloc.get("summary") or ""
            alloc["facts"] = alloc.get("facts") or []


async def analyze_video_jasper(
    job_id: str,
    filepath: str,
    total_bytes: int,
    duration: float,
    output_dir: str,
    width: Optional[int] = None,
    height: Optional[int] = None,
    fps: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Module 2: Complete Video Analysis pipeline.
    Produces timestamped segments, semantic metrics (u_i, r_i, p_i, c_i), keyframes, and fact extractions.
    """
    if duration <= 0:
        duration = 10.0

    vid_w = int(width or 0)
    vid_h = int(height or 0)
    vid_fps = float(fps or 0.0)
    if vid_w <= 0 or vid_h <= 0 or vid_fps <= 0.0:
        try:
            from ..utils.ffmpeg import extract_metadata
            meta = await extract_metadata(filepath)
            vid_w = vid_w or int(meta.get("width") or 1280)
            vid_h = vid_h or int(meta.get("height") or 720)
            vid_fps = vid_fps or float(meta.get("fps") or 30.0)
        except Exception:
            vid_w = vid_w or 1280
            vid_h = vid_h or 720
            vid_fps = vid_fps or 30.0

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

        # Estimated proportional base storage of this segment from original file (geometry-scaled floor)
        dur_ratio = seg["duration"] / duration
        geom_floor = JasperOptimizer.compute_min_segment_bytes(
            seg["duration"], width=vid_w, height=vid_h, fps=vid_fps
        )
        min_seg_floor = max(128, min(geom_floor, int(total_bytes * 0.05)))
        base_seg_size = max(min_seg_floor, int(total_bytes * dur_ratio))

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
                base_size_bytes=base_seg_size,
                width=vid_w,
                height=vid_h,
                fps=vid_fps,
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
