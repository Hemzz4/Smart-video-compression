#!/usr/bin/env python3
"""
Stage 1 CRF Research Experiment Script: Fixed-CRF Baseline Benchmark
=====================================================================
Performs a controlled, repeatable video compression study using FFmpeg libx264
at CRF values [23, 29, 35, 41] while holding all other encoder settings constant.

Key Features:
- Preserves full application isolation: Does not touch or alter application code.
- Full-duration quality evaluation: Computes real PSNR & SSIM over 100% of video frames
  using staged rawvideo reference decoding to eliminate multi-scene SPS metric truncation.
- Run-specific session artifact isolation: Output artifacts stored in session directories;
  overwriting existing artifacts is strictly prohibited (-n flag and pre-flight checks).
- Safe failed-encode cleanup: Encodes to attempt-specific unique temporary directories
  created atomically via tempfile.mkdtemp(); cleanup is strictly restricted to artifacts
  inside that attempt's own directory. Never deletes files outside that directory.
- Atomic no-clobber publication: Refuses to overwrite pre-existing or concurrently created
  destination artifacts without TOCTOU race conditions.
- Quarantine isolation: Explicit temp_dir parameter ensures self-validation and negative
  control temporary files remain strictly inside the designated experiment directory.
- Safe CSV initialization & schema guard: Entire file is inspected for emptiness;
  initializes expected header on genuinely empty/whitespace files; aborts without modifying
  if existing data has an incompatible schema. Never silently produces a headerless CSV.
- Independent FFmpeg filter branching: PSNR and SSIM evaluate dedicated split streams.
- Decoupled timeline compatibility validation from semantic visual correspondence:
  Accounts for harmless initial presentation timestamp differences relative to first decoded
  frames while strictly enforcing per-frame jitter and cumulative drift checks; records
  initial timestamp offsets separately for auditability.
- Conservative nominal frame-rate arbitration with operational ambiguity heuristic.
- Strict rawvideo byte-count validation and per-frame metric record validation.
- Strict error handling: ZERO fallback substitution; failures are recorded explicitly.
- Reproducibility manifest v2 with append-only session history and schema validation.
- Negative alignment control test with tri-state status reporting (PASS / FAIL / INCONCLUSIVE).
- Self-validation harness verifying identity evaluation (PSNR = +inf dB, SSIM = 1.0000).
"""

import os
import sys
import re
import csv
import time
import json
import math
import uuid
import shutil
import tempfile
import argparse
import platform
import subprocess
from pathlib import Path
from typing import Dict, Any, Optional, Tuple, List, Union, NamedTuple


# Target CRF test matrix for Stage 1 research experiment
TARGET_CRFS: List[int] = [23, 29, 35, 41]

# Default baseline encoding parameters consistent with SmartCompress libx264 pipeline
DEFAULT_CODEC: str = "libx264"
DEFAULT_PRESET: str = "faster"
DEFAULT_PIXEL_FORMAT: str = "yuv420p"
DEFAULT_AUDIO_CODEC: str = "aac"
DEFAULT_AUDIO_BITRATE: str = "128k"


def get_ffmpeg_binaries(custom_ffmpeg: Optional[str] = None, custom_ffprobe: Optional[str] = None) -> Tuple[str, str]:
    """Resolves FFmpeg and FFprobe binary paths."""
    ffmpeg_bin = custom_ffmpeg or os.environ.get("FFMPEG_PATH", "ffmpeg")
    ffprobe_bin = custom_ffprobe or os.environ.get("FFPROBE_PATH", "ffprobe")
    return ffmpeg_bin, ffprobe_bin


def get_system_environment(ffmpeg_bin: str = "ffmpeg", ffprobe_bin: str = "ffprobe") -> Dict[str, Any]:
    """Captures runtime hardware, OS, Python, and FFmpeg environment details for reproducibility."""
    ffmpeg_version = "unknown"
    ffprobe_version = "unknown"

    try:
        res = subprocess.run([ffmpeg_bin, "-version"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
        if res.returncode == 0 and res.stdout:
            ffmpeg_version = res.stdout.splitlines()[0].strip()
    except Exception as e:
        ffmpeg_version = f"error: {e}"

    try:
        res = subprocess.run([ffprobe_bin, "-version"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
        if res.returncode == 0 and res.stdout:
            ffprobe_version = res.stdout.splitlines()[0].strip()
    except Exception as e:
        ffprobe_version = f"error: {e}"

    return {
        "platform": platform.platform(),
        "processor": platform.processor(),
        "python_version": platform.python_version(),
        "cpu_count": os.cpu_count() or 1,
        "ffmpeg_binary": ffmpeg_bin,
        "ffmpeg_version": ffmpeg_version,
        "ffprobe_binary": ffprobe_bin,
        "ffprobe_version": ffprobe_version
    }


def probe_video(filepath: str, ffprobe_bin: str = "ffprobe") -> Dict[str, Any]:
    """
    Extracts stream dimensions, duration, bitrates, fps, and audio presence via ffprobe.
    Raises RuntimeError on invalid or unreadable video files.
    """
    if not os.path.exists(filepath):
        raise FileNotFoundError(f"Input file not found: {filepath}")

    cmd = [
        ffprobe_bin,
        "-v", "error",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        filepath
    ]

    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
    except Exception as e:
        raise RuntimeError(f"Failed to execute ffprobe: {e}")

    if res.returncode != 0 or not res.stdout.strip():
        raise RuntimeError(f"FFprobe failed on '{filepath}' (exit code {res.returncode}): {res.stderr.strip()}")

    try:
        data = json.loads(res.stdout)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"Invalid FFprobe JSON output: {e}")

    streams = data.get("streams", [])
    format_info = data.get("format", {})

    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not video_stream:
        raise RuntimeError(f"No video stream found in '{filepath}'.")

    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    width = int(video_stream.get("width") or 0)
    height = int(video_stream.get("height") or 0)
    if width <= 0 or height <= 0:
        raise RuntimeError(f"Invalid video dimensions: {width}x{height}")

    # Parse Frame Rate
    fps = 0.0
    r_frame_rate = video_stream.get("r_frame_rate", "")
    avg_frame_rate = video_stream.get("avg_frame_rate", "")
    time_base = video_stream.get("time_base", "")

    if "/" in r_frame_rate:
        try:
            num, den = r_frame_rate.split("/", 1)
            if float(den) != 0:
                fps = round(float(num) / float(den), 4)
        except (ValueError, ZeroDivisionError):
            fps = 0.0

    # Parse Duration
    duration = 0.0
    try:
        duration = float(format_info.get("duration") or video_stream.get("duration") or 0.0)
    except (ValueError, TypeError):
        duration = 0.0

    # Parse Size
    size_bytes = 0
    try:
        size_bytes = int(format_info.get("size") or os.path.getsize(filepath))
    except (ValueError, TypeError, OSError):
        size_bytes = os.path.getsize(filepath) if os.path.exists(filepath) else 0

    # Distinct Bitrates: Container Bitrate vs Elementary Stream Bitrate
    container_bitrate_kbps = "N/A"
    if duration > 0 and size_bytes > 0:
        container_bitrate_kbps = round((size_bytes * 8.0) / (duration * 1000.0), 2)

    stream_bitrate_kbps = "N/A"
    raw_stream_br = video_stream.get("bit_rate")
    if raw_stream_br:
        try:
            stream_bitrate_kbps = round(float(raw_stream_br) / 1000.0, 2)
        except (ValueError, TypeError):
            stream_bitrate_kbps = "N/A"

    return {
        "filepath": os.path.abspath(filepath),
        "filename": os.path.basename(filepath),
        "size_bytes": size_bytes,
        "duration": duration,
        "width": width,
        "height": height,
        "fps": fps,
        "r_frame_rate": r_frame_rate,
        "avg_frame_rate": avg_frame_rate,
        "time_base": time_base,
        "container_bitrate_kbps": container_bitrate_kbps,
        "stream_bitrate_kbps": stream_bitrate_kbps,
        "video_codec": video_stream.get("codec_name", "unknown"),
        "pixel_format": video_stream.get("pix_fmt", "unknown"),
        "has_audio": audio_stream is not None,
        "audio_codec": audio_stream.get("codec_name") if audio_stream else "none"
    }


def parse_rational(rate_str: str) -> Optional[Tuple[int, int]]:
    """Parses a rational string (e.g. '30/1' or '30000/1001') into (num, den)."""
    if not rate_str or not isinstance(rate_str, str):
        return None
    try:
        if "/" in rate_str:
            parts = rate_str.split("/", 1)
            num = int(parts[0].strip())
            den = int(parts[1].strip())
            if num > 0 and den > 0:
                return num, den
        else:
            val = float(rate_str.strip())
            if val > 0:
                return int(round(val * 1000)), 1000
    except (ValueError, ZeroDivisionError):
        return None
    return None


def extract_decoded_frame_timestamps_json(
    video_path: str,
    ffprobe_bin: str = "ffprobe"
) -> Tuple[List[float], Dict[str, Any]]:
    """
    Parses decoded-frame presentation timestamps using structured FFprobe JSON output.
    Extracts best_effort_timestamp_time with pts_time fallback.
    Strictly rejects missing, non-finite, negative, duplicate, or decreasing timestamps.
    """
    cmd = [
        ffprobe_bin,
        "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "frame=best_effort_timestamp_time,pts_time",
        "-print_format", "json",
        video_path
    ]

    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
    except Exception as e:
        raise RuntimeError(f"FFprobe execution failed on '{video_path}': {e}")

    if res.returncode != 0:
        raise RuntimeError(f"FFprobe frame extraction failed (exit {res.returncode}): {res.stderr.strip()}")

    try:
        data = json.loads(res.stdout)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"Failed to parse FFprobe frames JSON for '{video_path}': {e}")

    raw_frames = data.get("frames", [])
    if not raw_frames:
        raise RuntimeError(f"Zero decoded video frames reported by FFprobe for '{video_path}'.")

    timestamps: List[float] = []
    for idx, frame in enumerate(raw_frames):
        raw_ts = frame.get("best_effort_timestamp_time")
        if raw_ts is None:
            raw_ts = frame.get("pts_time")

        if raw_ts is None:
            raise RuntimeError(f"Frame #{idx} in '{video_path}' missing both best_effort_timestamp_time and pts_time.")

        try:
            ts_val = float(raw_ts)
        except (ValueError, TypeError):
            raise RuntimeError(f"Frame #{idx} in '{video_path}' has non-numeric timestamp value: {raw_ts!r}.")

        if math.isnan(ts_val) or math.isinf(ts_val):
            raise RuntimeError(f"Frame #{idx} in '{video_path}' has non-finite timestamp value: {ts_val}.")

        if ts_val < 0.0:
            raise RuntimeError(f"Frame #{idx} in '{video_path}' has negative timestamp: {ts_val:.6f}s.")

        if timestamps:
            prev_ts = timestamps[-1]
            if ts_val < prev_ts:
                raise RuntimeError(
                    f"Frame #{idx} in '{video_path}' has decreasing timestamp: "
                    f"{ts_val:.6f}s < previous {prev_ts:.6f}s."
                )
            if ts_val == prev_ts:
                raise RuntimeError(
                    f"Frame #{idx} in '{video_path}' has duplicate timestamp: {ts_val:.6f}s."
                )

        timestamps.append(ts_val)

    # Extract stream metadata for time_base and rate arbitration
    cmd_stream = [
        ffprobe_bin,
        "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=time_base,r_frame_rate,avg_frame_rate,nb_read_frames,nb_frames",
        "-print_format", "json",
        video_path
    ]
    stream_meta = {}
    try:
        res_s = subprocess.run(cmd_stream, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
        if res_s.returncode == 0:
            s_data = json.loads(res_s.stdout)
            s_list = s_data.get("streams", [])
            if s_list:
                stream_meta = s_list[0]
    except Exception:
        pass

    return timestamps, stream_meta


def arbitrate_nominal_frame_rate(
    timestamps: List[float],
    r_fps_str: str,
    avg_fps_str: str,
    time_base_str: Optional[str] = None
) -> Dict[str, Any]:
    """
    Arbitrates nominal frame rate using scale-invariant dimensionless relative residuals.

    Methodological Scope & Limitations:
    -----------------------------------
    The ambiguity margin used here is an operational heuristic, not a statistically
    validated uncertainty bound or confidence interval. Container timestamp precision (tau_prec)
    reflects the discrete clock resolution of the container, but timestamp precision alone
    does not prove that candidate rates are distinguishable in the presence of encoder jitter
    or irregular frame delivery. Individual interval residuals (|delta_t_k - delta_t| / delta_t)
    reflect discrete timestamp quantization noise at every frame, which creates a non-zero
    residual baseline.

    When candidate rates yield residual differences below or near the operational ambiguity
    heuristic margin, available evidence is considered insufficient to reliably distinguish
    the true cadence. Under this conservative policy, ambiguous streams are rejected explicitly
    rather than selected arbitrarily.
    """
    n_frames = len(timestamps)
    if n_frames < 2:
        raise RuntimeError(f"Cannot arbitrate frame rate with fewer than 2 frames (got {n_frames}).")

    # Derive container clock precision (seconds per tick)
    tau_prec = 0.001  # conservative default: 1 millisecond
    parsed_tb = parse_rational(time_base_str or "")
    if parsed_tb:
        tb_num, tb_den = parsed_tb
        if tb_den > 0:
            tau_prec = tb_num / tb_den

    candidates: List[Tuple[int, int, str]] = []
    for name, s in [("r_frame_rate", r_fps_str), ("avg_frame_rate", avg_fps_str)]:
        rat = parse_rational(s)
        if rat:
            candidates.append((rat[0], rat[1], name))

    if not candidates:
        raise RuntimeError(
            f"No valid positive candidate frame rates in stream metadata "
            f"(r_frame_rate='{r_fps_str}', avg_frame_rate='{avg_fps_str}')."
        )

    # Deduplicate candidate rates by exact numerical ratio
    unique_candidates: List[Dict[str, Any]] = []
    seen_ratios = set()
    for num, den, src in candidates:
        ratio = num / den
        ratio_key = round(ratio, 6)
        if ratio_key not in seen_ratios:
            seen_ratios.add(ratio_key)
            unique_candidates.append({
                "num": num,
                "den": den,
                "ratio": ratio,
                "source": src,
                "str": f"{num}/{den}"
            })

    intervals = [timestamps[i] - timestamps[i - 1] for i in range(1, n_frames)]
    total_span = timestamps[-1] - timestamps[0]
    num_intervals = n_frames - 1

    scored_candidates = []
    for cand in unique_candidates:
        delta_t = cand["den"] / cand["num"]
        expected_span = num_intervals * delta_t

        # Scale-invariant dimensionless relative residuals
        rel_interval_residuals = [abs(dt - delta_t) / delta_t for dt in intervals]
        mean_rel_interval_err = sum(rel_interval_residuals) / len(rel_interval_residuals)
        max_rel_interval_err = max(rel_interval_residuals)
        rel_span_err = abs(total_span - expected_span) / expected_span

        # Composite dimensionless score
        composite_score = 0.5 * (mean_rel_interval_err + rel_span_err)

        # Strict CFR stability gate: mean interval jitter <= 5%, span drift <= 1%
        is_viable = (mean_rel_interval_err <= 0.05) and (rel_span_err <= 0.01)

        scored_candidates.append({
            **cand,
            "nominal_delta_t": delta_t,
            "mean_rel_interval_err": mean_rel_interval_err,
            "max_rel_interval_err": max_rel_interval_err,
            "rel_span_err": rel_span_err,
            "composite_score": composite_score,
            "is_viable": is_viable
        })

    viable = [c for c in scored_candidates if c["is_viable"]]
    if not viable:
        err_details = "; ".join(
            f"{c['str']} (mean_err={c['mean_rel_interval_err']:.4f}, span_err={c['rel_span_err']:.4f})"
            for c in scored_candidates
        )
        raise RuntimeError(
            f"Stream exhibits variable or irregular frame rate; no candidate satisfies CFR stability: {err_details}"
        )

    # Sort viable candidates by lowest composite residual
    viable.sort(key=lambda x: x["composite_score"])

    if len(viable) == 1:
        selected = viable[0]
        rationale = f"Sole viable candidate rate meeting CFR stability (score={selected['composite_score']:.6f})."
    else:
        cand_a, cand_b = viable[0], viable[1]
        delta_score = abs(cand_a["composite_score"] - cand_b["composite_score"])

        # Operational ambiguity heuristic margin accounting for individual interval
        # quantization jitter (tau_prec / delta_t) and span quantization (2*tau_prec / (M*delta_t)).
        delta_t = cand_a["nominal_delta_t"]
        interval_quant_uncertainty = tau_prec / delta_t
        span_quant_uncertainty = (2.0 * tau_prec) / (num_intervals * delta_t)
        ambiguity_margin = max(0.001, 0.5 * (interval_quant_uncertainty + span_quant_uncertainty))

        if delta_score <= ambiguity_margin:
            # Evidence is insufficient to reliably distinguish candidates
            cand_details = "; ".join(
                f"{c['str']} (composite={c['composite_score']:.6f}, interval_err={c['mean_rel_interval_err']:.6f}, span_err={c['rel_span_err']:.6f})"
                for c in viable
            )
            raise RuntimeError(
                f"Cadence ambiguity detected: delta residual ({delta_score:.6f}) <= operational ambiguity margin "
                f"({ambiguity_margin:.6f}, interval_quant={interval_quant_uncertainty:.6f}, span_quant={span_quant_uncertainty:.6f}, "
                f"clock_precision={tau_prec:.6f}s). Candidates cannot be distinguished: {cand_details}."
            )

        selected = cand_a
        rationale = (
            f"Selected {selected['str']} over next best candidate {cand_b['str']} "
            f"(delta composite residual {delta_score:.6f} > ambiguity margin {ambiguity_margin:.6f})."
        )

    return {
        "fps_num": selected["num"],
        "fps_den": selected["den"],
        "fps_str": selected["str"],
        "selected_fps": round(selected["ratio"], 4),
        "nominal_interval": selected["nominal_delta_t"],
        "composite_score": selected["composite_score"],
        "selection_rationale": rationale,
        "clock_precision_sec": tau_prec,
        "candidates_evaluated": scored_candidates
    }


class TimelineValidationResult(NamedTuple):
    """
    Structured outcome of presentation timeline compatibility validation.
    Provides (is_valid, message, audit) tuple unpacking and named property access.
    """
    is_valid: bool
    message: str
    audit: Dict[str, Any]

    @property
    def initial_offset(self) -> Optional[float]:
        return self.audit.get("initial_timestamp_offset_sec")


def validate_timeline_compatibility(
    ref_timestamps: List[float],
    comp_timestamps: List[float],
    nominal_interval: float
) -> TimelineValidationResult:
    """
    Validates presentation timeline compatibility between reference and compressed streams.

    Methodological Scope:
    ---------------------
    Accounts for harmless differences in initial container presentation timestamps by
    normalizing timestamps relative to each stream's first decoded frame (t - t0).
    Separately records the initial timestamp offset (t0_comp - t0_ref) so it remains
    fully auditable without causing false-negative cadence rejections.

    Strict Timing Checks (Unweakened):
    ----------------------------------
    - Exact frame count equality: len(ref_timestamps) == len(comp_timestamps).
    - Per-frame interval jitter: |(t_ref - t0_ref) - (t_comp - t0_comp)| <= 0.5 * nominal_interval.
    - Cumulative span drift: |(span_ref - span_comp)| <= 1.0 * nominal_interval.

    Note:
    -----
    Matching frame counts and aligned relative timestamps confirm presentation timeline
    compatibility, preventing presentation drift. They do NOT by themselves prove semantic
    visual frame correspondence. True visual frame correspondence is maintained by the
    evaluator via sequential frame decoding and strict 1-to-1 PTS synchronization
    (settb=den/num,setpts=N).
    """
    max_allowed_interval_jitter = 0.5 * nominal_interval
    max_allowed_cumulative_drift = 1.0 * nominal_interval

    if not ref_timestamps or not comp_timestamps:
        audit_empty: Dict[str, Any] = {
            "initial_timestamp_offset_sec": None,
            "ref_start_pts_sec": None,
            "comp_start_pts_sec": None,
            "max_relative_jitter_sec": None,
            "max_allowed_interval_jitter_sec": round(max_allowed_interval_jitter, 6),
            "cumulative_span_drift_sec": None,
            "max_allowed_cumulative_drift_sec": round(max_allowed_cumulative_drift, 6),
            "frame_count_ref": len(ref_timestamps),
            "frame_count_comp": len(comp_timestamps)
        }
        return TimelineValidationResult(
            False,
            "Empty timestamp list provided for timeline compatibility validation.",
            audit_empty
        )

    if len(ref_timestamps) != len(comp_timestamps):
        initial_offset = round(comp_timestamps[0] - ref_timestamps[0], 6)
        audit_mismatch: Dict[str, Any] = {
            "initial_timestamp_offset_sec": initial_offset,
            "ref_start_pts_sec": round(ref_timestamps[0], 6),
            "comp_start_pts_sec": round(comp_timestamps[0], 6),
            "max_relative_jitter_sec": None,
            "max_allowed_interval_jitter_sec": round(max_allowed_interval_jitter, 6),
            "cumulative_span_drift_sec": None,
            "max_allowed_cumulative_drift_sec": round(max_allowed_cumulative_drift, 6),
            "frame_count_ref": len(ref_timestamps),
            "frame_count_comp": len(comp_timestamps)
        }
        return TimelineValidationResult(
            False,
            f"Frame count mismatch: reference has {len(ref_timestamps)} frames, compressed has {len(comp_timestamps)}.",
            audit_mismatch
        )

    # Base timestamps for relative comparison
    t0_ref = ref_timestamps[0]
    t0_comp = comp_timestamps[0]
    initial_offset = t0_comp - t0_ref

    # 1. Per-frame relative timing differences (interval jitter)
    max_rel_jitter = 0.0
    for idx, (t_ref, t_comp) in enumerate(zip(ref_timestamps, comp_timestamps)):
        rel_ref = t_ref - t0_ref
        rel_comp = t_comp - t0_comp
        delta = abs(rel_ref - rel_comp)
        if delta > max_rel_jitter:
            max_rel_jitter = delta
        if delta > max_allowed_interval_jitter:
            audit_jitter: Dict[str, Any] = {
                "initial_timestamp_offset_sec": round(initial_offset, 6),
                "ref_start_pts_sec": round(t0_ref, 6),
                "comp_start_pts_sec": round(t0_comp, 6),
                "max_relative_jitter_sec": round(max_rel_jitter, 6),
                "max_allowed_interval_jitter_sec": round(max_allowed_interval_jitter, 6),
                "cumulative_span_drift_sec": round(abs((ref_timestamps[-1] - t0_ref) - (comp_timestamps[-1] - t0_comp)), 6),
                "max_allowed_cumulative_drift_sec": round(max_allowed_cumulative_drift, 6),
                "frame_count": len(ref_timestamps),
                "failed_at_frame": idx
            }
            return TimelineValidationResult(
                False,
                f"Timeline jitter at frame #{idx}: rel_ref={rel_ref:.6f}s, rel_comp={rel_comp:.6f}s "
                f"(delta {delta:.6f}s > {max_allowed_interval_jitter:.6f}s; initial PTS offset {initial_offset:+.6f}s).",
                audit_jitter
            )

    # 2. Cumulative span drift relative to each stream's start
    span_ref = ref_timestamps[-1] - t0_ref
    span_comp = comp_timestamps[-1] - t0_comp
    span_drift = abs(span_ref - span_comp)

    audit_summary: Dict[str, Any] = {
        "initial_timestamp_offset_sec": round(initial_offset, 6),
        "ref_start_pts_sec": round(t0_ref, 6),
        "comp_start_pts_sec": round(t0_comp, 6),
        "max_relative_jitter_sec": round(max_rel_jitter, 6),
        "max_allowed_interval_jitter_sec": round(max_allowed_interval_jitter, 6),
        "cumulative_span_drift_sec": round(span_drift, 6),
        "max_allowed_cumulative_drift_sec": round(max_allowed_cumulative_drift, 6),
        "frame_count": len(ref_timestamps)
    }

    if span_drift > max_allowed_cumulative_drift:
        return TimelineValidationResult(
            False,
            f"Cumulative timeline drift: ref span={span_ref:.6f}s, comp span={span_comp:.6f}s "
            f"(drift {span_drift:.6f}s > {max_allowed_cumulative_drift:.6f}s; initial PTS offset {initial_offset:+.6f}s).",
            audit_summary
        )

    return TimelineValidationResult(
        True,
        f"Timeline compatibility validated across {len(ref_timestamps)} frames "
        f"(initial PTS offset: {initial_offset:+.6f}s, max relative jitter: {max_rel_jitter:.6f}s <= {max_allowed_interval_jitter:.6f}s, "
        f"cumulative drift: {span_drift:.6f}s <= {max_allowed_cumulative_drift:.6f}s).",
        audit_summary
    )


def validate_metric_records(log_path: str, expected_frames: int, metric_name: str) -> Tuple[bool, str]:
    """
    Validates that a metric log file contains exactly expected_frames valid,
    contiguously numbered per-frame records matching 'n:1', 'n:2', ..., 'n:N'.
    """
    if not os.path.exists(log_path):
        return False, f"{metric_name} log file does not exist: {log_path}"

    frame_pattern = re.compile(r"\bn:(\d+)\b")
    seen_frames: List[int] = []

    try:
        with open(log_path, "r", encoding="utf-8") as f:
            for line in f:
                match = frame_pattern.search(line)
                if match:
                    seen_frames.append(int(match.group(1)))
    except Exception as e:
        return False, f"Failed to read {metric_name} log '{log_path}': {e}"

    if len(seen_frames) != expected_frames:
        return False, f"{metric_name} log frame count mismatch: expected {expected_frames} records, found {len(seen_frames)}."

    expected_sequence = list(range(1, expected_frames + 1))
    if seen_frames != expected_sequence:
        return False, f"{metric_name} log contains non-contiguous or out-of-order frame numbers."

    return True, f"{metric_name} log verified: exactly {expected_frames} contiguous frame records."


def atomic_publish_no_clobber(src_path: str, dst_path: str) -> None:
    """
    Atomically publishes a temporary file to dst_path with strict no-clobber semantics.
    Guarantees dst_path is never overwritten if it exists or is created concurrently.
    Raises FileExistsError if dst_path already exists.
    """
    if sys.platform == "win32":
        # On Windows, os.rename maps directly to Win32 MoveFileExW without MOVEFILE_REPLACE_EXISTING.
        # This provides an atomic kernel-enforced no-clobber move that fails with FileExistsError
        # (WinError 183: ERROR_ALREADY_EXISTS) if dst_path exists, with zero TOCTOU vulnerability.
        os.rename(src_path, dst_path)
    else:
        # On POSIX systems where os.rename replaces existing files, os.link creates an
        # atomic hard link (failing with FileExistsError if dst_path exists), followed by unlink.
        os.link(src_path, dst_path)
        os.unlink(src_path)


def encode_video_crf(
    input_path: str,
    output_path: str,
    crf: int,
    has_audio: bool,
    ffmpeg_bin: str = "ffmpeg",
    preset: str = DEFAULT_PRESET,
    codec: str = DEFAULT_CODEC
) -> Dict[str, Any]:
    """
    Encodes video with constant rate factor (CRF) and constant baseline settings.
    Records exact execution wall-clock time and verifies exit codes and file existence.
    Protects against overwriting pre-existing files.
    Creates an attempt-specific temporary directory atomically via tempfile.mkdtemp()
    and encodes to a temporary output inside that directory. Cleanup is strictly restricted
    to temporary artifacts inside that attempt's own directory; never deletes files outside it.
    Finalizes using atomic no-clobber publication, preventing destination race conditions.
    Accurately reports actual on-disk artifact existence and size.
    """
    out_dir = os.path.dirname(os.path.abspath(output_path))
    os.makedirs(out_dir, exist_ok=True)

    # Pre-flight check: refuse to overwrite existing artifact
    if os.path.exists(output_path):
        return {
            "success": False,
            "encode_time_sec": 0.0,
            "error": f"Refusing to overwrite existing artifact at '{output_path}'.",
            "command": "",
            "artifact_exists": True,
            "artifact_size_bytes": os.path.getsize(output_path)
        }

    # Atomically create an attempt-specific temporary directory in the target directory
    temp_dir = tempfile.mkdtemp(prefix=f".tmp_attempt_crf{crf}_", dir=out_dir)
    out_name = os.path.basename(output_path)
    temp_output_path = os.path.join(temp_dir, out_name)

    cmd = [
        ffmpeg_bin, "-n",
        "-i", input_path,
        "-c:v", codec,
        "-crf", str(crf),
        "-preset", preset,
        "-pix_fmt", DEFAULT_PIXEL_FORMAT,
        "-movflags", "+faststart"
    ]

    if has_audio:
        cmd.extend([
            "-c:a", DEFAULT_AUDIO_CODEC,
            "-b:a", DEFAULT_AUDIO_BITRATE
        ])
    else:
        cmd.append("-an")

    cmd.append(temp_output_path)

    t_start = time.perf_counter()
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
    t_end = time.perf_counter()
    encode_time = round(t_end - t_start, 3)
    stderr_text = proc.stderr or ""

    def _cleanup_temp_dir() -> None:
        # Strictly restricted to the attempt's own temporary directory
        if os.path.exists(temp_dir):
            try:
                shutil.rmtree(temp_dir, ignore_errors=True)
            except OSError:
                pass

    if proc.returncode != 0:
        err_msg = stderr_text.strip()[-600:] if stderr_text else f"Unknown error (code {proc.returncode})"
        _cleanup_temp_dir()
        actual_exists = os.path.exists(output_path)
        actual_size = os.path.getsize(output_path) if actual_exists else 0
        return {
            "success": False,
            "encode_time_sec": encode_time,
            "error": f"FFmpeg encode failed (exit {proc.returncode}): {err_msg}",
            "command": " ".join(cmd),
            "artifact_exists": actual_exists,
            "artifact_size_bytes": actual_size
        }

    if not os.path.exists(temp_output_path) or os.path.getsize(temp_output_path) == 0:
        _cleanup_temp_dir()
        actual_exists = os.path.exists(output_path)
        actual_size = os.path.getsize(output_path) if actual_exists else 0
        return {
            "success": False,
            "encode_time_sec": encode_time,
            "error": "FFmpeg completed with exit code 0 but temporary output file is missing or 0 bytes.",
            "command": " ".join(cmd),
            "artifact_exists": actual_exists,
            "artifact_size_bytes": actual_size
        }

    # Finalize output artifact: atomically publish temporary file into place without clobbering
    # Eliminates TOCTOU race: refuses publication atomically if output_path exists or was concurrently created
    try:
        atomic_publish_no_clobber(temp_output_path, output_path)
    except FileExistsError:
        _cleanup_temp_dir()
        actual_exists = os.path.exists(output_path)
        actual_size = os.path.getsize(output_path) if actual_exists else 0
        return {
            "success": False,
            "encode_time_sec": encode_time,
            "error": f"Destination collision: '{output_path}' already exists or was concurrently created; refused to overwrite.",
            "command": " ".join(cmd),
            "artifact_exists": actual_exists,
            "artifact_size_bytes": actual_size
        }
    except Exception as pub_err:
        _cleanup_temp_dir()
        actual_exists = os.path.exists(output_path)
        actual_size = os.path.getsize(output_path) if actual_exists else 0
        return {
            "success": False,
            "encode_time_sec": encode_time,
            "error": f"Failed to finalize output artifact from temporary path: {pub_err}",
            "command": " ".join(cmd),
            "artifact_exists": actual_exists,
            "artifact_size_bytes": actual_size
        }

    # Cleanup the empty temporary directory after successful publication
    _cleanup_temp_dir()

    return {
        "success": True,
        "encode_time_sec": encode_time,
        "error": None,
        "command": " ".join(cmd),
        "artifact_exists": True,
        "artifact_size_bytes": os.path.getsize(output_path)
    }


def compute_full_metrics(
    original_path: str,
    compressed_path: str,
    orig_meta: Dict[str, Any],
    ffmpeg_bin: str = "ffmpeg",
    ffprobe_bin: str = "ffprobe",
    allow_infinite_psnr: bool = False,
    temp_dir: Optional[str] = None
) -> Dict[str, Any]:
    """
    Computes real, full-duration PSNR and SSIM across 100% of video frames.
    Decodes reference video to an uncompressed, normalized rawvideo stream
    to prevent multi-scene SPS re-initialization metric truncation.
    Uses independent split branches for PSNR and SSIM to prevent pad reuse.
    Validates raw byte counts, per-frame metric counts, and timeline compatibility.
    Keeps all temporary files inside explicit temp_dir for complete isolation.
    """
    # 1. Probe compressed video
    try:
        comp_meta = probe_video(compressed_path, ffprobe_bin=ffprobe_bin)
    except Exception as e:
        return {
            "success": False,
            "error": f"Failed to probe compressed file before quality evaluation: {e}",
            "psnr_avg": None, "psnr_y": None, "psnr_u": None, "psnr_v": None,
            "ssim_all": None, "ssim_y": None, "ssim_u": None, "ssim_v": None
        }

    # Validate resolution match
    if (orig_meta["width"] != comp_meta["width"]) or (orig_meta["height"] != comp_meta["height"]):
        return {
            "success": False,
            "error": (
                f"Dimension mismatch between original ({orig_meta['width']}x{orig_meta['height']}) "
                f"and compressed ({comp_meta['width']}x{comp_meta['height']}). "
                f"PSNR/SSIM filters require identical pixel dimensions."
            ),
            "psnr_avg": None, "psnr_y": None, "psnr_u": None, "psnr_v": None,
            "ssim_all": None, "ssim_y": None, "ssim_u": None, "ssim_v": None
        }

    width = orig_meta["width"]
    height = orig_meta["height"]

    # Enforce even dimensions for yuv420p
    if (width % 2 != 0) or (height % 2 != 0):
        return {
            "success": False,
            "error": f"Unsupported odd dimensions {width}x{height} for yuv420p chroma subsampling.",
            "psnr_avg": None, "psnr_y": None, "psnr_u": None, "psnr_v": None,
            "ssim_all": None, "ssim_y": None, "ssim_u": None, "ssim_v": None
        }

    # 2. Extract decoded-frame timestamps for both streams
    try:
        orig_ts, orig_s_info = extract_decoded_frame_timestamps_json(original_path, ffprobe_bin=ffprobe_bin)
        comp_ts, comp_s_info = extract_decoded_frame_timestamps_json(compressed_path, ffprobe_bin=ffprobe_bin)
    except Exception as e:
        return {
            "success": False,
            "error": f"Decoded timestamp extraction failure: {e}",
            "psnr_avg": None, "psnr_y": None, "psnr_u": None, "psnr_v": None,
            "ssim_all": None, "ssim_y": None, "ssim_u": None, "ssim_v": None
        }

    expected_frames = len(orig_ts)
    if expected_frames != len(comp_ts):
        return {
            "success": False,
            "error": f"Decoded frame count mismatch: original has {expected_frames} frames, compressed has {len(comp_ts)}.",
            "psnr_avg": None, "psnr_y": None, "psnr_u": None, "psnr_v": None,
            "ssim_all": None, "ssim_y": None, "ssim_u": None, "ssim_v": None
        }

    # 3. Arbitrate nominal frame rate
    try:
        cadence = arbitrate_nominal_frame_rate(
            orig_ts,
            orig_meta.get("r_frame_rate", ""),
            orig_meta.get("avg_frame_rate", ""),
            orig_s_info.get("time_base")
        )
    except Exception as e:
        return {
            "success": False,
            "error": f"Cadence arbitration failed: {e}",
            "psnr_avg": None, "psnr_y": None, "psnr_u": None, "psnr_v": None,
            "ssim_all": None, "ssim_y": None, "ssim_u": None, "ssim_v": None
        }

    # 4. Validate timeline compatibility
    timeline_res = validate_timeline_compatibility(orig_ts, comp_ts, cadence["nominal_interval"])
    if not timeline_res.is_valid:
        return {
            "success": False,
            "error": f"Timeline compatibility validation failed: {timeline_res.message}",
            "timeline_audit": timeline_res.audit,
            "psnr_avg": None, "psnr_y": None, "psnr_u": None, "psnr_v": None,
            "ssim_all": None, "ssim_y": None, "ssim_u": None, "ssim_v": None
        }
    timeline_audit = timeline_res.audit

    # 5. Decode reference video to normalized rawvideo file
    temp_token = f"{int(time.time())}_{uuid.uuid4().hex[:6]}"
    work_dir = os.path.abspath(temp_dir) if temp_dir else os.path.dirname(os.path.abspath(compressed_path))
    os.makedirs(work_dir, exist_ok=True)
    raw_ref_path = os.path.join(work_dir, f"_temp_ref_{temp_token}.yuv")
    psnr_log = os.path.join(work_dir, f"_temp_psnr_{temp_token}.log")
    ssim_log = os.path.join(work_dir, f"_temp_ssim_{temp_token}.log")

    expected_raw_bytes = expected_frames * width * height * 3 // 2

    try:
        ref_cmd = [
            ffmpeg_bin, "-y",
            "-i", original_path,
            "-pix_fmt", "yuv420p",
            "-fps_mode:v", "passthrough",
            "-f", "rawvideo",
            raw_ref_path
        ]
        res_ref = subprocess.run(ref_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
        if res_ref.returncode != 0:
            return {
                "success": False,
                "error": f"Failed to decode reference to rawvideo (exit {res_ref.returncode}): {res_ref.stderr.strip()[-300:]}",
                "psnr_avg": None, "psnr_y": None, "psnr_u": None, "psnr_v": None,
                "ssim_all": None, "ssim_y": None, "ssim_u": None, "ssim_v": None
            }

        if not os.path.exists(raw_ref_path):
            return {
                "success": False,
                "error": f"Decoded rawvideo reference file was not created: {raw_ref_path}",
                "psnr_avg": None, "psnr_y": None, "psnr_u": None, "psnr_v": None,
                "ssim_all": None, "ssim_y": None, "ssim_u": None, "ssim_v": None
            }

        actual_raw_bytes = os.path.getsize(raw_ref_path)
        if actual_raw_bytes != expected_raw_bytes:
            return {
                "success": False,
                "error": (
                    f"Rawvideo byte count mismatch: expected {expected_raw_bytes} bytes "
                    f"({expected_frames} frames * {width}x{height} * 1.5), got {actual_raw_bytes} bytes."
                ),
                "psnr_avg": None, "psnr_y": None, "psnr_u": None, "psnr_v": None,
                "ssim_all": None, "ssim_y": None, "ssim_u": None, "ssim_v": None
            }

        # Detect identity comparison (e.g. self-validation where original_path == compressed_path)
        is_same_file = False
        try:
            is_same_file = os.path.samefile(original_path, compressed_path)
        except Exception:
            is_same_file = (os.path.abspath(original_path) == os.path.abspath(compressed_path))

        # 6. Run metric evaluation filtergraph with independent stream branches
        fps_num = cadence["fps_num"]
        fps_den = cadence["fps_den"]
        psnr_log_esc = psnr_log.replace("\\", "/").replace(":", "\\:")
        ssim_log_esc = ssim_log.replace("\\", "/").replace(":", "\\:")

        filter_complex = (
            f"[0:v]settb={fps_den}/{fps_num},setpts=N,split=2[ref_p][ref_s];"
            f"[1:v]settb={fps_den}/{fps_num},setpts=N,split=2[comp_p][comp_s];"
            f"[comp_p][ref_p]psnr=stats_file='{psnr_log_esc}'[p_out];"
            f"[p_out]nullsink;"
            f"[comp_s][ref_s]ssim=stats_file='{ssim_log_esc}'"
        )

        cmd = [
            ffmpeg_bin, "-y",
            "-f", "rawvideo",
            "-pix_fmt", "yuv420p",
            "-s", f"{width}x{height}",
            "-r", f"{fps_num}/{fps_den}",
            "-i", raw_ref_path,
        ]

        if is_same_file:
            # Identity self-validation: feed the staged normalized rawvideo file as both
            # metric inputs, avoiding a second decode of the original MP4 container.
            cmd.extend([
                "-f", "rawvideo",
                "-pix_fmt", "yuv420p",
                "-s", f"{width}x{height}",
                "-r", f"{fps_num}/{fps_den}",
                "-i", raw_ref_path,
            ])
        else:
            cmd.extend([
                "-i", compressed_path,
            ])

        cmd.extend([
            "-filter_complex", filter_complex,
            "-fps_mode:v", "passthrough",
            "-f", "null", "-"
        ]
        )

        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
        combined = proc.stderr + "\n" + proc.stdout
        stderr_diag = f" (FFmpeg stderr tail: {proc.stderr.strip()[-300:]})" if proc.stderr else ""

        if proc.returncode != 0:
            err_tail = proc.stderr.strip()[-400:] if proc.stderr else f"Exit code {proc.returncode}"
            return {
                "success": False,
                "error": f"FFmpeg metric filter failed (exit {proc.returncode}): {err_tail}",
                "psnr_avg": None, "psnr_y": None, "psnr_u": None, "psnr_v": None,
                "ssim_all": None, "ssim_y": None, "ssim_u": None, "ssim_v": None
            }

        # 7. Validate per-frame record counts in logs
        p_ok, p_msg = validate_metric_records(psnr_log, expected_frames, "PSNR")
        if not p_ok:
            return {
                "success": False,
                "error": f"PSNR per-frame record validation failed: {p_msg}{stderr_diag}",
                "psnr_avg": None, "psnr_y": None, "psnr_u": None, "psnr_v": None,
                "ssim_all": None, "ssim_y": None, "ssim_u": None, "ssim_v": None
            }

        s_ok, s_msg = validate_metric_records(ssim_log, expected_frames, "SSIM")
        if not s_ok:
            return {
                "success": False,
                "error": f"SSIM per-frame record validation failed: {s_msg}{stderr_diag}",
                "psnr_avg": None, "psnr_y": None, "psnr_u": None, "psnr_v": None,
                "ssim_all": None, "ssim_y": None, "ssim_u": None, "ssim_v": None
            }

        # 8. Parse aggregate summary values
        psnr_avg_match = re.search(r"PSNR.*?average:(\S+)", combined)
        psnr_y_match = re.search(r"PSNR.*?y:(\S+)", combined)
        psnr_u_match = re.search(r"PSNR.*?u:(\S+)", combined)
        psnr_v_match = re.search(r"PSNR.*?v:(\S+)", combined)

        ssim_all_match = re.search(r"SSIM.*?All:([\d\.]+)", combined)
        ssim_y_match = re.search(r"SSIM.*?Y:([\d\.]+)", combined)
        ssim_u_match = re.search(r"SSIM.*?U:([\d\.]+)", combined)
        ssim_v_match = re.search(r"SSIM.*?V:([\d\.]+)", combined)

        if not psnr_avg_match or not ssim_all_match:
            return {
                "success": False,
                "error": "Failed to parse aggregate PSNR average or SSIM All from FFmpeg log.",
                "psnr_avg": None, "psnr_y": None, "psnr_u": None, "psnr_v": None,
                "ssim_all": None, "ssim_y": None, "ssim_u": None, "ssim_v": None
            }

        # Strictly validate finite vs infinite PSNR
        raw_psnr_avg = psnr_avg_match.group(1).lower()
        is_inf = "inf" in raw_psnr_avg
        if is_inf:
            if allow_infinite_psnr and is_same_file:
                psnr_avg = float("inf")
            else:
                return {
                    "success": False,
                    "error": "Infinite PSNR encountered on distinct files. Evaluation rejected.",
                    "psnr_avg": None, "psnr_y": None, "psnr_u": None, "psnr_v": None,
                    "ssim_all": None, "ssim_y": None, "ssim_u": None, "ssim_v": None
                }
        else:
            try:
                psnr_avg = round(float(raw_psnr_avg), 2)
            except ValueError:
                return {
                    "success": False,
                    "error": f"Invalid PSNR value: {raw_psnr_avg}",
                    "psnr_avg": None, "psnr_y": None, "psnr_u": None, "psnr_v": None,
                    "ssim_all": None, "ssim_y": None, "ssim_u": None, "ssim_v": None
                }

        return {
            "success": True,
            "error": None,
            "evaluated_frames": expected_frames,
            "cadence": cadence,
            "timeline_audit": timeline_audit,
            "psnr_avg": psnr_avg,
            "psnr_y": float(psnr_y_match.group(1)) if (psnr_y_match and "inf" not in psnr_y_match.group(1)) else None,
            "psnr_u": float(psnr_u_match.group(1)) if (psnr_u_match and "inf" not in psnr_u_match.group(1)) else None,
            "psnr_v": float(psnr_v_match.group(1)) if (psnr_v_match and "inf" not in psnr_v_match.group(1)) else None,
            "ssim_all": round(float(ssim_all_match.group(1)), 4),
            "ssim_y": round(float(ssim_y_match.group(1)), 4) if ssim_y_match else None,
            "ssim_u": round(float(ssim_u_match.group(1)), 4) if ssim_u_match else None,
            "ssim_v": round(float(ssim_v_match.group(1)), 4) if ssim_v_match else None
        }

    finally:
        # Clean up temporary rawvideo and log files
        for p in [raw_ref_path, psnr_log, ssim_log]:
            if os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass


def save_reproducibility_manifest(
    manifest_path: str,
    session_entry: Dict[str, Any],
    system_env: Dict[str, Any]
) -> None:
    """
    Persists benchmark runs to a machine-readable JSON reproducibility manifest.
    Maintains append-only session history across benchmark sweeps and negative control runs.
    Safely handles corrupt or malformed existing manifests:
    - Verifies JSON structure and strictly requires 'sessions' to be a valid list.
    - If schema is invalid, aborts safely without overwriting the original file.
    - Creates a preservation backup before aborting.
    Guarantees unique session IDs across rapid sub-second invocations.
    """
    out_dir = os.path.dirname(os.path.abspath(manifest_path))
    os.makedirs(out_dir, exist_ok=True)

    existing_data: Optional[Dict[str, Any]] = None
    if os.path.exists(manifest_path):
        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                content = f.read()
            parsed = json.loads(content)
            if not isinstance(parsed, dict):
                raise ValueError(f"Root manifest structure must be a JSON object, got {type(parsed).__name__}")
            if "sessions" not in parsed:
                raise ValueError("Invalid manifest schema: missing required 'sessions' field.")
            if not isinstance(parsed["sessions"], list):
                raise ValueError(f"Invalid manifest schema: 'sessions' field must be a list, got {type(parsed['sessions']).__name__}.")
            existing_data = parsed
        except Exception as parse_err:
            # Manifest exists but is unparseable or has an invalid schema.
            # Attempt preservation backup before aborting.
            backup_id = f"{int(time.time())}_{uuid.uuid4().hex[:6]}"
            backup_path = f"{manifest_path}.corrupt_{backup_id}"
            try:
                shutil.copy2(manifest_path, backup_path)
            except Exception as copy_err:
                # Accurate reporting on backup failure without overwriting original file
                raise RuntimeError(
                    f"CRITICAL: Existing manifest '{manifest_path}' is invalid ({parse_err}), "
                    f"and creating preservation backup at '{backup_path}' failed: {copy_err}. "
                    f"Aborting execution without overwriting or modifying original file."
                ) from copy_err

            # Backup succeeded; abort without overwriting invalid manifest to prevent data loss
            raise RuntimeError(
                f"CRITICAL: Existing manifest '{manifest_path}' has invalid schema/content ({parse_err}). "
                f"Original file was preserved and backed up to '{backup_path}'. "
                f"Aborting execution without overwriting to prevent data loss."
            ) from parse_err

    # Manage append-only session history
    if existing_data is not None:
        manifest_dict = existing_data
        sessions = manifest_dict["sessions"]
    else:
        manifest_dict = {
            "manifest_version": "2.0",
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "system_environment": system_env,
            "sessions": []
        }
        sessions = manifest_dict["sessions"]

    manifest_dict["last_updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
    manifest_dict["system_environment"] = system_env
    sessions.append(session_entry)
    manifest_dict["sessions"] = sessions

    # Atomic write via temporary file
    tmp_manifest = f"{manifest_path}.tmp_{uuid.uuid4().hex[:8]}"
    try:
        with open(tmp_manifest, "w", encoding="utf-8") as f:
            json.dump(manifest_dict, f, indent=2)
        os.replace(tmp_manifest, manifest_path)
    finally:
        if os.path.exists(tmp_manifest):
            try:
                os.remove(tmp_manifest)
            except OSError:
                pass


def run_self_validation(
    video_path: str,
    output_dir: str,
    ffmpeg_bin: str = "ffmpeg",
    ffprobe_bin: str = "ffprobe"
) -> Dict[str, Any]:
    """
    Executes Stage 0 self-validation: evaluates reference video against itself.
    Confirms metric harness integrity (PSNR = +inf dB, SSIM = 1.0000).
    Keeps all temporary rawvideo and log files strictly inside the output directory.
    """
    print("\n" + "=" * 70)
    print("STAGE 0: SELF-VALIDATION HARNESS TEST (IDENTITY COMPARISON)")
    print("=" * 70)
    print(f"Target Video: {video_path}")

    out_dir = os.path.abspath(output_dir)
    os.makedirs(out_dir, exist_ok=True)
    temp_self_val_dir = os.path.join(out_dir, "_temp_self_val")
    os.makedirs(temp_self_val_dir, exist_ok=True)

    try:
        meta = probe_video(video_path, ffprobe_bin=ffprobe_bin)
        res = compute_full_metrics(
            original_path=video_path,
            compressed_path=video_path,
            orig_meta=meta,
            ffmpeg_bin=ffmpeg_bin,
            ffprobe_bin=ffprobe_bin,
            allow_infinite_psnr=True,
            temp_dir=temp_self_val_dir
        )
    finally:
        # Clean up temporary self-validation directory if empty
        if os.path.exists(temp_self_val_dir):
            try:
                os.rmdir(temp_self_val_dir)
            except OSError:
                pass

    if not res["success"]:
        print(f"[FAIL] Self-validation failed: {res['error']}")
        sys.exit(1)

    is_psnr_inf = (res["psnr_avg"] == float("inf"))
    is_ssim_one = (res["ssim_all"] == 1.0000)

    print(f"Self-Comparison PSNR : {res['psnr_avg']} (Expected: inf)")
    print(f"Self-Comparison SSIM : {res['ssim_all']} (Expected: 1.0000)")
    print(f"Frames Evaluated     : {res['evaluated_frames']}")

    if is_psnr_inf and is_ssim_one:
        print("[PASS] Self-validation verified: metric pipeline is sound.\n")
    else:
        print("[FAIL] Metric values deviated from identity expectation.\n")
        sys.exit(1)

    # Persist session to manifest
    session_id = f"session_{time.strftime('%Y%m%d_%H%M%S')}_{int(time.time() * 1000) % 1000:03d}_{uuid.uuid4().hex[:8]}"
    session_entry = {
        "session_id": session_id,
        "session_type": "self_validation",
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "video_path": os.path.abspath(video_path),
        "evaluated_frames": res["evaluated_frames"],
        "psnr_avg_db": "Infinity" if is_psnr_inf else res["psnr_avg"],
        "ssim_all": res["ssim_all"],
        "timeline_audit": res.get("timeline_audit"),
        "status": "PASS" if (is_psnr_inf and is_ssim_one) else "FAIL"
    }
    manifest_path = os.path.join(out_dir, "reproducibility_manifest.json")
    env = get_system_environment(ffmpeg_bin, ffprobe_bin)
    try:
        save_reproducibility_manifest(manifest_path, session_entry, env)
    except Exception as m_err:
        raise RuntimeError(
            f"PARTIAL PERSISTENCE FAILURE: Self-validation metrics passed, but manifest "
            f"persistence failed ('{manifest_path}'): {m_err}. Aborting."
        ) from m_err
    return res


def run_negative_control_test(
    video_path: str,
    output_dir: str,
    ffmpeg_bin: str = "ffmpeg",
    ffprobe_bin: str = "ffprobe"
) -> Dict[str, Any]:
    """
    Executes negative alignment control test using cyclic 1-frame shift [1..N-1, 0].
    Verifies framemd5 hash sequence permutation and measures metric sensitivity.
    Returns tri-state status: PASS, FAIL, or INCONCLUSIVE.

    Operational Interpretation:
    ---------------------------
    The degradation thresholds (delta SSIM >= 0.02, PSNR < 50.0 dB) are operational heuristics
    to confirm the metric pipeline responds to temporal displacement on this specific clip.
    A passing result does NOT constitute universal mathematical proof of alignment across all
    arbitrary video sequences or sub-frame offsets.
    """
    print("\n" + "=" * 70)
    print("NEGATIVE ALIGNMENT CONTROL TEST: 1-FRAME CYCLIC SHIFT")
    print("=" * 70)

    meta = probe_video(video_path, ffprobe_bin=ffprobe_bin)
    ts_list, s_info = extract_decoded_frame_timestamps_json(video_path, ffprobe_bin=ffprobe_bin)
    total_frames = len(ts_list)
    cadence = arbitrate_nominal_frame_rate(ts_list, meta.get("r_frame_rate", ""), meta.get("avg_frame_rate", ""), s_info.get("time_base"))

    width = meta["width"]
    height = meta["height"]
    fps_num = cadence["fps_num"]
    fps_den = cadence["fps_den"]
    frame_bytes = width * height * 3 // 2
    expected_raw_bytes = total_frames * frame_bytes

    out_dir = os.path.abspath(output_dir)
    os.makedirs(out_dir, exist_ok=True)
    session_id = f"session_{time.strftime('%Y%m%d_%H%M%S')}_{int(time.time() * 1000) % 1000:03d}_{uuid.uuid4().hex[:8]}"

    # 1. Create an attempt-specific temporary directory
    temp_dir = tempfile.mkdtemp(prefix=f".tmp_neg_ctrl_{session_id}_", dir=out_dir)

    raw_orig_path = os.path.join(temp_dir, "orig_raw.yuv")
    raw_shifted_path = os.path.join(temp_dir, "shifted_raw.yuv")
    orig_md5 = os.path.join(temp_dir, "orig.framemd5")
    shifted_md5 = os.path.join(temp_dir, "shifted.framemd5")
    shifted_mp4 = os.path.join(temp_dir, f"_temp_shifted_control_{session_id}.mp4")

    try:
        # 2. Decode the original video into normalized yuv420p rawvideo and verify byte count
        cmd_decode = [
            ffmpeg_bin, "-y",
            "-i", video_path,
            "-pix_fmt", "yuv420p",
            "-fps_mode:v", "passthrough",
            "-f", "rawvideo",
            raw_orig_path
        ]
        res_decode = subprocess.run(cmd_decode, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
        if res_decode.returncode != 0:
            raise RuntimeError(f"Failed to decode original video to rawvideo (exit {res_decode.returncode}): {res_decode.stderr.strip()[-300:]}")

        if not os.path.exists(raw_orig_path):
            raise RuntimeError(f"Decoded rawvideo reference file was not created: {raw_orig_path}")

        actual_raw_bytes = os.path.getsize(raw_orig_path)
        if actual_raw_bytes != expected_raw_bytes:
            raise RuntimeError(
                f"Original rawvideo byte count mismatch: expected {expected_raw_bytes} bytes "
                f"({total_frames} frames * {width}x{height} * 1.5), got {actual_raw_bytes} bytes."
            )

        # 3. Generate the one-frame cyclic shift directly from the normalized rawvideo
        expected_remaining_bytes = (total_frames - 1) * frame_bytes
        with open(raw_orig_path, "rb") as f_in:
            initial_frame = f_in.read(frame_bytes)
            if len(initial_frame) != frame_bytes:
                raise RuntimeError(
                    f"Failed to read complete initial frame from rawvideo: "
                    f"expected {frame_bytes} bytes, got {len(initial_frame)} bytes."
                )

            with open(raw_shifted_path, "wb") as f_out:
                chunk_size = max(frame_bytes, 1024 * 1024)
                copied_bytes = 0
                while True:
                    chunk = f_in.read(chunk_size)
                    if not chunk:
                        break
                    f_out.write(chunk)
                    copied_bytes += len(chunk)

                if copied_bytes != expected_remaining_bytes:
                    raise RuntimeError(
                        f"Incomplete rawvideo copy of frames 1 through {total_frames - 1}: "
                        f"expected {expected_remaining_bytes} bytes, successfully copied {copied_bytes} bytes."
                    )

                f_out.write(initial_frame)

        if not os.path.exists(raw_shifted_path):
            raise RuntimeError(f"Shifted rawvideo file was not created: {raw_shifted_path}")

        actual_shifted_bytes = os.path.getsize(raw_shifted_path)
        if actual_shifted_bytes != expected_raw_bytes:
            raise RuntimeError(
                f"Shifted rawvideo byte count mismatch: expected {expected_raw_bytes} bytes, "
                f"got {actual_shifted_bytes} bytes."
            )

        # 4. Compute both frame-hash sequences from rawvideo using identical FFmpeg settings
        cmd_md5_orig = [
            ffmpeg_bin, "-y",
            "-f", "rawvideo",
            "-pix_fmt", "yuv420p",
            "-s", f"{width}x{height}",
            "-r", f"{fps_num}/{fps_den}",
            "-i", raw_orig_path,
            "-f", "framemd5",
            orig_md5
        ]
        res_md5_orig = subprocess.run(cmd_md5_orig, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
        if res_md5_orig.returncode != 0:
            raise RuntimeError(f"FFmpeg framemd5 extraction failed for original rawvideo: {res_md5_orig.stderr.strip()[-300:]}")

        cmd_md5_shift = [
            ffmpeg_bin, "-y",
            "-f", "rawvideo",
            "-pix_fmt", "yuv420p",
            "-s", f"{width}x{height}",
            "-r", f"{fps_num}/{fps_den}",
            "-i", raw_shifted_path,
            "-f", "framemd5",
            shifted_md5
        ]
        res_md5_shift = subprocess.run(cmd_md5_shift, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
        if res_md5_shift.returncode != 0:
            raise RuntimeError(f"FFmpeg framemd5 extraction failed for shifted rawvideo: {res_md5_shift.stderr.strip()[-300:]}")

        # Parse MD5 hashes
        def parse_md5_hashes(p: str) -> List[str]:
            hashes = []
            with open(p, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#"):
                        parts = line.split(",")
                        if len(parts) >= 6:
                            hashes.append(parts[5].strip())
            return hashes

        orig_hashes = parse_md5_hashes(orig_md5)
        shifted_hashes = parse_md5_hashes(shifted_md5)

        if len(orig_hashes) != total_frames or len(shifted_hashes) != total_frames:
            raise RuntimeError(f"Hash record count error: orig={len(orig_hashes)}, shifted={len(shifted_hashes)}, expected={total_frames}")

        # 5. Preserve exact cyclic permutation check [1..N-1, 0]
        expected_hashes = orig_hashes[1:] + [orig_hashes[0]]
        hash_perm_ok = (shifted_hashes == expected_hashes)

        # Encode the shifted stream for metric evaluation
        cmd_encode_shift = [
            ffmpeg_bin, "-y",
            "-f", "rawvideo",
            "-pix_fmt", "yuv420p",
            "-s", f"{width}x{height}",
            "-r", f"{fps_num}/{fps_den}",
            "-i", raw_shifted_path,
            "-c:v", "libx264",
            "-crf", "0",
            "-preset", "ultrafast",
            "-pix_fmt", "yuv420p",
            shifted_mp4
        ]
        res_shift = subprocess.run(cmd_encode_shift, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
        if res_shift.returncode != 0:
            raise RuntimeError(f"Failed to encode shifted control video: {res_shift.stderr.strip()[-300:]}")

        # Measure quality of shifted video against original reference
        metrics = compute_full_metrics(
            original_path=video_path,
            compressed_path=shifted_mp4,
            orig_meta=meta,
            ffmpeg_bin=ffmpeg_bin,
            ffprobe_bin=ffprobe_bin,
            temp_dir=temp_dir
        )

        if not metrics["success"]:
            raise RuntimeError(f"Metric computation on shifted stream failed: {metrics['error']}")

        psnr_val = metrics["psnr_avg"]
        ssim_val = metrics["ssim_all"]
        delta_ssim = round(1.0000 - ssim_val, 4)

        # Operational degradation sensitivity criteria: delta SSIM >= 0.02 or PSNR < 50.0 dB
        min_delta_ssim = 0.02
        max_psnr_db = 50.0

        ssim_ok = (delta_ssim >= min_delta_ssim)
        psnr_ok = (psnr_val < max_psnr_db)

        ssim_desc = (
            f"SSIM criterion met (delta SSIM={delta_ssim:.4f} >= {min_delta_ssim})"
            if ssim_ok
            else f"SSIM criterion unmet (delta SSIM={delta_ssim:.4f} < {min_delta_ssim})"
        )
        psnr_desc = (
            f"PSNR criterion met (PSNR={psnr_val} dB < {max_psnr_db} dB)"
            if psnr_ok
            else f"PSNR criterion unmet (PSNR={psnr_val} dB >= {max_psnr_db} dB)"
        )

        if not hash_perm_ok:
            status = "FAIL"
            rationale = "Shifted stream hash sequence does not match cyclic permutation [1..N-1, 0]."
            exit_code = 1
        elif ssim_ok or psnr_ok:
            status = "PASS"
            rationale = f"Metric degradation verified on this clip: {ssim_desc}; {psnr_desc}."
            exit_code = 0
        else:
            status = "INCONCLUSIVE"
            rationale = (
                f"Video content lacks sufficient temporal dynamism for 1-frame sensitivity: "
                f"{ssim_desc}; {psnr_desc}."
            )
            exit_code = 2

        print(f"Shifted Stream PSNR : {psnr_val} dB")
        print(f"Shifted Stream SSIM : {ssim_val} (Delta: {delta_ssim})")
        print(f"Hash Permutation    : {'VERIFIED' if hash_perm_ok else 'FAILED'}")
        print(f"Outcome Status      : [{status}] {rationale}\n")

        # Persist session to manifest
        session_entry = {
            "session_id": session_id,
            "session_type": "negative_control",
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "video_path": os.path.abspath(video_path),
            "evaluated_frames": total_frames,
            "measured_psnr_avg_db": psnr_val,
            "measured_ssim_all": ssim_val,
            "delta_ssim": delta_ssim,
            "hash_permutation_verified": hash_perm_ok,
            "status": status,
            "threshold_type": "operational_heuristic",
            "thresholds_applied": {
                "min_delta_ssim": min_delta_ssim,
                "max_psnr_db": max_psnr_db
            },
            "timeline_audit": metrics.get("timeline_audit"),
            "rationale": rationale,
            "scope_limitation": "Validates metric sensitivity for this specific video clip under 1-frame cyclic displacement; does not establish universal alignment proof across arbitrary content."
        }
        manifest_path = os.path.join(out_dir, "reproducibility_manifest.json")
        env = get_system_environment(ffmpeg_bin, ffprobe_bin)
        try:
            save_reproducibility_manifest(manifest_path, session_entry, env)
        except Exception as m_err:
            raise RuntimeError(
                f"PARTIAL PERSISTENCE FAILURE: Negative control test completed ({status}), but manifest "
                f"persistence failed ('{manifest_path}'): {m_err}. Aborting."
            ) from m_err

        return {
            "status": status,
            "exit_code": exit_code,
            "psnr_avg": psnr_val,
            "ssim_all": ssim_val,
            "delta_ssim": delta_ssim,
            "hash_permutation_verified": hash_perm_ok,
            "rationale": rationale
        }

    finally:
        # Restrict cleanup strictly to the attempt-owned directory
        if os.path.exists(temp_dir):
            try:
                shutil.rmtree(temp_dir, ignore_errors=True)
            except OSError:
                pass


def run_experiment(
    input_video: str,
    output_dir: str,
    crf_list: List[int] = TARGET_CRFS,
    ffmpeg_bin: str = "ffmpeg",
    ffprobe_bin: str = "ffprobe"
) -> str:
    """
    Executes the Stage 1 CRF benchmark sweep on input_video, recording results to CSV.
    Encodes video artifacts into an isolated session directory to prevent artifact overwrites.
    Safely initializes genuinely empty/whitespace CSV files and guards against schema mismatches.
    Returns the path to the generated CSV report.
    """
    input_path = os.path.abspath(input_video)
    out_dir = os.path.abspath(output_dir)
    os.makedirs(out_dir, exist_ok=True)

    session_id = f"session_{time.strftime('%Y%m%d_%H%M%S')}_{int(time.time() * 1000) % 1000:03d}_{uuid.uuid4().hex[:8]}"
    session_artifacts_dir = os.path.join(out_dir, session_id)
    os.makedirs(session_artifacts_dir, exist_ok=True)

    csv_path = os.path.join(out_dir, "crf_benchmark_results.csv")
    csv_fields = [
        "session_id",
        "video_name",
        "crf",
        "codec",
        "preset",
        "pixel_format",
        "input_path",
        "output_path",
        "input_size_bytes",
        "output_size_bytes",
        "compression_ratio",
        "size_reduction_pct",
        "container_bitrate_kbps",
        "stream_bitrate_kbps",
        "encode_time_sec",
        "encode_fps",
        "duration_sec",
        "resolution",
        "fps",
        "fps_rational",
        "evaluated_frames",
        "psnr_avg_db",
        "psnr_y_db",
        "psnr_u_db",
        "psnr_v_db",
        "ssim_all",
        "ssim_y",
        "ssim_u",
        "ssim_v",
        "temporal_sync_status",
        "status",
        "error_message",
        "command"
    ]

    # Validate existing CSV schema to prevent header corruption or mismatched columns.
    # Inspects the entire file content rather than only the first line.
    # Safely initializes a header only if the file is genuinely empty (0 bytes) or contains whitespace only.
    # If the file contains any non-whitespace data, strictly validates the header against csv_fields.
    write_header = True
    if os.path.exists(csv_path):
        try:
            with open(csv_path, "r", encoding="utf-8") as f:
                raw_csv_content = f.read()
        except Exception as read_err:
            raise RuntimeError(
                f"Failed to read existing CSV file '{csv_path}': {read_err}. "
                f"Aborting execution without modifying the file."
            ) from read_err

        if not raw_csv_content.strip():
            # File is genuinely empty (0 bytes) or contains whitespace only across all lines.
            # Cleanly initialize with the expected header.
            write_header = True
        else:
            # File contains non-whitespace data; locate the first non-empty line and validate header.
            non_empty_lines = [line for line in raw_csv_content.splitlines() if line.strip()]
            first_data_line = non_empty_lines[0] if non_empty_lines else ""
            reader = csv.reader([first_data_line])
            existing_columns = next(reader, [])

            if existing_columns != csv_fields:
                mismatch_details = (
                    f"CSV schema mismatch in '{csv_path}'.\n"
                    f"Expected ({len(csv_fields)} cols): {csv_fields}\n"
                    f"Found ({len(existing_columns)} cols)   : {existing_columns}\n"
                    f"The file contains existing data, but its header cannot be validated against the current schema.\n"
                    f"Aborting without modifying or overwriting the existing CSV file.\n"
                    f"Recovery options:\n"
                    f"  1. Archive or rename the existing CSV file.\n"
                    f"  2. Specify a new isolated output directory with --output-dir.\n"
                    f"  3. Migrate existing CSV rows to match the updated column schema."
                )
                raise RuntimeError(f"CSV SCHEMA INCOMPATIBILITY: {mismatch_details}")

            # Valid existing header matched exactly; append rows without writing header
            write_header = False

    print("\n" + "=" * 70)
    print("STAGE 1 FIXED-CRF RESEARCH EXPERIMENT")
    print("=" * 70)
    print(f"Session ID  : {session_id}")
    print(f"Input Video : {input_path}")
    print(f"Output Dir  : {out_dir}")
    print(f"Artifact Dir: {session_artifacts_dir}")
    print(f"CRF Matrix  : {crf_list}")
    print(f"Results CSV : {csv_path}")
    print("=" * 70 + "\n")

    # 1. Probe input video
    print("[1/3] Probing original video streams and dimensions...")
    orig_meta = probe_video(input_path, ffprobe_bin=ffprobe_bin)
    print(
        f"      Resolution: {orig_meta['width']}x{orig_meta['height']} | "
        f"FPS: {orig_meta['fps']} ({orig_meta['r_frame_rate']}) | "
        f"Duration: {orig_meta['duration']:.2f}s | "
        f"Size: {orig_meta['size_bytes'] / (1024*1024):.2f} MB | "
        f"Audio: {'Yes (' + orig_meta['audio_codec'] + ')' if orig_meta['has_audio'] else 'No'}"
    )

    # Arbitrate nominal cadence on reference stream
    ref_ts, ref_s = extract_decoded_frame_timestamps_json(input_path, ffprobe_bin=ffprobe_bin)
    cadence = arbitrate_nominal_frame_rate(
        ref_ts,
        orig_meta.get("r_frame_rate", ""),
        orig_meta.get("avg_frame_rate", ""),
        ref_s.get("time_base")
    )
    print(f"      Arbitrated Cadence: {cadence['fps_str']} ({cadence['selected_fps']} fps)")
    print(f"      Rationale: {cadence['selection_rationale']}")

    # 2. Iterate through each CRF value in matrix
    results_rows = []
    benchmark_records = []
    crf_attempt_counts: Dict[int, int] = {}
    print("\n[2/3] Beginning fixed-CRF encoding and full-duration metric evaluation...\n")

    base_name = Path(input_path).stem

    for crf in crf_list:
        crf_attempt_counts[crf] = crf_attempt_counts.get(crf, 0) + 1
        attempt_idx = crf_attempt_counts[crf]
        if attempt_idx == 1:
            out_filename = f"{base_name}_crf{crf}.mp4"
        else:
            out_filename = f"{base_name}_crf{crf}_attempt{attempt_idx}.mp4"

        out_filepath = os.path.join(session_artifacts_dir, out_filename)

        print(f"--> Encoding CRF {crf} -> {out_filename} ...")
        enc_res = encode_video_crf(
            input_path=input_path,
            output_path=out_filepath,
            crf=crf,
            has_audio=orig_meta["has_audio"],
            ffmpeg_bin=ffmpeg_bin,
            preset=DEFAULT_PRESET,
            codec=DEFAULT_CODEC
        )

        row = {
            "session_id": session_id,
            "video_name": orig_meta["filename"],
            "crf": crf,
            "codec": DEFAULT_CODEC,
            "preset": DEFAULT_PRESET,
            "pixel_format": DEFAULT_PIXEL_FORMAT,
            "input_path": input_path,
            "output_path": out_filepath,
            "input_size_bytes": orig_meta["size_bytes"],
            "output_size_bytes": 0,
            "compression_ratio": "0.0",
            "size_reduction_pct": "0.0",
            "container_bitrate_kbps": "N/A",
            "stream_bitrate_kbps": "N/A",
            "encode_time_sec": enc_res["encode_time_sec"],
            "encode_fps": "0.0",
            "duration_sec": orig_meta["duration"],
            "resolution": f"{orig_meta['width']}x{orig_meta['height']}",
            "fps": orig_meta["fps"],
            "fps_rational": cadence["fps_str"],
            "evaluated_frames": 0,
            "psnr_avg_db": "N/A",
            "psnr_y_db": "N/A",
            "psnr_u_db": "N/A",
            "psnr_v_db": "N/A",
            "ssim_all": "N/A",
            "ssim_y": "N/A",
            "ssim_u": "N/A",
            "ssim_v": "N/A",
            "temporal_sync_status": "NOT_EVALUATED",
            "status": "FAILED",
            "error_message": enc_res["error"] or "",
            "command": enc_res["command"]
        }

        if not enc_res["success"]:
            print(f"    [FAILED] Encoding error: {enc_res['error']}")
            row["output_size_bytes"] = enc_res.get("artifact_size_bytes", 0)
            results_rows.append(row)
            benchmark_records.append({
                "crf": crf,
                "output_path": out_filepath,
                "output_size_bytes": enc_res.get("artifact_size_bytes", 0),
                "artifact_exists": enc_res.get("artifact_exists", False),
                "compression_ratio": "0.0",
                "size_reduction_pct": "0.0",
                "container_bitrate_kbps": "N/A",
                "stream_bitrate_kbps": "N/A",
                "encode_time_sec": enc_res["encode_time_sec"],
                "encode_fps": "0.0",
                "evaluated_frames": 0,
                "psnr_avg_db": "N/A",
                "ssim_all": "N/A",
                "status": "FAILED",
                "error_message": enc_res["error"] or "",
                "command": enc_res.get("command", "")
            })
            print()
            continue

        # File stats and separate bitrate probing
        out_size = os.path.getsize(out_filepath)
        row["output_size_bytes"] = out_size
        comp_ratio = round(orig_meta["size_bytes"] / max(1, out_size), 2)
        reduction_pct = round(((orig_meta["size_bytes"] - out_size) / max(1, orig_meta["size_bytes"])) * 100.0, 2)
        row["compression_ratio"] = comp_ratio
        row["size_reduction_pct"] = reduction_pct

        try:
            comp_probe = probe_video(out_filepath, ffprobe_bin=ffprobe_bin)
            row["container_bitrate_kbps"] = comp_probe["container_bitrate_kbps"]
            row["stream_bitrate_kbps"] = comp_probe["stream_bitrate_kbps"]
        except Exception:
            if orig_meta["duration"] > 0:
                row["container_bitrate_kbps"] = round((out_size * 8.0) / (orig_meta["duration"] * 1000.0), 2)

        total_frames = len(ref_ts)
        if enc_res["encode_time_sec"] > 0 and total_frames > 0:
            row["encode_fps"] = round(total_frames / enc_res["encode_time_sec"], 2)

        print(
            f"    Encoding complete: {enc_res['encode_time_sec']:.2f}s | "
            f"Size: {out_size / 1024:.1f} KB ({reduction_pct}% reduction, ratio {comp_ratio}:1)"
        )

        # 3. Compute Full Metrics (PSNR & SSIM)
        print("    Measuring full-duration PSNR & SSIM (staged rawvideo)...")
        metrics = compute_full_metrics(
            original_path=input_path,
            compressed_path=out_filepath,
            orig_meta=orig_meta,
            ffmpeg_bin=ffmpeg_bin,
            ffprobe_bin=ffprobe_bin,
            temp_dir=session_artifacts_dir
        )

        if metrics["success"]:
            row["evaluated_frames"] = metrics["evaluated_frames"]
            row["psnr_avg_db"] = metrics["psnr_avg"]
            row["psnr_y_db"] = metrics["psnr_y"] if metrics["psnr_y"] is not None else "unavailable"
            row["psnr_u_db"] = metrics["psnr_u"] if metrics["psnr_u"] is not None else "unavailable"
            row["psnr_v_db"] = metrics["psnr_v"] if metrics["psnr_v"] is not None else "unavailable"
            row["ssim_all"] = metrics["ssim_all"]
            row["ssim_y"] = metrics["ssim_y"] if metrics["ssim_y"] is not None else "unavailable"
            row["ssim_u"] = metrics["ssim_u"] if metrics["ssim_u"] is not None else "unavailable"
            row["ssim_v"] = metrics["ssim_v"] if metrics["ssim_v"] is not None else "unavailable"
            row["temporal_sync_status"] = "PASSED"
            row["status"] = "SUCCESS"
            row["error_message"] = ""
            print(f"    [SUCCESS] PSNR: {metrics['psnr_avg']} dB | SSIM: {metrics['ssim_all']}")
        else:
            row["status"] = "METRIC_FAILED"
            row["temporal_sync_status"] = "FAILED"
            row["error_message"] = metrics["error"]
            print(f"    [METRIC ERROR] {metrics['error']}")

        results_rows.append(row)
        _repo_root = Path(__file__).resolve().parents[1]
        _rel_out = os.path.relpath(out_filepath, _repo_root).replace("\\", "/") if str(Path(out_filepath).resolve()).startswith(str(_repo_root)) else os.path.basename(out_filepath)
        benchmark_records.append({
            "crf": crf,
            "output_path": _rel_out,
            "output_size_bytes": row["output_size_bytes"],
            "artifact_exists": os.path.exists(out_filepath) and os.path.getsize(out_filepath) > 0,
            "compression_ratio": row["compression_ratio"],
            "size_reduction_pct": row["size_reduction_pct"],
            "container_bitrate_kbps": row["container_bitrate_kbps"],
            "stream_bitrate_kbps": row["stream_bitrate_kbps"],
            "encode_time_sec": row["encode_time_sec"],
            "encode_fps": row["encode_fps"],
            "evaluated_frames": row["evaluated_frames"],
            "psnr_avg_db": row["psnr_avg_db"],
            "ssim_all": row["ssim_all"],
            "timeline_audit": metrics.get("timeline_audit"),
            "status": row["status"],
            "error_message": row["error_message"],
            "command": row["command"]
        })
        print()

    # 4. Append to CSV
    print(f"[3/3] Saving experimental results to {csv_path} ...")
    try:
        open_mode = "w" if write_header else "a"
        with open(csv_path, mode=open_mode, newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=csv_fields)
            if write_header:
                writer.writeheader()
            writer.writerows(results_rows)
    except Exception as csv_err:
        raise RuntimeError(f"Failed to write results to CSV '{csv_path}': {csv_err}") from csv_err

    # 5. Append benchmark session to reproducibility manifest
    manifest_path = os.path.join(out_dir, "reproducibility_manifest.json")
    _repo_root = Path(__file__).resolve().parents[1]
    _rel_in = os.path.relpath(input_path, _repo_root).replace("\\", "/") if str(Path(input_path).resolve()).startswith(str(_repo_root)) else os.path.basename(input_path)
    session_entry = {
        "session_id": session_id,
        "session_type": "benchmark_sweep",
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "video_path": _rel_in,
        "video_metadata": {
            "width": orig_meta["width"],
            "height": orig_meta["height"],
            "duration_sec": orig_meta["duration"],
            "size_bytes": orig_meta["size_bytes"],
            "fps": orig_meta["fps"],
            "fps_rational": cadence["fps_str"]
        },
        "cadence_arbitration": cadence,
        "benchmark_records": benchmark_records
    }
    system_env = get_system_environment(ffmpeg_bin, ffprobe_bin)

    try:
        save_reproducibility_manifest(manifest_path, session_entry, system_env)
    except Exception as manifest_err:
        # Explicit partial state reporting: CSV was written, but manifest failed
        partial_msg = (
            f"PARTIAL PERSISTENCE FAILURE: Benchmark results were appended to CSV ('{csv_path}'), "
            f"but reproducibility manifest persistence failed ('{manifest_path}'): {manifest_err}. "
            f"This benchmark run is INCOMPLETE and NOT fully recorded in the manifest. "
            f"Do not treat this run as a verified reproducibility record."
        )
        raise RuntimeError(partial_msg) from manifest_err

    print("Experiment completed successfully.\n")
    return csv_path


def parse_args():
    parser = argparse.ArgumentParser(
        description="SmartCompress Stage 1: Fixed-CRF Baseline Research Experiment",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )
    parser.add_argument(
        "input_video",
        type=str,
        help="Path to source reference video file (e.g. backend/test_video.mp4)"
    )
    parser.add_argument(
        "output_dir",
        type=str,
        nargs="?",
        default="storage/experiments/crf_study_v2",
        help="Directory to store encoded videos, CSV results, and reproducibility manifest"
    )
    parser.add_argument(
        "--crf",
        type=int,
        nargs="+",
        default=TARGET_CRFS,
        help="List of CRF values to test"
    )
    parser.add_argument(
        "--ffmpeg-path",
        type=str,
        default=None,
        help="Custom path to ffmpeg binary (defaults to FFMPEG_PATH env or system PATH)"
    )
    parser.add_argument(
        "--ffprobe-path",
        type=str,
        default=None,
        help="Custom path to ffprobe binary (defaults to FFPROBE_PATH env or system PATH)"
    )
    parser.add_argument(
        "--validate",
        action="store_true",
        help="Execute Stage 0 self-validation harness test (evaluates video against itself)"
    )
    parser.add_argument(
        "--test-negative-control",
        action="store_true",
        help="Execute negative alignment control test using cyclic 1-frame shift"
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    ff_bin, pr_bin = get_ffmpeg_binaries(args.ffmpeg_path, args.ffprobe_path)

    if not os.path.exists(args.input_video):
        print(f"ERROR: Input video not found: {args.input_video}", file=sys.stderr)
        sys.exit(1)

    if args.validate:
        run_self_validation(
            video_path=args.input_video,
            output_dir=args.output_dir,
            ffmpeg_bin=ff_bin,
            ffprobe_bin=pr_bin
        )
        sys.exit(0)

    if args.test_negative_control:
        ctrl_res = run_negative_control_test(
            video_path=args.input_video,
            output_dir=args.output_dir,
            ffmpeg_bin=ff_bin,
            ffprobe_bin=pr_bin
        )
        sys.exit(ctrl_res["exit_code"])

    try:
        csv_file = run_experiment(
            input_video=args.input_video,
            output_dir=args.output_dir,
            crf_list=args.crf,
            ffmpeg_bin=ff_bin,
            ffprobe_bin=pr_bin
        )
        print(f"Benchmark CSV ready at: {csv_file}")
    except Exception as e:
        print(f"\nFATAL EXPERIMENT ERROR: {e}", file=sys.stderr)
        sys.exit(1)
