import os
import time
import asyncio
import subprocess
import json
from typing import Optional
from ..jobs import manager
from ..config import settings
from ..utils.logger import logger
from ..utils.ffmpeg import (
    compute_bitrate_kbps,
    extract_metadata,
    get_encoder_environment,
    probe_format_info,
    probe_stream_path_metrics,
)
from .jasper_compression import compute_psnr_ssim, compute_vmaf

async def process_compression(job_id: str, filepath: str, budget_bytes: Optional[int] = None):
    """
    Phase 4: Compressing Video
    Applies the compression strategy generated in Phase 3.
    """
    try:
        manager.update_job(
            job_id,
            stage_number=5,
            progress=10,
            message="Initializing video compression..."
        )

        job = manager.get_job(job_id)
        if not job or not job.metadata:
            raise Exception("Job metadata not found.")

        optimization_plan = job.metadata.get("optimization_plan")
        if not optimization_plan:
            raise Exception("No optimization plan found. Did Phase 3 complete successfully?")

        # Determine target output file
        # We always output mp4 as requested
        job_dir = os.path.dirname(filepath)
        output_filename = f"optimized_{job_id[:8]}.mp4"
        output_filepath = os.path.join(job_dir, output_filename)

        compress_msg = "Executing AI-optimized encoding..."
        manager.update_job(
            job_id,
            stage_number=5,
            progress=20,
            message=compress_msg
        )
        
        # Build FFmpeg command based on optimization plan
        target_res = optimization_plan.get("target_resolution", "")
        vcodec = optimization_plan.get("target_video_codec", "libx264")
        acodec = optimization_plan.get("target_audio_codec", "aac")
        abitrate = optimization_plan.get("target_audio_bitrate", "128k")
        
        # Retrieve GPT-4o recommendations
        crf = optimization_plan.get("crf", "28")
        preset = optimization_plan.get("preset", "faster")
        tune = optimization_plan.get("tune", "")

        command = [
            settings.ffmpeg_path,
            "-nostdin",
            "-y", # overwrite
            "-i", filepath,
        ]

        # Resolution scaling if needed
        if target_res and "x" in target_res:
            w, h = target_res.split("x")
            # Force even dimensions for libx264
            command.extend(["-vf", f"scale={w}:{h},format=yuv420p"])

        command.extend([
            "-c:v", vcodec,
            "-crf", crf,
            "-preset", preset,
            "-c:a", acodec,
            "-b:a", abitrate,
            "-movflags", "+faststart", # Optimize for web playback
            "-pix_fmt", "yuv420p", # Ensure broad compatibility
        ])

        # Cap maxrate to the original video bitrate to prevent file bloat
        original_bitrate = job.metadata.get("video_bitrate", 0)
        if original_bitrate and original_bitrate > 0:
            command.extend([
                "-maxrate", str(original_bitrate),
                "-bufsize", str(original_bitrate * 2)
            ])

        if tune:
            # Validate tune against codec to prevent FFmpeg option errors
            if vcodec == "libx265":
                if tune in ["grain", "fastdecode", "zerolatency", "animation"]:
                    command.extend(["-tune", tune])
                elif tune == "film":
                    command.extend(["-tune", "grain"])
            elif vcodec == "libx264":
                if tune in ["film", "animation", "grain", "stillimage", "fastdecode", "zerolatency"]:
                    command.extend(["-tune", tune])

        command.append(output_filepath)

        def run_ffmpeg():
            return subprocess.run(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                shell=False,
                check=False
            )

        manager.update_job(job_id, progress=50, message="Compressing video (this may take a while)...")

        encode_start = time.perf_counter()
        result = await asyncio.to_thread(run_ffmpeg)
        encode_time_sec = round(time.perf_counter() - encode_start, 2)

        if result.returncode != 0:
            raise Exception(f"FFmpeg encoding failed (exit code {result.returncode}): {(result.stderr or '').strip()[-500:]}")

        if not os.path.exists(output_filepath) or os.path.getsize(output_filepath) == 0:
            raise Exception("FFmpeg completed but output file is missing or empty.")

        # Read container sizes via ffprobe format.size independently of validation's os.stat()
        orig_fmt = await asyncio.to_thread(probe_format_info, filepath)
        comp_fmt = await asyncio.to_thread(probe_format_info, output_filepath)
        original_size = int(orig_fmt.get("size_bytes") or os.stat(filepath).st_size)
        compressed_size = int(comp_fmt.get("size_bytes") or os.stat(output_filepath).st_size)
        fallback_used = False
        fallback_reason = ""
        compression_mode = "fixed_crf"
        execution_path = "FIXED_CRF"

        # Fallback: if the compressed video is larger than or equal to the original,
        # keep the original file and log explicitly that single-pass fallback occurred.
        if compressed_size >= original_size:
            fallback_used = True
            compression_mode = "original_fallback"
            execution_path = "ORIGINAL_FALLBACK"
            fallback_reason = (
                f"Encoded size ({compressed_size} B) >= original ({original_size} B); kept original file."
            )
            logger.warning(f"Job {job_id}: Fallback used — {fallback_reason}")
            import shutil
            shutil.copy2(filepath, output_filepath)
            comp_fmt = await asyncio.to_thread(probe_format_info, output_filepath)
            compressed_size = int(comp_fmt.get("size_bytes") or original_size)
            crf = "original"
            preset = "original"

        size_reduction_pct = round(((original_size - compressed_size) / original_size) * 100.0, 2) if original_size > 0 else 0.0
        plan_budget = optimization_plan.get("budget_bytes")
        effective_budget_bytes = (
            int(budget_bytes)
            if budget_bytes is not None
            else (int(plan_budget) if plan_budget else int(original_size))
        )
        budget_met = bool(compressed_size <= effective_budget_bytes)

        # Measure real PSNR, SSIM, VMAF, canonical bitrates, and independent path verification
        psnr_res = await compute_psnr_ssim(filepath, output_filepath)
        vmaf_res = await compute_vmaf(filepath, output_filepath)
        out_meta = await extract_metadata(output_filepath)
        orig_bitrate_kbps = compute_bitrate_kbps(job.metadata, original_size, job.metadata.get("duration"))
        out_bitrate_kbps = compute_bitrate_kbps(out_meta, compressed_size, out_meta.get("duration"))

        path_metrics = await asyncio.to_thread(probe_stream_path_metrics, filepath, output_filepath)
        orig_fps = float(job.metadata.get("fps") or out_meta.get("fps") or 30.0)
        drift_limit = max(0.05, 1.5 / max(1.0, orig_fps))
        pts_drift = path_metrics.get("pts_drift_s")
        path_verified = (
            (not fallback_used)
            and bool(path_metrics.get("frame_count_match"))
            and pts_drift is not None
            and float(pts_drift) <= drift_limit
        )
        env_info = get_encoder_environment()

        manager.update_job(
            job_id,
            stage_number=5,
            progress=100,
            message="Video compression complete.",
            output_file=output_filepath
        )

        new_metadata = job.metadata.copy()
        new_metadata["compression_results"] = {
            "crf_used": crf,
            "preset_used": preset,
            "original_size_bytes": original_size,
            "compressed_size_bytes": compressed_size,
            "size_reduction_pct": size_reduction_pct,
            "budget_bytes": effective_budget_bytes,
            "budget_met": budget_met,
            "original_bitrate_kbps": orig_bitrate_kbps,
            "output_bitrate_kbps": out_bitrate_kbps,
            "encode_time_sec": encode_time_sec,
            "compression_mode": compression_mode,
            "execution_path": execution_path,
            "path_verified": path_verified,
            "path_metrics": path_metrics,
            "fallback_used": fallback_used,
            "fallback_reason": fallback_reason,
            "psnr_db": psnr_res.get("psnr_db"),
            "ssim": psnr_res.get("ssim"),
            "psnr_capped": bool(psnr_res.get("psnr_capped", False)),
            "vmaf": vmaf_res.get("vmaf"),
            "vmaf_model": vmaf_res.get("vmaf_model"),
            "vmaf_subsample": vmaf_res.get("vmaf_subsample"),
            "environment": {
                **env_info,
                "preset": preset,
                "command_lines": [" ".join(command)],
            },
        }
        
        # Generate Highlight Reel
        scene_analysis = new_metadata.get("scene_analysis", {})
        important_scenes = [s for s in scene_analysis.get("scenes", []) if s.get("classification") == "important"]
        
        if important_scenes:
            highlight_filename = f"highlight_{job_id[:8]}.mp4"
            highlight_filepath = os.path.join(job_dir, highlight_filename)
            
            try:
                select_expr = "+".join([f"between(t,{s['start_time']},{s['end_time']})" for s in important_scenes])
                concat_cmd = [
                    settings.ffmpeg_path, "-y", "-i", output_filepath,
                    "-vf", f"select='{select_expr}',setpts=N/FRAME_RATE/TB",
                    "-af", f"aselect='{select_expr}',asetpts=N/SR/TB",
                    highlight_filepath
                ]
                await asyncio.to_thread(subprocess.run, concat_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
                new_metadata["highlight_file"] = highlight_filepath
            except Exception as he:
                logger.warning(f"Failed to generate highlight reel: {he}")

        manager.update_job(job_id, metadata=new_metadata)

        # Trigger Phase 5: Checking Quality (Stage 6 in UI)
        from .quality_check import process_quality_check
        asyncio.create_task(process_quality_check(job_id, output_filepath)) # Pass output_filepath to quality check!

    except Exception as e:
        logger.error(f"COMPRESSION ERROR for job {job_id}: {type(e).__name__}: {e}", exc_info=True)

        manager.update_job(
            job_id,
            stage_number=5,
            progress=0,
            error=f"{type(e).__name__}: {e}",
            message="Failed to compress video."
        )