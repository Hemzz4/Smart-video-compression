import os
import asyncio
import subprocess
import json
from ..jobs import manager
from ..config import settings
from ..utils.logger import logger

async def process_compression(job_id: str, filepath: str):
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
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                shell=False,
                check=False
            )

        manager.update_job(job_id, progress=50, message="Compressing video (this may take a while)...")

        result = await asyncio.to_thread(run_ffmpeg)

        if result.returncode != 0:
            raise Exception(f"FFmpeg encoding failed (exit code {result.returncode}): {result.stderr.strip()[-500:]}")

        if not os.path.exists(output_filepath):
            raise Exception("FFmpeg completed but output file is missing.")

        # Record compression stats in metadata
        original_size = os.path.getsize(filepath)
        compressed_size = os.path.getsize(output_filepath)
        
        # Fallback: if the compressed video is larger than or equal to the original,
        # it means the video is already highly compressed and we couldn't improve it.
        # So we just keep the original file.
        if compressed_size >= original_size:
            logger.info(f"Compressed size ({compressed_size}) >= Original ({original_size}). Keeping original.")
            import shutil
            shutil.copy2(filepath, output_filepath)
            compressed_size = original_size
            crf = "original"
            preset = "original"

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
            "compressed_size_bytes": compressed_size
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