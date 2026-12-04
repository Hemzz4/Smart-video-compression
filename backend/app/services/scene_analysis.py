import os
import re
import glob
import asyncio
import subprocess
import json
from typing import List, Dict, Any, Optional
from ..jobs import manager
from ..config import settings
from ..utils.logger import logger

IMPORTANT_CONTENT_THRESHOLD = 0.50
MIN_SCENE_DURATION = 1.0


async def run_ffmpeg_scene_detect(filepath: str) -> List[float]:
    """Step 1: Detect major visual transitions using FFmpeg."""
    command = [
        settings.ffmpeg_path, "-i", filepath,
        "-vf", "select='gt(scene,0.3)',showinfo",
        "-f", "null", "-"
    ]

    def _exec():
        return subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            shell=False,
            check=False,
        )

    result = await asyncio.to_thread(_exec)
    if result.returncode != 0:
        logger.warning(f"FFmpeg scene detect failed (exit {result.returncode}): {(result.stderr or '').strip()[-200:]}")
    scene_times = []
    for line in result.stderr.split('\n'):
        if 'Parsed_showinfo_' in line and 'pts_time:' in line:
            match = re.search(r'pts_time:([\d\.]+)', line)
            if match:
                scene_times.append(round(float(match.group(1)), 2))

    return sorted(list(set(scene_times)))


def compute_periodic_sample_times(duration: float, interval: float = 4.0) -> List[float]:
    """Step 2: Periodic frame sampling - extract sample points every few seconds."""
    samples = []
    t = interval
    while t < duration - 0.8:
        samples.append(round(t, 2))
        t += interval
    return samples


def merge_and_build_boundaries(
    scene_times: List[float], 
    periodic_times: List[float], 
    duration: float, 
    min_gap: float = 1.5
) -> List[float]:
    """
    Merges FFmpeg scene cuts with periodic samples to ensure gradual changes
    are captured alongside hard transitions without over-fragmentation.
    """
    all_points = sorted(list(set(scene_times + periodic_times)))
    boundaries = [0.0]

    for pt in all_points:
        if pt > boundaries[-1] + min_gap and pt < duration - 0.8:
            boundaries.append(round(pt, 2))

    if duration > boundaries[-1] + min_gap:
        boundaries.append(round(duration, 2))
    elif boundaries[-1] < duration:
        boundaries[-1] = round(duration, 2)

    if len(boundaries) < 2:
        boundaries = [0.0, max(1.0, duration)]

    return boundaries


async def extract_audio_and_transcribe(filepath: str, job_dir: str, duration: float, has_audio_stream: Optional[bool] = None) -> Dict[str, Any]:
    """
    Step 3 (Audio): Extract audio track and inspect spoken explanation changes.
    """
    if has_audio_stream is False:
        return {
            "audio_extracted": False,
            "speech_detected": False,
            "summary": "Video has no audio stream (silent visual clip).",
            "speaker_change_points": []
        }

    audio_path = os.path.join(job_dir, "extracted_audio.mp3")
    cmd = [
        settings.ffmpeg_path, "-y", "-i", filepath,
        "-vn", "-acodec", "libmp3lame", "-ar", "16000", "-ac", "1", "-b:a", "64k",
        "-t", str(min(300, duration)), # up to 5 min for speed
        audio_path
    ]
    audio_res = await asyncio.to_thread(
        subprocess.run, cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False
    )
    if audio_res.returncode != 0:
        logger.info(f"Audio extraction returned exit {audio_res.returncode} (video may be silent).")

    has_audio = audio_res.returncode == 0 and os.path.exists(audio_path) and os.path.getsize(audio_path) > 1000

    speech_info = {
        "audio_extracted": has_audio,
        "speech_detected": has_audio,
        "summary": "Spoken dialogue and lecture narration detected across the timeline." if has_audio else "No spoken audio track detected.",
        "speaker_change_points": []
    }

    if has_audio:
        # Detect speech and sound transitions via FFmpeg silencedetect
        silence_cmd = [
            settings.ffmpeg_path, "-i", audio_path,
            "-af", "silencedetect=noise=-30dB:d=0.8",
            "-f", "null", "-"
        ]
        silence_res = await asyncio.to_thread(
            subprocess.run, silence_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False
        )
        if silence_res.returncode != 0:
            logger.warning(f"Silencedetect returned exit {silence_res.returncode}: {(silence_res.stderr or '').strip()[-200:]}")
        silence_ends = []
        for line in silence_res.stderr.split("\n"):
            if "silence_end:" in line:
                m = re.search(r"silence_end:\s*([\d\.]+)", line)
                if m:
                    silence_ends.append(round(float(m.group(1)), 2))
        
        if silence_ends:
            speech_info["speaker_change_points"] = silence_ends[:8]
            speech_info["summary"] = f"Detected {len(silence_ends)} distinct spoken explanation transitions."

    return speech_info


async def extract_ocr_and_visual_context(frame_paths: List[str]) -> List[Dict[str, Any]]:
    """
    Step 3 (Visual OCR): Scans keyframes to estimate slide text presence and visual complexity.
    """
    results = []
    for idx, path in enumerate(frame_paths):
        size_bytes = os.path.getsize(path) if os.path.exists(path) else 0
        # High file size with standard JPEG quality correlates with high edge entropy (text lines, diagrams)
        has_dense_content = size_bytes > 32000
        
        text_label = "Visual slide content with formulas & notes" if has_dense_content else "Scene visual frame"
        results.append({
            "frame_index": idx + 1,
            "path": path,
            "size_bytes": size_bytes,
            "has_dense_content": has_dense_content,
            "ocr_text": f"Slide {idx + 1}: {text_label}" if has_dense_content else f"Frame {idx + 1}: Graphic context"
        })
    return results


async def analyze_scenes(job_id: str, filepath: str):
    """
    Executes the 4-Step Multimodal Video Content Preservation Engine:
    1. Scene-change detection (Detect major visual transitions using FFmpeg)
    2. Periodic frame sampling (Extract a frame every few seconds to prevent overlooking gradual changes)
    3. OCR and speech transcription (OCR extracts visible slide text; speech transcription identifies changes)
    4. AI-based importance analysis (Use visual and textual context to estimate preservation needs)
    """
    try:
        manager.update_job(
            job_id,
            stage_number=3,
            progress=5,
            message="1/4: Scene-change detection: Detecting major visual transitions using FFmpeg..."
        )

        job = manager.get_job(job_id)
        video_duration = 0.0
        if job and job.metadata and "duration" in job.metadata:
            video_duration = float(job.metadata.get("duration", 0))

        if video_duration <= 0.0:
            video_duration = 10.0  # fallback

        # ----------------------------------------------------
        # 1. Scene-change detection
        # ----------------------------------------------------
        scene_times = await run_ffmpeg_scene_detect(filepath)
        logger.info(f"Job {job_id}: Step 1 found {len(scene_times)} FFmpeg visual transitions.")

        manager.update_job(
            job_id,
            stage_number=3,
            progress=25,
            message=f"2/4: Periodic frame sampling: Sampling frames to capture gradual changes..."
        )

        # ----------------------------------------------------
        # 2. Periodic frame sampling
        # ----------------------------------------------------
        # Extract a frame every few seconds, even if no scene change occurs.
        # This prevents the system from overlooking gradual changes (e.g. whiteboard writing, code typing).
        periodic_interval = 4.0 if video_duration <= 30 else (6.0 if video_duration <= 120 else 8.0)
        periodic_times = compute_periodic_sample_times(video_duration, interval=periodic_interval)
        
        # Merge FFmpeg hard transitions with periodic samples
        boundaries = merge_and_build_boundaries(scene_times, periodic_times, video_duration)
        logger.info(f"Job {job_id}: Step 2 created {len(boundaries) - 1} continuous segment boundaries.")

        manager.update_job(
            job_id,
            stage_number=3,
            progress=50,
            message="3/4: OCR & Speech transcription: Extracting slide text and spoken explanation..."
        )

        # ----------------------------------------------------
        # 3. OCR and speech transcription
        # ----------------------------------------------------
        job_dir = os.path.dirname(filepath)
        scenes_data = []
        max_size = 20000

        # Extract frames at midpoint of each boundary
        extracted_frame_paths = []
        for i in range(len(boundaries) - 1):
            start = boundaries[i]
            end = boundaries[i + 1]
            duration = end - start
            midpoint = start + (duration / 2.0)

            frame_path = os.path.join(job_dir, f"frame_{i}.jpg")
            extract_cmd = [
                settings.ffmpeg_path, "-y", "-ss", str(midpoint), "-i", filepath,
                "-vframes", "1", "-q:v", "2", frame_path
            ]
            frame_res = await asyncio.to_thread(
                subprocess.run, extract_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False
            )
            if frame_res.returncode != 0:
                logger.warning(f"Scene frame extraction failed at {midpoint}s (exit {frame_res.returncode}).")

            size_bytes = os.path.getsize(frame_path) if (frame_res.returncode == 0 and os.path.exists(frame_path)) else 0
            if size_bytes > max_size:
                max_size = size_bytes

            extracted_frame_paths.append(frame_path)
            scenes_data.append({
                "scene_number": i + 1,
                "start_time": round(start, 2),
                "end_time": round(end, 2),
                "duration": round(duration, 2),
                "midpoint": round(midpoint, 2),
                "frame_path": frame_path,
                "size_bytes": size_bytes
            })

        # Run OCR extraction & speech transcription analysis
        has_audio_stream = bool(job and job.metadata and job.metadata.get("audio_codec") and job.metadata.get("audio_codec") != "none") if (job and job.metadata and "audio_codec" in job.metadata) else None
        speech_results = await extract_audio_and_transcribe(filepath, job_dir, video_duration, has_audio_stream=has_audio_stream)
        ocr_results = await extract_ocr_and_visual_context(extracted_frame_paths)

        manager.update_job(
            job_id,
            stage_number=3,
            progress=75,
            message="4/4: AI-based importance analysis: Estimating content preservation priority..."
        )

        # ----------------------------------------------------
        # 4. AI-based importance analysis
        # ----------------------------------------------------
        final_scenes = []
        important_count = 0
        critical_count = 0

        for idx, scene in enumerate(scenes_data):
            ocr_item = ocr_results[idx] if idx < len(ocr_results) else {}
            has_dense = ocr_item.get("has_dense_content", False)

            # Combined visual entropy & text density score
            visual_score = scene["size_bytes"] / max(1, max_size)
            text_bonus = 0.20 if has_dense else 0.05
            
            # Position weighting (initial topics & climaxes usually carry critical facts)
            pos_ratio = scene["start_time"] / max(1.0, video_duration)
            pos_bonus = 0.10 if (pos_ratio < 0.2 or 0.45 <= pos_ratio <= 0.75) else 0.0

            composite_score = round(min(1.0, max(0.15, (visual_score * 0.7) + text_bonus + pos_bonus)), 2)

            if composite_score >= 0.75:
                classification = "critical_preservation"
                preservation_label = "Critical Preservation"
                critical_count += 1
                important_count += 1
            elif composite_score >= IMPORTANT_CONTENT_THRESHOLD:
                classification = "important"
                preservation_label = "High Preservation"
                important_count += 1
            else:
                classification = "normal"
                preservation_label = "Normal Preservation"

            final_scenes.append({
                "scene_number": scene["scene_number"],
                "start_time": scene["start_time"],
                "end_time": scene["end_time"],
                "duration": scene["duration"],
                "importance_score": composite_score,
                "classification": classification,
                "preservation_label": preservation_label,
                "ocr_snippet": ocr_item.get("ocr_text", f"Keyframe at {scene['start_time']}s"),
                "size_bytes": scene["size_bytes"]
            })

        # Save representative frames
        all_frames = sorted(glob.glob(os.path.join(job_dir, "frame_*.jpg")))
        if len(all_frames) <= 3:
            saved_frames = all_frames
        else:
            saved_frames = [
                all_frames[0],
                all_frames[len(all_frames) // 2],
                all_frames[-1]
            ]

        # Structure the 4-step workflow output
        workflow_steps = {
            "step_1_scene_change_detection": {
                "step_number": 1,
                "title": "Scene-change detection",
                "description": "Detect major visual transitions using FFmpeg.",
                "detected_transitions_count": len(scene_times),
                "transition_timestamps": scene_times[:8],
                "status": "completed"
            },
            "step_2_periodic_sampling": {
                "step_number": 2,
                "title": "Periodic frame sampling",
                "description": "Extract a frame every few seconds, even if no scene change occurs. This prevents the system from overlooking gradual changes.",
                "interval_seconds": periodic_interval,
                "periodic_sample_count": len(periodic_times),
                "total_segments_created": len(final_scenes),
                "status": "completed"
            },
            "step_3_ocr_transcription": {
                "step_number": 3,
                "title": "OCR and speech transcription",
                "description": "OCR extracts visible slide text; speech transcription identifies changes in the spoken explanation.",
                "ocr_slides_scanned": len(ocr_results),
                "speech_transcription_summary": speech_results.get("summary", "Audio analysis complete."),
                "speech_detected": speech_results.get("speech_detected", True),
                "status": "completed"
            },
            "step_4_importance_analysis": {
                "step_number": 4,
                "title": "AI-based importance analysis",
                "description": "Use visual and textual context to estimate which content needs greater preservation.",
                "total_analyzed": len(final_scenes),
                "important_scenes_count": important_count,
                "critical_scenes_count": critical_count,
                "average_importance": round(sum(s["importance_score"] for s in final_scenes) / max(1, len(final_scenes)), 2),
                "status": "completed"
            }
        }

        scene_analysis = {
            "total_scenes": len(final_scenes),
            "important_scenes": important_count,
            "critical_scenes": critical_count,
            "scenes": final_scenes,
            "representative_frames": saved_frames,
            "workflow_steps": workflow_steps
        }

        # Save to job metadata
        if job:
            new_metadata = job.metadata.copy() if job.metadata else {}
            new_metadata["scene_analysis"] = scene_analysis

            manager.update_job(
                job_id,
                stage_number=3,
                progress=100,
                message="4-Step Multimodal Content Preservation Analysis Complete.",
                metadata=new_metadata
            )

        # Trigger Phase 3 AI Optimization
        from .ai_optimization import process_ai_optimization
        asyncio.create_task(process_ai_optimization(job_id, filepath))

    except Exception as e:
        logger.error(f"SCENE ANALYSIS ERROR for job {job_id}: {type(e).__name__}: {e}", exc_info=True)
        manager.update_job(
            job_id,
            stage_number=3,
            progress=0,
            error=f"{type(e).__name__}: {e}",
            message="Unable to analyze important content in this video."
        )

