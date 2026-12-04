import math
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from ..config import settings
from ..utils.ffmpeg import (
    compute_bitrate_kbps,
    get_encoder_environment,
    probe_format_info,
    probe_stream_path_metrics,
)


PSNR_PASS_THRESHOLD_DB = settings.psnr_pass_threshold_db
SSIM_PASS_THRESHOLD = settings.ssim_pass_threshold
VMAF_PASS_THRESHOLD = settings.vmaf_pass_threshold
INDEPENDENT_DURATION_TOL_S = 0.05


def _check(
    name: str,
    passed: bool,
    message: str,
    severity: str = "error",
    calculated: Optional[str] = None,
) -> Dict[str, Any]:
    item: Dict[str, Any] = {
        "name": name,
        "status": "passed" if passed else ("warning" if severity == "warning" else "failed"),
        "message": message,
    }
    if calculated is not None:
        item["calculated"] = calculated
    return item


def _format_mb(size_bytes: int) -> str:
    return f"{size_bytes / 1_000_000:.2f} MB"


def validate_video_result(
    original_path: Optional[str] = None,
    output_path: Optional[str] = None,
    original_metadata: Optional[Dict[str, Any]] = None,
    output_metadata: Optional[Dict[str, Any]] = None,
    *,
    original_size_bytes: Optional[int] = None,
    output_size_bytes: Optional[int] = None,
    reported_size_reduction_pct: Optional[float] = None,
    reported_duration_preserved: Optional[bool] = None,
    reported_budget_met: Optional[bool] = None,
    budget_bytes: Optional[int] = None,
    psnr_db: Optional[float] = None,
    ssim: Optional[float] = None,
    vmaf: Optional[float] = None,
    original_bitrate_kbps: Optional[float] = None,
    output_bitrate_kbps: Optional[float] = None,
    encode_time_sec: Optional[float] = None,
    crf_used: Optional[Any] = None,
    compression_mode: Optional[str] = None,
    execution_path: Optional[str] = None,
    path_verified: Optional[bool] = None,
    fallback_used: Optional[bool] = None,
    fallback_reason: Optional[str] = None,
    segment_allocations: Optional[List[Dict[str, Any]]] = None,
    boundary_trace: Optional[Dict[str, Any]] = None,
    path_metrics: Optional[Dict[str, Any]] = None,
    vmaf_model: Optional[str] = None,
    vmaf_subsample: Optional[int] = None,
    psnr_capped: Optional[bool] = None,
) -> Dict[str, Any]:
    """
    Non-invasive validation layer for compression results.

    Performs fresh os.stat() and independent FFprobe checks rather than comparing
    circularly against copies derived from the same call.
    """
    checks = []
    errors = []
    warnings = []

    psnr_thresh = float(settings.psnr_pass_threshold_db)
    ssim_thresh = float(settings.ssim_pass_threshold)
    vmaf_thresh = float(settings.vmaf_pass_threshold)
    eff_vmaf_subsample = int(vmaf_subsample if vmaf_subsample is not None else settings.vmaf_subsample)
    env_info = get_encoder_environment()
    eff_vmaf_model = vmaf_model or env_info.get("vmaf_model") or settings.vmaf_model

    disk_original: Optional[int] = None
    disk_output: Optional[int] = None
    probe_orig: Optional[Dict[str, Any]] = None
    probe_out: Optional[Dict[str, Any]] = None
    calculated_reduction: Optional[float] = None
    compression_ratio: Optional[float] = None
    od: Optional[float] = None
    cd: Optional[float] = None
    duration_delta: Optional[float] = None

    original_exists = bool(original_path and os.path.isfile(original_path))
    output_exists = bool(output_path and os.path.isfile(output_path))

    if original_exists and original_path:
        disk_original = int(os.stat(original_path).st_size)
        probe_orig = probe_format_info(original_path)
    if output_exists and output_path:
        disk_output = int(os.stat(output_path).st_size)
        probe_out = probe_format_info(output_path)

    if original_path:
        checks.append(_check(
            "original_file_exists",
            original_exists,
            "Original video file exists." if original_exists else "Original video file was not found.",
            calculated=f"{_format_mb(disk_original)} ({disk_original:,} B)" if disk_original is not None else "Missing",
        ))
    if output_path:
        checks.append(_check(
            "output_file_exists",
            output_exists,
            "Compressed video file exists." if output_exists else "Compressed video file was not found.",
            calculated=f"{_format_mb(disk_output)} ({disk_output:,} B)" if disk_output is not None else "Missing",
        ))

    if original_exists and disk_original is not None:
        indep_orig = (probe_orig or {}).get("size_bytes")
        ref_orig = int(original_size_bytes) if original_size_bytes is not None else indep_orig
        if ref_orig is not None:
            orig_match = (disk_original == int(ref_orig)) and (indep_orig is None or disk_original == int(indep_orig))
            checks.append(_check(
                "original_size_matches_disk",
                orig_match,
                (
                    "Original os.stat() size matches independent FFprobe/pipeline report."
                    if orig_match
                    else f"Original os.stat() size ({disk_original}) differs from reported/FFprobe size ({ref_orig})."
                ),
                calculated=(
                    f"{_format_mb(disk_original)} ({disk_original:,} B)"
                    if orig_match
                    else f"os.stat: {_format_mb(disk_original)} vs Reported: {_format_mb(int(ref_orig))}"
                ),
            ))

    if output_exists and disk_output is not None:
        indep_out = (probe_out or {}).get("size_bytes")
        ref_out = int(output_size_bytes) if output_size_bytes is not None else indep_out
        if ref_out is not None:
            out_match = (disk_output == int(ref_out)) and (indep_out is None or disk_output == int(indep_out))
            checks.append(_check(
                "output_size_matches_disk",
                out_match,
                (
                    "Compressed os.stat() size matches independent FFprobe/pipeline report."
                    if out_match
                    else f"Compressed os.stat() size ({disk_output}) differs from reported/FFprobe size ({ref_out})."
                ),
                calculated=(
                    f"{_format_mb(disk_output)} ({disk_output:,} B)"
                    if out_match
                    else f"os.stat: {_format_mb(disk_output)} vs Reported: {_format_mb(int(ref_out))}"
                ),
            ))

    if output_metadata:
        video_codec = output_metadata.get("video_codec")
        has_video = bool(video_codec)
        out_width = int(output_metadata.get("width", 0) or 0)
        out_height = int(output_metadata.get("height", 0) or 0)
        valid_resolution = out_width > 0 and out_height > 0
        cd = float(output_metadata.get("duration", 0) or 0)
        valid_duration = cd > 0
        checks.append(_check(
            "output_video_stream",
            has_video,
            "Output contains a video stream." if has_video else "Output has no detected video stream.",
            calculated=str(video_codec).upper() if has_video else "None",
        ))
        checks.append(_check(
            "output_resolution",
            valid_resolution,
            "Output resolution is valid." if valid_resolution else "Output resolution is invalid.",
            calculated=f"{out_width}×{out_height}" if valid_resolution else "Invalid",
        ))
        checks.append(_check(
            "output_duration",
            valid_duration,
            "Output duration is valid." if valid_duration else "Output duration is missing or zero.",
            calculated=f"{cd:.2f} s" if valid_duration else "0.00 s",
        ))

        if probe_out and probe_out.get("duration") is not None and valid_duration:
            indep_cd = float(probe_out["duration"])
            indep_dur_delta = abs(indep_cd - cd)
            indep_dur_ok = indep_dur_delta <= INDEPENDENT_DURATION_TOL_S
            checks.append(_check(
                "independent_duration_check",
                indep_dur_ok,
                f"Independent FFprobe duration diff is {indep_dur_delta:.3f} s (limit: {INDEPENDENT_DURATION_TOL_S:.2f} s).",
                calculated=f"Probe: {indep_cd:.2f} s vs Meta: {cd:.2f} s",
            ))

        if original_metadata and valid_duration:
            od = float(original_metadata.get("duration", 0) or 0)
            duration_delta = abs(od - cd)
            duration_ok = duration_delta <= 0.5
            checks.append(_check(
                "duration_preserved",
                duration_ok,
                f"Duration difference is {duration_delta:.3f} s (limit: 0.50 s).",
                calculated=f"{od:.2f} s → {cd:.2f} s (Δ {duration_delta:.3f} s)",
            ))
            if reported_duration_preserved is not None and bool(reported_duration_preserved) != duration_ok:
                checks.append(_check(
                    "duration_flag_consistent",
                    False,
                    "Reported duration_preserved flag does not match the measured duration difference.",
                    calculated=f"Measured: {duration_ok} vs Reported: {bool(reported_duration_preserved)}",
                ))

    eff_orig_bytes = disk_original if disk_original is not None else original_size_bytes
    eff_out_bytes = disk_output if disk_output is not None else output_size_bytes
    if eff_orig_bytes and eff_out_bytes and eff_orig_bytes > 0:
        calculated_reduction = round(
            ((eff_orig_bytes - eff_out_bytes) / eff_orig_bytes) * 100.0, 2
        )
        compression_ratio = round(eff_orig_bytes / max(1, eff_out_bytes), 2)
        if reported_size_reduction_pct is not None:
            reduction_ok = abs(calculated_reduction - float(reported_size_reduction_pct)) <= 0.11
            checks.append(_check(
                "size_reduction_consistent",
                reduction_ok,
                f"os.stat() reduction is {calculated_reduction:.2f}% vs stored {float(reported_size_reduction_pct):.2f}%.",
                calculated=f"os.stat: {calculated_reduction:.2f}% | Ratio: {compression_ratio:.2f}x",
            ))

    if path_metrics is None and original_exists and output_exists and original_path and output_path:
        try:
            path_metrics = probe_stream_path_metrics(original_path, output_path)
        except Exception:
            path_metrics = None

    fps_val = float(
        (output_metadata or {}).get("fps")
        or (original_metadata or {}).get("fps")
        or 30.0
    )
    if fps_val <= 0:
        fps_val = 30.0
    drift_tolerance_s = round(max(0.05, 1.5 / fps_val), 4)

    if execution_path is not None or path_verified is not None or fallback_used is not None or (path_metrics and path_metrics.get("probed")):
        is_fallback = bool(fallback_used) or execution_path in {"SINGLE_PASS_FALLBACK", "ORIGINAL_FALLBACK"}
        is_unknown = execution_path == "UNKNOWN"

        frames_ok = True
        drift_ok = True
        stream_detail = ""
        calc_parts: List[str] = []
        if path_metrics and path_metrics.get("probed"):
            o_fr = path_metrics.get("original_frames")
            c_fr = path_metrics.get("output_frames")
            frames_ok = bool(path_metrics.get("frame_count_match"))
            pts_off = float(path_metrics.get("pts_offset_s") or 0.0)
            pts_drift = float(path_metrics.get("pts_drift_s") or 0.0)
            drift_ok = pts_drift <= drift_tolerance_s
            stream_detail = (
                f"frames {c_fr}/{o_fr} {'match' if frames_ok else 'mismatch'}, "
                f"PTS offset {pts_off:+.3f}s, drift {pts_drift:.3f}s (limit {drift_tolerance_s:.3f}s)"
            )
            calc_parts.append(f"Frames {c_fr}/{o_fr}")
            calc_parts.append(f"Offset {pts_off:+.3f}s")
            calc_parts.append(f"Drift {pts_drift:.3f}s (lim {drift_tolerance_s:.3f}s)")

        verified_ok = (
            (bool(path_verified) if path_verified is not None else (not is_fallback and not is_unknown))
            and frames_ok
            and drift_ok
        )
        if is_unknown:
            path_msg = "Execution path is UNKNOWN; excluded from adaptive claims."
            path_sev = "error"
        elif is_fallback:
            path_msg = f"Fallback executed ({fallback_reason or execution_path})" + (f" — {stream_detail}." if stream_detail else ".")
            path_sev = "warning"
        elif not frames_ok or not drift_ok:
            path_msg = f"{execution_path or 'Path'} stream check failed: {stream_detail}."
            path_sev = "error"
        else:
            delta_note = ""
            if boundary_trace and boundary_trace.get("boundary_delta_bytes") is not None:
                delta_note = f", concat extradata +{boundary_trace['boundary_delta_bytes']} B"
            path_label = execution_path or compression_mode or "stream"
            path_msg = f"{path_label} verified: {stream_detail}{delta_note}." if stream_detail else f"{path_label} verified{delta_note}."
            path_sev = "error"

        checks.append(_check(
            "path_verified",
            verified_ok,
            path_msg,
            severity=path_sev,
            calculated=" | ".join(calc_parts) if calc_parts else (execution_path or ("VERIFIED" if verified_ok else "UNVERIFIED")),
        ))

    measured_budget_met: Optional[bool] = None
    if budget_bytes is not None and eff_out_bytes is not None:
        measured_budget_met = int(eff_out_bytes) <= int(budget_bytes)
        budget_consistent = reported_budget_met is None or bool(reported_budget_met) == measured_budget_met
        checks.append(_check(
            "budget_met",
            measured_budget_met,
            (
                f"Output ({_format_mb(eff_out_bytes)}) is within budget ({_format_mb(int(budget_bytes))})."
                if measured_budget_met
                else f"Output ({_format_mb(eff_out_bytes)}) exceeds budget ({_format_mb(int(budget_bytes))})."
            ),
            severity="warning",
            calculated=f"{_format_mb(eff_out_bytes)} / {_format_mb(int(budget_bytes))}",
        ))
        if not budget_consistent:
            checks.append(_check(
                "budget_status_consistent",
                False,
                "Reported budget_met flag disagrees with measured container byte size.",
                calculated=f"Measured: {measured_budget_met} vs Reported: {bool(reported_budget_met)}",
            ))

    if psnr_db is not None:
        psnr_val = float(psnr_db)
        psnr_valid = math.isfinite(psnr_val) and psnr_val > 0
        psnr_meets_thresh = psnr_valid and psnr_val >= psnr_thresh
        capped_note = " (capped from inf)" if psnr_capped else ""
        checks.append(_check(
            "psnr_valid",
            psnr_valid and psnr_meets_thresh,
            (
                f"PSNR is {psnr_val:.2f} dB{capped_note} (threshold ≥ {psnr_thresh:.1f} dB)."
                if psnr_valid
                else "PSNR is missing, non-finite, or non-positive."
            ),
            severity="error",
            calculated=f"{psnr_val:.2f} dB{capped_note}" if math.isfinite(psnr_val) else "Non-finite",
        ))

    if ssim is not None:
        ssim_value = float(ssim)
        ssim_valid = math.isfinite(ssim_value) and 0.0 <= ssim_value <= 1.0
        ssim_meets_thresh = ssim_valid and ssim_value >= ssim_thresh
        checks.append(_check(
            "ssim_valid",
            ssim_valid and ssim_meets_thresh,
            (
                f"SSIM is {ssim_value:.4f} (threshold ≥ {ssim_thresh:.2f})."
                if ssim_valid
                else "SSIM must be between 0 and 1."
            ),
            severity="error",
            calculated=f"{ssim_value:.4f}" if math.isfinite(ssim_value) else "Non-finite",
        ))

    if vmaf is not None:
        vmaf_val = float(vmaf)
        vmaf_valid = math.isfinite(vmaf_val) and 0.0 <= vmaf_val <= 100.0
        vmaf_meets_thresh = vmaf_valid and vmaf_val >= vmaf_thresh
        checks.append(_check(
            "vmaf_valid",
            vmaf_valid and vmaf_meets_thresh,
            (
                f"VMAF is {vmaf_val:.2f} (threshold ≥ {vmaf_thresh:.1f}, model {eff_vmaf_model}, subsample {eff_vmaf_subsample})."
                if vmaf_valid
                else "VMAF must be between 0 and 100."
            ),
            severity="error",
            calculated=f"{vmaf_val:.2f}" if math.isfinite(vmaf_val) else "Non-finite",
        ))

    for c in checks:
        if c["status"] == "failed":
            errors.append(c["message"])
        elif c["status"] == "warning":
            warnings.append(c["message"])

    status = "failed" if errors else ("warning" if warnings else "passed")

    out_width_val = int(output_metadata.get("width", 0) or 0) if output_metadata else 0
    out_height_val = int(output_metadata.get("height", 0) or 0) if output_metadata else 0

    resolved_orig_bitrate = original_bitrate_kbps if original_bitrate_kbps is not None else compute_bitrate_kbps(original_metadata, eff_orig_bytes, od)
    resolved_out_bitrate = output_bitrate_kbps if output_bitrate_kbps is not None else compute_bitrate_kbps(output_metadata, eff_out_bytes, cd)

    quality_threshold_passed: Optional[bool] = None
    if psnr_db is not None and ssim is not None:
        quality_threshold_passed = (
            math.isfinite(float(psnr_db)) and float(psnr_db) >= psnr_thresh
            and math.isfinite(float(ssim)) and float(ssim) >= ssim_thresh
            and (vmaf is None or (math.isfinite(float(vmaf)) and float(vmaf) >= vmaf_thresh))
        )

    compact_segments = None
    if segment_allocations:
        compact_segments = [
            {
                "segment_id": s.get("segment_id"),
                "start_time": s.get("start_time"),
                "end_time": s.get("end_time"),
                "q_i": s.get("q_i"),
                "z_i": s.get("z_i"),
                "tier": s.get("tier"),
            }
            for s in segment_allocations
        ]

    calculated_metrics = {
        "original_size_bytes": eff_orig_bytes,
        "output_size_bytes": eff_out_bytes,
        "disk_original_size_bytes": disk_original,
        "disk_output_size_bytes": disk_output,
        "bytes_saved": (eff_orig_bytes - eff_out_bytes) if (eff_orig_bytes is not None and eff_out_bytes is not None) else None,
        "size_reduction_pct": calculated_reduction,
        "reported_size_reduction_pct": float(reported_size_reduction_pct) if reported_size_reduction_pct is not None else None,
        "compression_ratio": compression_ratio,
        "original_duration_s": round(od, 3) if od is not None else None,
        "output_duration_s": round(cd, 3) if cd is not None else None,
        "duration_delta_s": round(duration_delta, 3) if duration_delta is not None else None,
        "output_resolution": f"{out_width_val}x{out_height_val}" if out_width_val > 0 and out_height_val > 0 else None,
        "output_video_codec": str(output_metadata.get("video_codec")).upper() if (output_metadata and output_metadata.get("video_codec")) else None,
        "output_audio_codec": str(output_metadata.get("audio_codec")).upper() if (output_metadata and output_metadata.get("audio_codec")) else None,
        "original_bitrate_kbps": resolved_orig_bitrate,
        "output_bitrate_kbps": resolved_out_bitrate,
        "encode_time_sec": round(float(encode_time_sec), 2) if encode_time_sec is not None else None,
        "crf_used": str(crf_used) if crf_used is not None else None,
        "compression_mode": compression_mode,
        "execution_path": execution_path,
        "path_verified": path_verified,
        "fallback_used": fallback_used,
        "fallback_reason": fallback_reason,
        "psnr_db": round(float(psnr_db), 2) if psnr_db is not None and math.isfinite(float(psnr_db)) else None,
        "psnr_capped": bool(psnr_capped) if psnr_capped is not None else (psnr_db is not None and float(psnr_db) >= 99.0),
        "ssim": round(float(ssim), 4) if ssim is not None and math.isfinite(float(ssim)) else None,
        "vmaf": round(float(vmaf), 2) if vmaf is not None and math.isfinite(float(vmaf)) else None,
        "vmaf_model": eff_vmaf_model,
        "vmaf_subsample": eff_vmaf_subsample,
        "ffmpeg_version": env_info.get("ffmpeg_version"),
        "x264_version": env_info.get("x264_version"),
        "quality_threshold_passed": quality_threshold_passed,
        "quality_thresholds": {
            "psnr_min_db": psnr_thresh,
            "ssim_min": ssim_thresh,
            "vmaf_min": vmaf_thresh,
        },
        "budget_bytes": int(budget_bytes) if budget_bytes is not None else None,
        "budget_met": measured_budget_met,
        "segment_allocations": compact_segments,
        "boundary_trace": boundary_trace,
        "path_metrics": path_metrics,
    }

    return {
        "status": status,
        "validated_at": datetime.now(timezone.utc).isoformat(),
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
        "calculated_metrics": calculated_metrics,
        "summary": (
            "All available result validations passed."
            if status == "passed"
            else (
                "Result validation completed with warnings."
                if status == "warning"
                else "Result validation found issues that should be reviewed."
            )
        ),
    }


def validate_reported_metrics(
    result: Dict[str, Any],
    *,
    original_path: Optional[str] = None,
    output_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Validate a result dictionary without changing it."""
    original = result.get("original_file", {})
    smart = next(
        (b for b in result.get("baselines", []) if b.get("method") in {"JASPER (Proposed)", "Smart AI (Our System)"}),
        None,
    )

    if not smart:
        smart = result.get("compression", result.get("smart_ai", {}))

    return validate_video_result(
        original_path,
        output_path,
        original_size_bytes=original.get("size_bytes"),
        output_size_bytes=smart.get("size_bytes"),
        reported_size_reduction_pct=smart.get("size_reduction_pct"),
        psnr_db=smart.get("psnr_db"),
        ssim=smart.get("ssim"),
    )
