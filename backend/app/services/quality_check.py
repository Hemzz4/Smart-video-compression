import asyncio
import os
import json
from ..jobs import manager
from ..utils.ffmpeg import extract_metadata
from ..utils.logger import logger
from .result_validation import validate_video_result

async def process_quality_check(job_id: str, filepath: str):
    """
    Phase 5: Checking Quality
    Validates the compressed video output using FFprobe.
    """
    try:
        manager.update_job(
            job_id,
            stage_number=6,
            progress=10,
            message="Validating compressed video streams..."
        )
        
        job = manager.get_job(job_id)
        if not job or not job.metadata:
            raise Exception("Job metadata not found.")

        # Extract metadata for the NEW compressed file
        compressed_metadata = await extract_metadata(filepath)

        manager.update_job(job_id, progress=50, message="Comparing output against target plan...")

        # Validate the generated media and the numerical results without changing
        # the result values produced by the compression pipeline.
        original_path = job.input_file
        original_metadata = None
        if original_path and os.path.exists(original_path):
            original_metadata = await extract_metadata(original_path)

        compression_results = (job.metadata or {}).get("compression_results", {})
        orig_bytes = compression_results.get("original_size_bytes")
        comp_bytes = compression_results.get("compressed_size_bytes")
        reported_reduction = compression_results.get("size_reduction_pct")
        validation = validate_video_result(
            original_path=original_path,
            output_path=filepath,
            original_metadata=original_metadata,
            output_metadata=compressed_metadata,
            original_size_bytes=orig_bytes,
            output_size_bytes=comp_bytes,
            reported_size_reduction_pct=reported_reduction,
            reported_budget_met=compression_results.get("budget_met"),
            budget_bytes=compression_results.get("budget_bytes"),
            psnr_db=compression_results.get("psnr_db"),
            ssim=compression_results.get("ssim"),
            vmaf=compression_results.get("vmaf"),
            psnr_capped=bool(compression_results.get("psnr_capped", False)),
            vmaf_model=compression_results.get("vmaf_model"),
            vmaf_subsample=compression_results.get("vmaf_subsample"),
            original_bitrate_kbps=compression_results.get("original_bitrate_kbps"),
            output_bitrate_kbps=compression_results.get("output_bitrate_kbps"),
            encode_time_sec=compression_results.get("encode_time_sec"),
            crf_used=compression_results.get("crf_used"),
            compression_mode=compression_results.get("compression_mode") or "fixed_crf",
            execution_path=compression_results.get("execution_path") or "FIXED_CRF",
            path_verified=compression_results.get("path_verified"),
            fallback_used=compression_results.get("fallback_used"),
            fallback_reason=compression_results.get("fallback_reason"),
            segment_allocations=compression_results.get("segment_allocations"),
        )

        calc_metrics = validation.get("calculated_metrics", {})
        new_metadata = job.metadata.copy()
        new_metadata["quality_check"] = {
            "method": "metadata_and_perceptual_validation" if compression_results.get("psnr_db") is not None else "metadata_validation",
            "status": "passed" if validation["status"] != "failed" else "failed",
            "integrity_status": "passed" if validation["status"] != "failed" else "failed",
            "quality_threshold_passed": calc_metrics.get("quality_threshold_passed"),
            "compressed_metadata": compressed_metadata,
            "result_validation": validation
        }

        if validation["status"] == "failed":
            raise Exception(
                "Result validation failed: " + "; ".join(validation["errors"][:3])
            )

        manager.update_job(
            job_id,
            stage_number=6,
            progress=100,
            message="Quality check passed successfully.",
            metadata=new_metadata
        )

        # Trigger Stage 7: Ready to Download
        from .ready import process_ready_to_download
        asyncio.create_task(process_ready_to_download(job_id, filepath))

    except Exception as e:
        logger.error(f"QUALITY CHECK ERROR for job {job_id}: {type(e).__name__}: {e}", exc_info=True)

        manager.update_job(
            job_id,
            stage_number=6,
            progress=0,
            error=f"{type(e).__name__}: {e}",
            message="Failed to verify compressed video quality."
        )
