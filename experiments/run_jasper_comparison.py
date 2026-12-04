#!/usr/bin/env python3
"""
Research Experiment Script: Fixed-CRF Baseline vs. SmartCompress / JASPER
========================================================================
Performs a controlled, repeatable comparative evaluation of standard Fixed-CRF
encoding against JASPER's content-adaptive, dual-budget compression pipeline.

Methodological Safeguards & Audit Principles:
1. Independent Frame Seeks in Rawvideo:
   Every frame access in YUV420P rawvideo explicitly seeks to offset = frame_idx * frame_bytes
   before reading luma_bytes (width * height). In YUV420P, each frame occupies
   width * height * 1.5 bytes. Seeking independently ensures chroma planes (U and V)
   between consecutive frames are never read as luma data.
2. Operational Heuristic Verification & Explicit Limits:
   Equal decoded frame counts, timeline compatibility, and boundary/checkpoint MAD checks
   are operational heuristics that detect presentation drift, seek slips, and phase offsets.
   They do NOT mathematically prove semantic visual correspondence across static sequences
   or complex spatial transformations. A consistent validation policy is applied to both
   Fixed-CRF and JASPER outputs. If correspondence cannot be established, quality metrics
   are reported as invalid/None.
3. Defensible Packet-Level Byte Accounting & Audio Stream Detection:
   Video-stream and audio-stream byte counts are probed by summing exact packet payload
   sizes from ffprobe. If exact packet inspection is unavailable, values are explicitly
   flagged as non-exact and not treated as exact numbers in comparisons. Audio-stream
   detection strictly distinguishes 'no audio' (definitively absent) from 'audio probe failed'.
   If audio detection or probing fails when audio is present, container overhead is marked
   unavailable (None) rather than falsely assuming zero audio bytes.
4. Defensible JASPER Execution Path Auditing & Packet Content Hashing:
   The execution path is inspected by comparing the sequence of segment video packet
   payload content hashes (via FFmpeg framemd5 with stream copy) and packet sizes directly
   against the final output video packets. If packet hashes/sizes match verbatim, the run
   is classified as ADAPTIVE_CONCAT and labeled as an operational verification heuristic
   rather than an absolute claim of proof. If there is any discrepancy, missing files,
   or inability to inspect packets, the run is classified as UNKNOWN (without assuming fallback)
   and excluded from adaptive-method claims.
5. Consistent Budget Semantics:
   requested_budget_bytes applies strictly to JASPER (set to None for Fixed-CRF).
   Distinguishes requested budget, actual container size, actual video bytes, and
   container overhead. JASPER budget compliance is evaluated against total container
   size, matching the exact size definition it optimizes.
6. Collision-Proof Artifact Filenames:
   Artifact filenames incorporate exact integer byte counts, attempt indices, and
   session ID slices (e.g. {stem}_jasper_b{budget_bytes}bytes_idx{idx}_{session_id[-8:]}.mp4),
   preventing collisions even when budgets round to identical displayed MB values.
7. Explicit Status and Safeguarded Cleanup:
   Exceptions at every benchmark stage (setup, Fixed-CRF encode, budget calculation,
   JASPER encode, quality evaluation, or unexpected top-level abort) are persisted
   with an explicit FAILED status and diagnostic error message in both the CSV and
   the reproducibility manifest. A session is marked COMPLETED only when 100% of runs succeed;
   it is never falsely marked completed when errors occur. Every attempt runs in an
   isolated temporary directory cleaned up in finally blocks.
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
import asyncio
from pathlib import Path
from typing import Dict, Any, Optional, Tuple, List, Union, NamedTuple

# Ensure project root is available on sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Import proven evaluation and synchronization utilities from run_crf_experiment
from experiments.run_crf_experiment import (
    probe_video,
    extract_decoded_frame_timestamps_json,
    arbitrate_nominal_frame_rate,
    validate_timeline_compatibility,
    TimelineValidationResult,
    compute_full_metrics,
    atomic_publish_no_clobber,
    get_system_environment,
    save_reproducibility_manifest,
)

# Import production JASPER modules without modifying any production code
from backend.app.config import settings
from backend.app.services.jasper_analyzer import analyze_video_jasper
from backend.app.services.jasper_optimizer import JasperOptimizer, SegmentCandidate
from backend.app.services.jasper_compression import (
    calibrate_jasper_segments,
    compress_video_jasper,
    compute_psnr_ssim,
    compute_vmaf,
)
from backend.app.utils.ffmpeg import (
    compute_bitrate_kbps,
    extract_metadata,
    get_encoder_environment,
    probe_format_info,
    probe_stream_path_metrics,
)


# Default Primary Overlapping CRF grid (CRF 20 to 34 matches JASPER's allowable choice set)
PRIMARY_CRFS: List[int] = [20, 23, 26, 28, 31, 34]

# CSV Schema definition for jasper_comparison_results.csv
JASPER_COMPARISON_CSV_HEADER: List[str] = [
    "session_id",
    "timestamp",
    "video_path",
    "video_filename",
    "content_category",
    "pipeline",
    "crf",
    "requested_budget_bytes",
    "actual_container_size_bytes",
    "actual_video_stream_bytes",
    "actual_audio_stream_bytes",
    "container_overhead_bytes",
    "is_video_bytes_exact",
    "container_bitrate_kbps",
    "video_stream_bitrate_kbps",
    "budget_compliance_ratio",
    "size_reduction_pct",
    "evaluated_frames",
    "execution_path",
    "frame_correspondence_verified",
    "psnr_avg_db",
    "psnr_y_db",
    "psnr_u_db",
    "psnr_v_db",
    "ssim_all",
    "ssim_y",
    "ssim_u",
    "ssim_v",
    "encode_time_sec",
    "analysis_time_sec",
    "optimization_time_sec",
    "total_pipeline_time_sec",
    "status",
    "error_message"
]


def probe_stream_packets(
    filepath: str,
    stream_type: str,
    ffprobe_bin: str = "ffprobe"
) -> Tuple[Optional[List[int]], bool]:
    """
    Computes exact packet payload sizes for a given stream ('v' or 'a')
    by reading individual packet sizes from ffprobe.
    Returns (packet_sizes_list, is_exact). If probing fails, returns (None, False).
    """
    cmd = [
        ffprobe_bin, "-v", "error",
        "-select_streams", f"{stream_type}:0",
        "-show_entries", "packet=size",
        "-of", "csv=p=0",
        filepath
    ]
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
        if res.returncode == 0 and res.stdout.strip():
            sizes = [int(line.strip()) for line in res.stdout.splitlines() if line.strip().isdigit()]
            if sizes:
                return sizes, True
    except Exception:
        pass
    return None, False


def probe_stream_packet_hashes(
    filepath: str,
    stream_type: str,
    ffmpeg_bin: str = "ffmpeg"
) -> Tuple[Optional[List[str]], Optional[List[int]], bool]:
    """
    Extracts packet-payload MD5 hashes and sizes for a stream ('v' or 'a') using FFmpeg's
    framemd5 muxer with stream-copy. Computes bitstream content hashes of each compressed packet payload.
    Fails the whole probe if any non-comment record is malformed or missing size/hash.
    Returns (packet_hashes_list, packet_sizes_list, is_exact). If probing fails, returns (None, None, False).
    """
    cmd = [
        ffmpeg_bin, "-v", "error",
        "-i", filepath,
        "-map", f"0:{stream_type}:0",
        "-c", "copy",
        "-f", "framemd5",
        "-"
    ]
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
        if res.returncode == 0 and res.stdout.strip():
            hashes: List[str] = []
            sizes: List[int] = []
            for line in res.stdout.splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                parts = [p.strip() for p in line.split(",")]
                if len(parts) < 6 or not parts[-2].isdigit() or not parts[-1]:
                    return None, None, False
                sizes.append(int(parts[-2]))
                hashes.append(parts[-1])
            if hashes and len(hashes) == len(sizes):
                return hashes, sizes, True
    except Exception:
        pass
    return None, None, False


def probe_packet_data_pts_flags(
    filepath: str,
    stream_type: str,
    packet_idx: int,
    ffprobe_bin: str = "ffprobe"
) -> Tuple[Optional[bytes], Optional[float], bool]:
    """
    Extracts raw compressed payload bytes, presentation timestamp (pts_time in seconds),
    and keyframe flag for a single packet at packet_idx using ffprobe in structured JSON format.
    Validates that parsed payload byte length matches the probed packet size.
    Returns (payload_bytes, pts_time_sec, is_keyframe). If probing fails, data is malformed,
    or packet_idx is out of range, returns (None, None, False).
    """
    cmd = [
        ffprobe_bin, "-v", "error",
        "-select_streams", f"{stream_type}:0",
        "-show_entries", "packet=data,size,pts_time,flags",
        "-of", "json",
        filepath
    ]
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
        if res.returncode != 0 or not res.stdout.strip():
            return None, None, False
        data = json.loads(res.stdout)
        packets = data.get("packets", [])
        if not (0 <= packet_idx < len(packets)):
            return None, None, False
        pkt = packets[packet_idx]
        hex_data = pkt.get("data")
        expected_size = int(pkt.get("size", 0) or 0)
        pts_str = pkt.get("pts_time")
        is_key = "K" in str(pkt.get("flags", ""))
        if pts_str is None or not hex_data or not isinstance(hex_data, str):
            return None, None, False
        pts_val = float(pts_str)
        if not math.isfinite(pts_val):
            return None, None, False
        payload = bytes.fromhex(hex_data.strip())
        if expected_size > 0 and len(payload) != expected_size:
            return None, None, False
        return payload, pts_val, is_key
    except Exception:
        return None, None, False


def validate_h264_extradata_prefix(prefix: bytes) -> Tuple[bool, str]:
    """
    Evaluates whether bytes prepended to a boundary keyframe packet exhibit supporting structural
    evidence of valid length-prefixed H.264 parameter set / metadata NAL units (SPS=7, PPS=8, SEI=6, AUD=9).
    Returns (is_consistent, diagnostic_message).
    """
    if not prefix or len(prefix) > 256:
        return False, f"Prefix length {len(prefix)}B out of expected extradata range (1..256B)."
    offset = 0
    nal_types: List[int] = []
    while offset < len(prefix):
        if offset + 4 > len(prefix):
            return False, f"Truncated NAL length prefix at byte offset {offset} (prefix len={len(prefix)}B)."
        nal_len = int.from_bytes(prefix[offset:offset + 4], "big")
        offset += 4
        if nal_len <= 0 or offset + nal_len > len(prefix):
            return False, f"Invalid NAL length {nal_len} at byte offset {offset} (prefix len={len(prefix)}B)."
        nal_types.append(prefix[offset] & 0x1F)
        offset += nal_len
    valid_types = {6, 7, 8, 9}
    if not nal_types or not set(nal_types).issubset(valid_types):
        return False, f"Prefix contains non-parameter/non-metadata NAL units {nal_types} (expected subset of {valid_types})."
    return True, f"Supporting structural evidence of in-band extradata NAL units: types {nal_types} ({len(prefix)}B)."


def detect_audio_stream_presence(filepath: str, ffprobe_bin: str = "ffprobe") -> Optional[bool]:
    """
    Distinguishes whether an audio stream is definitively present, definitively absent,
    or if the detection probe failed.
    Returns:
      True:  Audio stream definitively present.
      False: Audio stream definitively absent (probe succeeded, zero audio streams found).
      None:  Probe failed (non-zero exit code or execution error).
    """
    cmd = [
        ffprobe_bin, "-v", "error",
        "-select_streams", "a:0",
        "-show_entries", "stream=codec_type",
        "-of", "csv=p=0",
        filepath
    ]
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
        if res.returncode == 0:
            output = res.stdout.strip()
            if output == "audio":
                return True
            elif output == "":
                return False
            else:
                return None
        return None
    except Exception:
        return None


def parse_video_stream_info(filepath: str, ffprobe_bin: str = "ffprobe") -> Dict[str, Any]:
    """
    Extracts precise container-level and stream-level bitrate and byte counts.
    Uses exact packet-level summing for video and audio payloads to eliminate estimation errors.
    If exact packet counts cannot be determined, labels them explicitly as non-exact.
    Strictly distinguishes 'no audio stream' from 'audio probe failed'. If audio detection
    or packet probing fails, container overhead is marked unavailable (None) rather than
    falsely assuming zero audio bytes.
    """
    cmd = [
        ffprobe_bin,
        "-v", "error",
        "-show_entries", "format=duration,size,bit_rate",
        "-of", "json",
        filepath
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"Failed to probe format info for '{filepath}': {res.stderr.strip()[-300:]}")

    data = json.loads(res.stdout)
    fmt = data.get("format", {})

    container_bytes = int(fmt.get("size", 0) or os.path.getsize(filepath))
    container_duration = float(fmt.get("duration", 0.0) or 0.0)
    container_bitrate_kbps = round((container_bytes * 8.0) / (container_duration * 1000.0), 2) if container_duration > 0 else 0.0

    # Distinguish audio presence: True (present), False (absent), None (probe failed)
    audio_presence = detect_audio_stream_presence(filepath, ffprobe_bin=ffprobe_bin)

    # Probe exact packet-level bytes for video
    video_packets, video_exact = probe_stream_packets(filepath, "v", ffprobe_bin=ffprobe_bin)
    video_packet_bytes = sum(video_packets) if video_exact and video_packets is not None else None

    # Probe exact packet-level bytes for audio based on presence
    if audio_presence is True:
        audio_packets, audio_exact = probe_stream_packets(filepath, "a", ffprobe_bin=ffprobe_bin)
        audio_packet_bytes = sum(audio_packets) if audio_exact and audio_packets is not None else None
    elif audio_presence is False:
        audio_packet_bytes = 0
        audio_exact = True
    else:
        # Audio probe failed: do not assume audio was 0; mark unavailable
        audio_packet_bytes = None
        audio_exact = False

    if video_exact and video_packet_bytes is not None and container_duration > 0:
        video_bitrate_kbps = round((video_packet_bytes * 8.0) / (container_duration * 1000.0), 2)
    else:
        video_bitrate_kbps = None

    # Calculate container overhead strictly when all present streams have exact packet accounting
    if video_exact and video_packet_bytes is not None and audio_exact and audio_packet_bytes is not None:
        overhead_bytes = max(0, container_bytes - (video_packet_bytes + audio_packet_bytes))
    else:
        # If audio detection or probing failed, mark overhead unavailable
        overhead_bytes = None

    return {
        "container_size_bytes": container_bytes,
        "container_duration_sec": container_duration,
        "container_bitrate_kbps": container_bitrate_kbps,
        "video_stream_bytes": video_packet_bytes,
        "video_stream_bitrate_kbps": video_bitrate_kbps,
        "audio_stream_bytes": audio_packet_bytes if audio_presence is not False else 0,
        "container_overhead_bytes": overhead_bytes,
        "is_video_bytes_exact": video_exact,
        "is_audio_bytes_exact": audio_exact,
        "has_audio": audio_presence
    }


def read_luma_plane(file_obj, frame_idx: int, frame_bytes: int, luma_bytes: int) -> bytes:
    """
    Independently seeks to the start of frame_idx and reads its luma plane.
    In YUV420P, each frame occupies width * height * 1.5 bytes. Seeking to
    frame_idx * frame_bytes ensures chroma planes (U and V) between consecutive
    frames are never read as luma data.
    """
    file_obj.seek(frame_idx * frame_bytes)
    data = file_obj.read(luma_bytes)
    if len(data) != luma_bytes:
        raise EOFError(f"Premature EOF reading luma plane for frame #{frame_idx} (got {len(data)}/{luma_bytes} bytes).")
    return data


def verify_frame_correspondence(
    ref_raw_path: str,
    comp_raw_path: str,
    width: int,
    height: int,
    total_frames: int,
    check_frames: Optional[List[int]] = None
) -> Tuple[bool, str]:
    """
    Evaluates temporal frame correspondence and tests for phase slips between
    reference and compressed rawvideo streams using independent frame seeks.

    Methodological Safeguards:
    - In YUV420P rawvideo, each frame occupies:
      frame_bytes = width * height * 3 // 2 (Y plane: width*height, U: 1/4, V: 1/4).
    - Every frame access MUST seek independently to offset = frame_idx * frame_bytes
      before reading luma_bytes, guaranteeing that chroma planes between consecutive
      frames are never read as luma data.
    - Evaluates local Mean Absolute Difference (MAD) against co-indexed and adjacent frames.

    Operational Heuristic Limitations:
    - This check is an operational heuristic that detects frame count discrepancies,
      decoder desynchronization, 1-frame seek-slips, and segment boundary phase offsets.
    - It does NOT mathematically prove ground-truth semantic visual correspondence across
      static sequences (where adjacent frames are identical) or sub-frame temporal resamplings.
    - If correspondence cannot be established, quality metrics must be reported as None/invalid.
    """
    frame_bytes = width * height * 3 // 2
    luma_bytes = width * height
    expected_raw_bytes = total_frames * frame_bytes

    if not os.path.exists(ref_raw_path) or not os.path.exists(comp_raw_path):
        return False, "Rawvideo files missing for correspondence verification."

    ref_size = os.path.getsize(ref_raw_path)
    comp_size = os.path.getsize(comp_raw_path)

    if ref_size != expected_raw_bytes:
        return False, f"Reference rawvideo byte count mismatch: expected {expected_raw_bytes}, got {ref_size}."

    if comp_size != expected_raw_bytes:
        actual_comp_frames = comp_size // frame_bytes
        return False, f"Decoded compressed frame count mismatch: expected {total_frames} frames ({expected_raw_bytes}B), got {actual_comp_frames} frames ({comp_size}B)."

    if not check_frames:
        # Default checkpoints across video if no specific frames provided
        check_frames = [
            max(1, int(total_frames * p))
            for p in [0.10, 0.25, 0.50, 0.75, 0.90]
            if 1 < int(total_frames * p) < total_frames - 2
        ]

    # Deduplicate and sort check frame indices
    valid_check_frames = sorted(list(set(
        idx for idx in check_frames
        if 1 <= idx <= total_frames - 2
    )))

    if not valid_check_frames:
        return True, "No intermediate transition frames to inspect; raw byte counts and frame counts match."

    try:
        with open(ref_raw_path, "rb") as f_ref, open(comp_raw_path, "rb") as f_comp:
            for idx in valid_check_frames:
                # Independent seeks in reference file (skipping chroma planes)
                ref_prev = read_luma_plane(f_ref, idx - 1, frame_bytes, luma_bytes)
                ref_curr = read_luma_plane(f_ref, idx, frame_bytes, luma_bytes)
                ref_next = read_luma_plane(f_ref, idx + 1, frame_bytes, luma_bytes)

                # Independent seek in compressed file
                comp_curr = read_luma_plane(f_comp, idx, frame_bytes, luma_bytes)

                # Compute sampled Mean Absolute Difference (MAD) across luma plane
                sample_step = max(1, luma_bytes // 4096)
                mad_curr = sum(abs(comp_curr[i] - ref_curr[i]) for i in range(0, luma_bytes, sample_step))
                mad_prev = sum(abs(comp_curr[i] - ref_prev[i]) for i in range(0, luma_bytes, sample_step))
                mad_next = sum(abs(comp_curr[i] - ref_next[i]) for i in range(0, luma_bytes, sample_step))

                ref_motion_prev = sum(abs(ref_curr[i] - ref_prev[i]) for i in range(0, luma_bytes, sample_step))
                ref_motion_next = sum(abs(ref_curr[i] - ref_next[i]) for i in range(0, luma_bytes, sample_step))

                # If significant temporal motion exists between adjacent reference frames
                threshold_motion = 15 * (luma_bytes // sample_step)
                if ref_motion_prev > threshold_motion or ref_motion_next > threshold_motion:
                    # If compressed frame aligns significantly closer to a neighbor frame than the co-indexed frame
                    if (mad_prev + 500) < mad_curr or (mad_next + 500) < mad_curr:
                        return False, (
                            f"Phase slip detected at frame #{idx}: "
                            f"MAD(curr)={mad_curr}, MAD(prev)={mad_prev}, MAD(next)={mad_next}. "
                            f"Compressed stream suffered temporal displacement relative to reference."
                        )
    except EOFError as eof_err:
        return False, f"EOF reading rawvideo frames: {eof_err}"
    except Exception as ex:
        return False, f"Unexpected error during correspondence verification: {ex}"

    return True, f"Correspondence heuristic check passed across {len(valid_check_frames)} checkpoint/boundary frames."


def detect_jasper_execution_path(
    temp_segments_dir: str,
    allocations: List[Dict[str, Any]],
    final_output_path: str,
    nominal_interval: float = 1.0 / 30.0,
    ffmpeg_bin: str = "ffmpeg",
    ffprobe_bin: str = "ffprobe"
) -> Tuple[str, str]:
    """
    Evaluates whether JASPER output is consistent with multi-segment adaptive concatenation
    or if the execution path is indeterminate, without modifying production files.

    Operational Verification Protocol:
    1. Segment presence: All segment files (seg_{id}.mp4) and jasper_concat_list.txt must exist and be non-empty.
    2. Segment span mapping: Each segment S_k is mapped to an expected continuous packet span [B_k, B_k + N_k - 1]
       in the final output, ordered by allocation sequence.
    3. Packet ordering: Both ffprobe and framemd5 emit packets in demux/DTS order. List lengths, cumulative spans,
       and boundary indices are validated before any indexed access.
    4. Span-wide interior packet verification: For every segment, all interior packets across its entire span
       are verified to match the segment's packets verbatim in both size and compressed bitstream MD5 hash.
    5. Boundary packet structural verification: For each transition boundary, timestamp progression is validated,
       and the boundary packet is verified to contain the segment keyframe payload as an exact suffix. Any prepended
       bytes must structurally match length-prefixed H.264 parameter set / metadata NAL units (SPS=7, PPS=8, SEI=6, AUD=9).
       This provides supporting structural evidence, not an absolute proof of the full encoding pipeline.
    6. If hashes or required verification data are unavailable, or if any segment span cannot be verified,
       returns UNKNOWN. Excluded from adaptive method claims.
    """
    concat_list_file = os.path.join(temp_segments_dir, "jasper_concat_list.txt")
    if not os.path.exists(concat_list_file):
        return "UNKNOWN", "Concat list missing; execution path cannot be established reliably. Excluded from adaptive method claims."

    missing_segs = [
        a["segment_id"] for a in allocations
        if not os.path.exists(os.path.join(temp_segments_dir, f"seg_{a['segment_id']}.mp4"))
        or os.path.getsize(os.path.join(temp_segments_dir, f"seg_{a['segment_id']}.mp4")) == 0
    ]
    if missing_segs:
        return "UNKNOWN", f"Segment files {missing_segs} missing or 0 bytes; execution path cannot be established reliably. Excluded from adaptive method claims."

    if not isinstance(nominal_interval, (int, float)) or not math.isfinite(nominal_interval) or nominal_interval <= 0:
        return "UNKNOWN", f"Invalid nominal frame interval ({nominal_interval}); execution path indeterminate."

    concatenated_seg_packets: List[int] = []
    concatenated_seg_hashes: List[str] = []
    segment_spans: List[Dict[str, Any]] = []
    current_offset = 0

    for idx, a in enumerate(allocations):
        seg_path = os.path.join(temp_segments_dir, f"seg_{a['segment_id']}.mp4")
        seg_packets, is_exact = probe_stream_packets(seg_path, "v", ffprobe_bin=ffprobe_bin)
        if not is_exact or not seg_packets:
            return "UNKNOWN", f"Could not extract exact video packets for segment {a['segment_id']}; execution path indeterminate."
        seg_hashes, seg_fmd5_sizes, h_exact = probe_stream_packet_hashes(seg_path, "v", ffmpeg_bin=ffmpeg_bin)
        if not h_exact or not seg_hashes or not seg_fmd5_sizes:
            return "UNKNOWN", f"Packet-content hashes unavailable for segment {a['segment_id']}; execution path indeterminate."
        # Cross-tool consistency check: verify ffprobe and framemd5 report identical packet size sequences
        if seg_packets != seg_fmd5_sizes:
            return "UNKNOWN", f"FFprobe and framemd5 packet size sequence mismatch for segment {a['segment_id']}; ordering cannot be established 1-to-1."

        segment_spans.append({
            "seg_idx": idx,
            "seg_id": a["segment_id"],
            "seg_path": seg_path,
            "start_offset": current_offset,
            "count": len(seg_packets),
            "packets": seg_packets,
            "hashes": seg_hashes
        })
        concatenated_seg_packets.extend(seg_packets)
        concatenated_seg_hashes.extend(seg_hashes)
        current_offset += len(seg_packets)

    total_expected_packets = len(concatenated_seg_packets)
    if total_expected_packets == 0:
        return "UNKNOWN", "Total expected packet count from segments is zero; execution path indeterminate."

    # Extract exact packet size and hash sequence for final output
    final_video_packets, final_exact = probe_stream_packets(final_output_path, "v", ffprobe_bin=ffprobe_bin)
    if not final_exact or not final_video_packets:
        return "UNKNOWN", "Could not extract exact video packets for final output; execution path indeterminate."

    final_hashes, final_fmd5_sizes, fh_exact = probe_stream_packet_hashes(final_output_path, "v", ffmpeg_bin=ffmpeg_bin)
    if not fh_exact or not final_hashes or not final_fmd5_sizes:
        return "UNKNOWN", "Packet-content hashes unavailable for final output; execution path indeterminate."

    # Cross-tool consistency check on final output
    if final_video_packets != final_fmd5_sizes:
        return "UNKNOWN", "FFprobe and framemd5 packet size sequence mismatch on final output; ordering cannot be established 1-to-1."

    # Step 1: Pre-validation of total packet counts across all lists
    if len(final_video_packets) != total_expected_packets:
        return "UNKNOWN", (
            f"Execution path indeterminate: final output packet count ({len(final_video_packets)}) "
            f"does not match concatenated segment packet count ({total_expected_packets}). "
            f"Excluded from adaptive method claims."
        )
    if len(final_hashes) != total_expected_packets:
        return "UNKNOWN", (
            f"Execution path indeterminate: final output packet hash count ({len(final_hashes)}) "
            f"does not match expected packet count ({total_expected_packets}). "
            f"Excluded from adaptive method claims."
        )

    # Step 2: Validate each segment's entire continuous packet span
    boundary_indices = {s["start_offset"] for s in segment_spans if s["seg_idx"] > 0}
    for span in segment_spans:
        b_start = span["start_offset"]
        b_count = span["count"]
        seg_idx = span["seg_idx"]

        if not (0 <= b_start < total_expected_packets) or (b_start + b_count > total_expected_packets):
            return "UNKNOWN", f"Segment {seg_idx} packet span [{b_start}, {b_start + b_count}) out of bounds; execution path indeterminate."

        # Verify all interior packets in this segment's span match verbatim in size and compressed payload hash
        start_m = 0 if seg_idx == 0 else 1
        for m in range(start_m, b_count):
            final_idx = b_start + m
            if final_video_packets[final_idx] != span["packets"][m]:
                return "UNKNOWN", (
                    f"Execution path indeterminate: segment {seg_idx} interior frame #{m} size mismatch at final frame #{final_idx} "
                    f"(final={final_video_packets[final_idx]}B, segment={span['packets'][m]}B). Excluded from adaptive method claims."
                )
            if final_hashes[final_idx] != span["hashes"][m]:
                return "UNKNOWN", (
                    f"Execution path indeterminate: segment {seg_idx} interior frame #{m} bitstream payload hash mismatch at final frame #{final_idx}. "
                    f"Excluded from adaptive method claims."
                )

    # Step 3: Grounded structural boundary packet and timestamp consistency verification
    max_allowed_jitter = 0.5 * nominal_interval
    boundary_diagnostics: List[str] = []
    for span in segment_spans:
        if span["seg_idx"] == 0:
            continue
        b_idx = span["start_offset"]
        seg_idx = span["seg_idx"]
        seg_path = span["seg_path"]
        final_sz = final_video_packets[b_idx]
        seg_sz = span["packets"][0]

        # Probe payload data for segment packet 0; payload, PTS, and keyframe flag for boundary packet
        seg_payload, _, _ = probe_packet_data_pts_flags(seg_path, "v", 0, ffprobe_bin=ffprobe_bin)
        final_payload, final_pts, final_is_key = probe_packet_data_pts_flags(final_output_path, "v", b_idx, ffprobe_bin=ffprobe_bin)
        _, prev_final_pts, _ = probe_packet_data_pts_flags(final_output_path, "v", b_idx - 1, ffprobe_bin=ffprobe_bin)

        if seg_payload is None or final_payload is None:
            return "UNKNOWN", (
                f"Execution path indeterminate: raw boundary packet data unavailable or malformed for seg{seg_idx}@frame#{b_idx}; "
                f"structural verification cannot be completed. Excluded from adaptive method claims."
            )

        if len(seg_payload) != seg_sz or len(final_payload) != final_sz:
            return "UNKNOWN", (
                f"Execution path indeterminate: payload byte length mismatch with probed packet size at seg{seg_idx}@frame#{b_idx} "
                f"(seg: {len(seg_payload)} vs {seg_sz}B; final: {len(final_payload)} vs {final_sz}B). "
                f"Excluded from adaptive method claims."
            )

        # Timestamp consistency check: PTS values must be present and finite
        if final_pts is None or prev_final_pts is None or not math.isfinite(final_pts) or not math.isfinite(prev_final_pts):
            return "UNKNOWN", (
                f"Execution path indeterminate: boundary frame #{b_idx} or preceding frame presentation timestamp "
                f"is missing or non-finite. Excluded from adaptive method claims."
            )

        # Timestamp progression check: regression must not exceed half a nominal frame interval
        if final_pts < prev_final_pts - max_allowed_jitter:
            return "UNKNOWN", (
                f"Execution path indeterminate: presentation timestamp regressed across boundary seg{seg_idx}@frame#{b_idx} "
                f"(prev={prev_final_pts:.6f}s, curr={final_pts:.6f}s, jitter_threshold={max_allowed_jitter:.6f}s). "
                f"Excluded from adaptive method claims."
            )

        # Keyframe flag check: boundary packet must be confirmed as a keyframe in packet metadata
        if not final_is_key:
            return "UNKNOWN", (
                f"Execution path indeterminate: boundary frame #{b_idx} is not flagged as a keyframe in packet metadata. "
                f"Excluded from adaptive method claims."
            )

        # Case A: Exact bit-for-bit match at boundary
        if final_sz == seg_sz and final_hashes[b_idx] == span["hashes"][0]:
            boundary_diagnostics.append(f"seg{seg_idx}@frame#{b_idx}: verbatim match ({seg_sz}B)")
            continue

        # Case B: Suffix matching and NAL extradata structure check
        if not final_payload.endswith(seg_payload):
            return "UNKNOWN", (
                f"Execution path indeterminate: boundary frame #{b_idx} does not contain segment {seg_idx} "
                f"keyframe payload as suffix (possible re-encode). Excluded from adaptive method claims."
            )

        prefix = final_payload[:-len(seg_payload)]
        is_consistent_prefix, prefix_msg = validate_h264_extradata_prefix(prefix)
        if not is_consistent_prefix:
            return "UNKNOWN", (
                f"Execution path indeterminate: boundary frame #{b_idx} prepended bytes fail extradata validation: "
                f"{prefix_msg}. Excluded from adaptive method claims."
            )

        boundary_diagnostics.append(f"seg{seg_idx}@frame#{b_idx}: {prefix_msg}")

    num_interior = total_expected_packets - len(boundary_indices)
    if boundary_indices:
        details = (
            f"{num_interior} interior frames match verbatim in size and compressed payload hash; "
            f"{len(boundary_indices)} transition boundary frame(s) exhibit supporting structural evidence "
            f"consistent with in-band parameter sets: {'; '.join(boundary_diagnostics)}"
        )
    else:
        details = (
            f"all {total_expected_packets} frames match verbatim in size and compressed payload hash "
            f"across single segment span (no transition boundaries)"
        )

    return "ADAPTIVE_CONCAT", (
        f"Consistent with adaptive per-segment concatenation: {total_expected_packets} video packets across "
        f"{len(segment_spans)} segment span(s) verified ({details}; operational verification heuristic)."
    )


def ensure_csv_initialized(csv_path: str):
    """Safely initializes the results CSV with the expected header schema."""
    if not os.path.exists(csv_path) or os.path.getsize(csv_path) == 0:
        os.makedirs(os.path.dirname(os.path.abspath(csv_path)), exist_ok=True)
        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(JASPER_COMPARISON_CSV_HEADER)


def append_csv_row(csv_path: str, row_dict: Dict[str, Any]):
    """Appends a single structured record to the results CSV."""
    ensure_csv_initialized(csv_path)
    with open(csv_path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=JASPER_COMPARISON_CSV_HEADER)
        writer.writerow(row_dict)


def execute_fixed_crf_run(
    input_video: str,
    crf: int,
    session_id: str,
    content_category: str,
    out_dir: str,
    session_artifacts_dir: str,
    orig_meta: Dict[str, Any],
    cadence: Dict[str, Any],
    ref_timestamps: List[float],
    ffmpeg_bin: str = "ffmpeg",
    ffprobe_bin: str = "ffprobe"
) -> Dict[str, Any]:
    """
    Executes a single Fixed-CRF baseline encode with matching AAC 128k audio.
    Applies the identical correspondence validation policy as JASPER runs:
    decodes rawvideo, checks byte counts, performs independent seeks at checkpoints,
    and computes full-duration rawvideo PSNR/SSIM inside an attempt-isolated temp directory.
    """
    start_time = time.time()
    video_filename = os.path.basename(input_video)
    # Collision-proof naming with attempt ID
    final_artifact_name = f"{Path(video_filename).stem}_fixed_crf{crf}_{session_id[-8:]}.mp4"
    final_output_path = os.path.join(session_artifacts_dir, final_artifact_name)

    attempt_temp_dir = tempfile.mkdtemp(prefix=f".tmp_attempt_crf{crf}_{session_id[:8]}_", dir=out_dir)
    temp_output_path = os.path.join(attempt_temp_dir, f"encode_crf{crf}.mp4")

    try:
        cmd = [
            ffmpeg_bin, "-n",
            "-i", input_video,
            "-c:v", "libx264",
            "-crf", str(crf),
            "-preset", "faster",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-b:a", "128k",
            "-movflags", "+faststart",
            temp_output_path
        ]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
        encode_time = round(time.time() - start_time, 3)

        if res.returncode != 0:
            raise RuntimeError(f"FFmpeg Fixed-CRF encode failed: {res.stderr.strip()[-300:]}")

        if not os.path.exists(temp_output_path) or os.path.getsize(temp_output_path) == 0:
            raise RuntimeError("Fixed-CRF encode finished with code 0 but output file is missing or 0 bytes.")

        atomic_publish_no_clobber(temp_output_path, final_output_path)

        # Parse exact packet-level stream accounting
        stream_info = parse_video_stream_info(final_output_path, ffprobe_bin=ffprobe_bin)
        comp_size = stream_info["container_size_bytes"]
        orig_size = orig_meta.get("size_bytes", os.path.getsize(input_video))
        reduction_pct = round(((orig_size - comp_size) / orig_size) * 100.0, 2) if orig_size > 0 else 0.0

        # Step 1: Timeline & Cadence Compatibility Gate
        comp_ts, _ = extract_decoded_frame_timestamps_json(final_output_path, ffprobe_bin=ffprobe_bin)
        timeline_result = validate_timeline_compatibility(ref_timestamps, comp_ts, cadence["nominal_interval"])

        if not timeline_result.is_valid:
            return {
                "session_id": session_id,
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                "video_path": os.path.abspath(input_video),
                "video_filename": video_filename,
                "content_category": content_category,
                "pipeline": "fixed_crf",
                "crf": crf,
                "requested_budget_bytes": None,  # Not applicable to Fixed-CRF
                "actual_container_size_bytes": comp_size,
                "actual_video_stream_bytes": stream_info["video_stream_bytes"],
                "actual_audio_stream_bytes": stream_info["audio_stream_bytes"],
                "container_overhead_bytes": stream_info["container_overhead_bytes"],
                "is_video_bytes_exact": stream_info["is_video_bytes_exact"],
                "container_bitrate_kbps": stream_info["container_bitrate_kbps"],
                "video_stream_bitrate_kbps": stream_info["video_stream_bitrate_kbps"],
                "budget_compliance_ratio": None,
                "size_reduction_pct": reduction_pct,
                "evaluated_frames": len(comp_ts),
                "execution_path": "FIXED_CRF",
                "frame_correspondence_verified": False,
                "psnr_avg_db": None,
                "psnr_y_db": None,
                "psnr_u_db": None,
                "psnr_v_db": None,
                "ssim_all": None,
                "ssim_y": None,
                "ssim_u": None,
                "ssim_v": None,
                "encode_time_sec": encode_time,
                "analysis_time_sec": 0.0,
                "optimization_time_sec": 0.0,
                "total_pipeline_time_sec": encode_time,
                "status": "INVALID_TIMELINE",
                "error_message": timeline_result.message,
                "timeline_audit": timeline_result.audit
            }

        # Step 2: Consistent Rawvideo Correspondence Verification Gate
        total_frames = len(ref_timestamps)
        ref_raw_path = os.path.join(attempt_temp_dir, "ref_raw.yuv")
        comp_raw_path = os.path.join(attempt_temp_dir, "comp_raw.yuv")

        subprocess.run([
            ffmpeg_bin, "-y", "-i", input_video,
            "-pix_fmt", "yuv420p", "-fps_mode:v", "passthrough",
            "-f", "rawvideo", ref_raw_path
        ], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)

        subprocess.run([
            ffmpeg_bin, "-y", "-i", final_output_path,
            "-pix_fmt", "yuv420p", "-fps_mode:v", "passthrough",
            "-f", "rawvideo", comp_raw_path
        ], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)

        # Checkpoints at 10%, 25%, 50%, 75%, 90%
        checkpoint_frames = [
            max(1, int(total_frames * p))
            for p in [0.10, 0.25, 0.50, 0.75, 0.90]
            if 1 < int(total_frames * p) < total_frames - 2
        ]

        correspondence_ok, corr_rationale = verify_frame_correspondence(
            ref_raw_path=ref_raw_path,
            comp_raw_path=comp_raw_path,
            width=orig_meta["width"],
            height=orig_meta["height"],
            total_frames=total_frames,
            check_frames=checkpoint_frames
        )

        if not correspondence_ok:
            return {
                "session_id": session_id,
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                "video_path": os.path.abspath(input_video),
                "video_filename": video_filename,
                "content_category": content_category,
                "pipeline": "fixed_crf",
                "crf": crf,
                "requested_budget_bytes": None,
                "actual_container_size_bytes": comp_size,
                "actual_video_stream_bytes": stream_info["video_stream_bytes"],
                "actual_audio_stream_bytes": stream_info["audio_stream_bytes"],
                "container_overhead_bytes": stream_info["container_overhead_bytes"],
                "is_video_bytes_exact": stream_info["is_video_bytes_exact"],
                "container_bitrate_kbps": stream_info["container_bitrate_kbps"],
                "video_stream_bitrate_kbps": stream_info["video_stream_bitrate_kbps"],
                "budget_compliance_ratio": None,
                "size_reduction_pct": reduction_pct,
                "evaluated_frames": total_frames,
                "execution_path": "FIXED_CRF",
                "frame_correspondence_verified": False,
                "psnr_avg_db": None,
                "psnr_y_db": None,
                "psnr_u_db": None,
                "psnr_v_db": None,
                "ssim_all": None,
                "ssim_y": None,
                "ssim_u": None,
                "ssim_v": None,
                "encode_time_sec": encode_time,
                "analysis_time_sec": 0.0,
                "optimization_time_sec": 0.0,
                "total_pipeline_time_sec": encode_time,
                "status": "INVALID_ALIGNMENT",
                "error_message": f"Fixed-CRF run rejected: {corr_rationale}",
                "artifact_path": final_output_path
            }

        # Step 3: Correspondence Verified: Compute Full-Duration 100% PSNR and SSIM
        metrics = compute_full_metrics(
            original_path=input_video,
            compressed_path=final_output_path,
            orig_meta=orig_meta,
            ffmpeg_bin=ffmpeg_bin,
            ffprobe_bin=ffprobe_bin,
            temp_dir=attempt_temp_dir
        )

        if not metrics["success"]:
            raise RuntimeError(f"Full-duration metric computation failed: {metrics.get('error')}")

        return {
            "session_id": session_id,
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "video_path": os.path.abspath(input_video),
            "video_filename": video_filename,
            "content_category": content_category,
            "pipeline": "fixed_crf",
            "crf": crf,
            "requested_budget_bytes": None,  # Not applicable to Fixed-CRF
            "actual_container_size_bytes": comp_size,
            "actual_video_stream_bytes": stream_info["video_stream_bytes"],
            "actual_audio_stream_bytes": stream_info["audio_stream_bytes"],
            "container_overhead_bytes": stream_info["container_overhead_bytes"],
            "is_video_bytes_exact": stream_info["is_video_bytes_exact"],
            "container_bitrate_kbps": stream_info["container_bitrate_kbps"],
            "video_stream_bitrate_kbps": stream_info["video_stream_bitrate_kbps"],
            "budget_compliance_ratio": None,
            "size_reduction_pct": reduction_pct,
            "evaluated_frames": metrics["evaluated_frames"],
            "execution_path": "FIXED_CRF",
            "frame_correspondence_verified": True,
            "psnr_avg_db": metrics["psnr_avg"],
            "psnr_y_db": metrics["psnr_y"],
            "psnr_u_db": metrics["psnr_u"],
            "psnr_v_db": metrics["psnr_v"],
            "ssim_all": metrics["ssim_all"],
            "ssim_y": metrics["ssim_y"],
            "ssim_u": metrics["ssim_u"],
            "ssim_v": metrics["ssim_v"],
            "encode_time_sec": encode_time,
            "analysis_time_sec": 0.0,
            "optimization_time_sec": 0.0,
            "total_pipeline_time_sec": encode_time,
            "status": "SUCCESS",
            "error_message": "",
            "timeline_audit": metrics.get("timeline_audit"),
            "artifact_path": final_output_path
        }

    finally:
        # Strict scoped cleanup: removes only this attempt's own directory
        if attempt_temp_dir and os.path.exists(attempt_temp_dir):
            try:
                shutil.rmtree(attempt_temp_dir, ignore_errors=True)
            except OSError:
                pass


def execute_jasper_attempt_run(
    input_video: str,
    budget_bytes: int,
    token_budget: int,
    lambda_tradeoff: float,
    quality_floor_crf: int,
    session_id: str,
    content_category: str,
    out_dir: str,
    session_artifacts_dir: str,
    orig_meta: Dict[str, Any],
    cadence: Dict[str, Any],
    ref_timestamps: List[float],
    attempt_idx: int,
    ffmpeg_bin: str = "ffmpeg",
    ffprobe_bin: str = "ffprobe"
) -> Dict[str, Any]:
    """
    Executes a single JASPER adaptive compression run by calling production modules.
    Applies independent rawvideo seeks, defensible path detection, exact packet accounting,
    and scoped attempt cleanup.
    """
    total_start = time.time()
    video_filename = os.path.basename(input_video)
    # Collision-proof naming: exact integer byte count + attempt index + session ID slice
    final_artifact_name = f"{Path(video_filename).stem}_jasper_b{budget_bytes}bytes_idx{attempt_idx}_{session_id[-8:]}.mp4"
    final_output_path = os.path.join(session_artifacts_dir, final_artifact_name)

    attempt_temp_dir = tempfile.mkdtemp(prefix=f".tmp_attempt_jasper_b{budget_bytes}_{session_id[:8]}_", dir=out_dir)
    keyframes_dir = os.path.join(attempt_temp_dir, "keyframes")
    jasper_encode_out_dir = os.path.join(attempt_temp_dir, "jasper_out")
    os.makedirs(keyframes_dir, exist_ok=True)
    os.makedirs(jasper_encode_out_dir, exist_ok=True)

    try:
        # 1. Module 2: Video Analysis
        t_a0 = time.time()
        file_size = orig_meta.get("size_bytes", os.path.getsize(input_video))
        duration = orig_meta.get("duration", 10.0)

        analysis = asyncio.run(
            analyze_video_jasper(
                job_id=session_id,
                filepath=input_video,
                total_bytes=file_size,
                duration=duration,
                output_dir=keyframes_dir
            )
        )
        analysis_time = round(time.time() - t_a0, 3)

        # 2. Module 3: Optimization Solver
        t_o0 = time.time()
        optimizer = JasperOptimizer(
            q_floor=quality_floor_crf,
            lambda_tradeoff=lambda_tradeoff
        )
        opt_result = optimizer.optimize(
            segments=analysis["segment_candidates"],
            B_v=budget_bytes,
            B_t=token_budget
        )
        optimization_time = round(time.time() - t_o0, 3)

        allocations = opt_result["allocations"]
        raw_segments = analysis["segments"]
        for alloc in allocations:
            match = next((s for s in raw_segments if s["segment_id"] == alloc["segment_id"]), None)
            if match:
                alloc["start_time"] = match["start_time"]
                alloc["end_time"] = match["end_time"]
                alloc["duration"] = match["duration"]
                alloc["title"] = match.get("title", "")
                alloc["summary"] = match.get("summary", "")
                alloc["keyframe_path"] = match.get("keyframe_path", "")

        # 3. Module 4: Adaptive Compression
        t_e0 = time.time()
        comp_result = asyncio.run(
            compress_video_jasper(
                job_id=session_id,
                input_file=input_video,
                allocations=allocations,
                output_dir=jasper_encode_out_dir,
                budget_v_bytes=budget_bytes,
                quality_floor_crf=quality_floor_crf
            )
        )
        encode_time = round(time.time() - t_e0, 3)
        total_pipeline_time = round(time.time() - total_start, 3)

        jasper_raw_output = comp_result.get("compressed_filepath", "")
        if not jasper_raw_output or not os.path.exists(jasper_raw_output) or os.path.getsize(jasper_raw_output) == 0:
            raise RuntimeError(f"JASPER compression produced missing or empty output artifact: '{jasper_raw_output}'")

        atomic_publish_no_clobber(jasper_raw_output, final_output_path)

        # 4. Defensible Execution Path Auditing via Strict Packet & Hash Verification
        jasper_segments_dir = os.path.join(jasper_encode_out_dir, "jasper_temp_segments")
        execution_path, path_rationale = detect_jasper_execution_path(
            temp_segments_dir=jasper_segments_dir,
            allocations=allocations,
            final_output_path=final_output_path,
            nominal_interval=cadence.get("nominal_interval", 1.0 / 30.0),
            ffmpeg_bin=ffmpeg_bin,
            ffprobe_bin=ffprobe_bin
        )

        # 5. Extract Exact Packet Accounting
        stream_info = parse_video_stream_info(final_output_path, ffprobe_bin=ffprobe_bin)
        comp_size = stream_info["container_size_bytes"]
        reduction_pct = round(((file_size - comp_size) / file_size) * 100.0, 2) if file_size > 0 else 0.0
        compliance_ratio = round(comp_size / budget_bytes, 4) if budget_bytes > 0 else 0.0

        # If execution path is not verified as ADAPTIVE_CONCAT, exclude from adaptive claims
        if execution_path != "ADAPTIVE_CONCAT":
            return {
                "session_id": session_id,
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                "video_path": os.path.abspath(input_video),
                "video_filename": video_filename,
                "content_category": content_category,
                "pipeline": "jasper_adaptive",
                "crf": None,
                "requested_budget_bytes": budget_bytes,
                "actual_container_size_bytes": comp_size,
                "actual_video_stream_bytes": stream_info["video_stream_bytes"],
                "actual_audio_stream_bytes": stream_info["audio_stream_bytes"],
                "container_overhead_bytes": stream_info["container_overhead_bytes"],
                "is_video_bytes_exact": stream_info["is_video_bytes_exact"],
                "container_bitrate_kbps": stream_info["container_bitrate_kbps"],
                "video_stream_bitrate_kbps": stream_info["video_stream_bitrate_kbps"],
                "budget_compliance_ratio": compliance_ratio,
                "size_reduction_pct": reduction_pct,
                "evaluated_frames": len(ref_timestamps),
                "execution_path": execution_path,
                "frame_correspondence_verified": False,
                "psnr_avg_db": None,
                "psnr_y_db": None,
                "psnr_u_db": None,
                "psnr_v_db": None,
                "ssim_all": None,
                "ssim_y": None,
                "ssim_u": None,
                "ssim_v": None,
                "encode_time_sec": encode_time,
                "analysis_time_sec": analysis_time,
                "optimization_time_sec": optimization_time,
                "total_pipeline_time_sec": total_pipeline_time,
                "status": "EXCLUDED_EXECUTION_PATH",
                "error_message": path_rationale,
                "segment_allocations": allocations,
                "artifact_path": final_output_path
            }

        # Step 1: Timeline & Cadence Compatibility Gate
        comp_ts, _ = extract_decoded_frame_timestamps_json(final_output_path, ffprobe_bin=ffprobe_bin)
        timeline_result = validate_timeline_compatibility(ref_timestamps, comp_ts, cadence["nominal_interval"])

        if not timeline_result.is_valid:
            return {
                "session_id": session_id,
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                "video_path": os.path.abspath(input_video),
                "video_filename": video_filename,
                "content_category": content_category,
                "pipeline": "jasper_adaptive",
                "crf": None,
                "requested_budget_bytes": budget_bytes,
                "actual_container_size_bytes": comp_size,
                "actual_video_stream_bytes": stream_info["video_stream_bytes"],
                "actual_audio_stream_bytes": stream_info["audio_stream_bytes"],
                "container_overhead_bytes": stream_info["container_overhead_bytes"],
                "is_video_bytes_exact": stream_info["is_video_bytes_exact"],
                "container_bitrate_kbps": stream_info["container_bitrate_kbps"],
                "video_stream_bitrate_kbps": stream_info["video_stream_bitrate_kbps"],
                "budget_compliance_ratio": compliance_ratio,
                "size_reduction_pct": reduction_pct,
                "evaluated_frames": len(comp_ts),
                "execution_path": execution_path,
                "frame_correspondence_verified": False,
                "psnr_avg_db": None,
                "psnr_y_db": None,
                "psnr_u_db": None,
                "psnr_v_db": None,
                "ssim_all": None,
                "ssim_y": None,
                "ssim_u": None,
                "ssim_v": None,
                "encode_time_sec": encode_time,
                "analysis_time_sec": analysis_time,
                "optimization_time_sec": optimization_time,
                "total_pipeline_time_sec": total_pipeline_time,
                "status": "INVALID_TIMELINE",
                "error_message": timeline_result.message,
                "timeline_audit": timeline_result.audit,
                "segment_allocations": allocations,
                "artifact_path": final_output_path
            }

        # Step 2: Determine Segment Cut Boundary Frame Indices from Reference Timestamps
        total_frames = len(ref_timestamps)
        check_frames: List[int] = []
        for a in allocations[:-1]:
            end_t = float(a.get("end_time", 0.0))
            b_idx = next((i for i, t in enumerate(ref_timestamps) if t >= end_t), None)
            if b_idx is not None and b_idx not in check_frames:
                check_frames.append(b_idx)

        # Also add standard checkpoints across video
        for p in [0.10, 0.25, 0.50, 0.75, 0.90]:
            cp = max(1, int(total_frames * p))
            if 1 < cp < total_frames - 2 and cp not in check_frames:
                check_frames.append(cp)

        # Decode reference and compressed to temporary rawvideo for correspondence verification
        ref_raw_path = os.path.join(attempt_temp_dir, "ref_raw.yuv")
        comp_raw_path = os.path.join(attempt_temp_dir, "comp_raw.yuv")

        subprocess.run([
            ffmpeg_bin, "-y", "-i", input_video,
            "-pix_fmt", "yuv420p", "-fps_mode:v", "passthrough",
            "-f", "rawvideo", ref_raw_path
        ], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)

        subprocess.run([
            ffmpeg_bin, "-y", "-i", final_output_path,
            "-pix_fmt", "yuv420p", "-fps_mode:v", "passthrough",
            "-f", "rawvideo", comp_raw_path
        ], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)

        # Verify correspondence using independent frame seeks
        correspondence_ok, corr_rationale = verify_frame_correspondence(
            ref_raw_path=ref_raw_path,
            comp_raw_path=comp_raw_path,
            width=orig_meta["width"],
            height=orig_meta["height"],
            total_frames=total_frames,
            check_frames=check_frames
        )

        if not correspondence_ok:
            # Report quality metrics as None if correspondence cannot be established
            return {
                "session_id": session_id,
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                "video_path": os.path.abspath(input_video),
                "video_filename": video_filename,
                "content_category": content_category,
                "pipeline": "jasper_adaptive",
                "crf": None,
                "requested_budget_bytes": budget_bytes,
                "actual_container_size_bytes": comp_size,
                "actual_video_stream_bytes": stream_info["video_stream_bytes"],
                "actual_audio_stream_bytes": stream_info["audio_stream_bytes"],
                "container_overhead_bytes": stream_info["container_overhead_bytes"],
                "is_video_bytes_exact": stream_info["is_video_bytes_exact"],
                "container_bitrate_kbps": stream_info["container_bitrate_kbps"],
                "video_stream_bitrate_kbps": stream_info["video_stream_bitrate_kbps"],
                "budget_compliance_ratio": compliance_ratio,
                "size_reduction_pct": reduction_pct,
                "evaluated_frames": total_frames,
                "execution_path": execution_path,
                "frame_correspondence_verified": False,
                "psnr_avg_db": None,
                "psnr_y_db": None,
                "psnr_u_db": None,
                "psnr_v_db": None,
                "ssim_all": None,
                "ssim_y": None,
                "ssim_u": None,
                "ssim_v": None,
                "encode_time_sec": encode_time,
                "analysis_time_sec": analysis_time,
                "optimization_time_sec": optimization_time,
                "total_pipeline_time_sec": total_pipeline_time,
                "status": "INVALID_ALIGNMENT",
                "error_message": f"Run rejected: {corr_rationale}",
                "segment_allocations": allocations,
                "artifact_path": final_output_path
            }

        # Step 3: Correspondence Verified: Compute Full-Duration 100% PSNR and SSIM
        metrics = compute_full_metrics(
            original_path=input_video,
            compressed_path=final_output_path,
            orig_meta=orig_meta,
            ffmpeg_bin=ffmpeg_bin,
            ffprobe_bin=ffprobe_bin,
            temp_dir=attempt_temp_dir
        )

        if not metrics["success"]:
            raise RuntimeError(f"Full-duration metric computation failed: {metrics.get('error')}")

        return {
            "session_id": session_id,
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "video_path": os.path.abspath(input_video),
            "video_filename": video_filename,
            "content_category": content_category,
            "pipeline": "jasper_adaptive",
            "crf": None,
            "requested_budget_bytes": budget_bytes,
            "actual_container_size_bytes": comp_size,
            "actual_video_stream_bytes": stream_info["video_stream_bytes"],
            "actual_audio_stream_bytes": stream_info["audio_stream_bytes"],
            "container_overhead_bytes": stream_info["container_overhead_bytes"],
            "is_video_bytes_exact": stream_info["is_video_bytes_exact"],
            "container_bitrate_kbps": stream_info["container_bitrate_kbps"],
            "video_stream_bitrate_kbps": stream_info["video_stream_bitrate_kbps"],
            "budget_compliance_ratio": compliance_ratio,
            "size_reduction_pct": reduction_pct,
            "evaluated_frames": metrics["evaluated_frames"],
            "execution_path": execution_path,
            "frame_correspondence_verified": True,
            "psnr_avg_db": metrics["psnr_avg"],
            "psnr_y_db": metrics["psnr_y"],
            "psnr_u_db": metrics["psnr_u"],
            "psnr_v_db": metrics["psnr_v"],
            "ssim_all": metrics["ssim_all"],
            "ssim_y": metrics["ssim_y"],
            "ssim_u": metrics["ssim_u"],
            "ssim_v": metrics["ssim_v"],
            "encode_time_sec": encode_time,
            "analysis_time_sec": analysis_time,
            "optimization_time_sec": optimization_time,
            "total_pipeline_time_sec": total_pipeline_time,
            "status": "SUCCESS",
            "error_message": "",
            "segment_allocations": allocations,
            "timeline_audit": metrics.get("timeline_audit"),
            "artifact_path": final_output_path
        }

    finally:
        # Strict scoped cleanup: removes only this attempt's own directory
        if attempt_temp_dir and os.path.exists(attempt_temp_dir):
            try:
                shutil.rmtree(attempt_temp_dir, ignore_errors=True)
            except OSError:
                pass


def run_benchmark_for_clip(
    clip_path: str,
    category: str,
    out_dir: str,
    crf_list: List[int],
    budget_factors: List[float],
    token_budget: int = 800,
    lambda_tradeoff: float = 1.0,
    quality_floor_crf: int = 34,
    ffmpeg_bin: str = "ffmpeg",
    ffprobe_bin: str = "ffprobe"
) -> List[Dict[str, Any]]:
    """
    Executes the complete Fixed-CRF vs JASPER benchmark suite on a single video clip.
    Records clear failure status and error messages in CSV and reproducibility manifest
    if exceptions occur at any stage, preventing false completion claims.
    """
    abs_input = os.path.abspath(clip_path)
    session_id = f"session_jasper_{time.strftime('%Y%m%d_%H%M%S')}_{int(time.time() * 1000) % 1000:03d}_{uuid.uuid4().hex[:8]}"
    session_artifacts_dir = os.path.join(out_dir, session_id)
    os.makedirs(session_artifacts_dir, exist_ok=True)
    csv_path = os.path.join(out_dir, "jasper_comparison_results.csv")
    manifest_path = os.path.join(out_dir, "reproducibility_manifest.json")
    env = get_system_environment(ffmpeg_bin, ffprobe_bin)

    results: List[Dict[str, Any]] = []

    try:
        if not os.path.exists(abs_input):
            raise FileNotFoundError(f"Input video clip not found: '{abs_input}'")

        print("\n" + "=" * 70)
        print(f"BENCHMARKING CLIP: {os.path.basename(abs_input)} [{category.upper()}]")
        print("=" * 70)

        # 1. Probe input video & arbitrate cadence
        try:
            meta = probe_video(abs_input, ffprobe_bin=ffprobe_bin)
            ts_list, s_info = extract_decoded_frame_timestamps_json(abs_input, ffprobe_bin=ffprobe_bin)
            cadence = arbitrate_nominal_frame_rate(ts_list, meta.get("r_frame_rate", ""), meta.get("avg_frame_rate", ""), s_info.get("time_base"))
            print(f"Resolution : {meta['width']}x{meta['height']} | Frames: {len(ts_list)} | Cadence: {cadence['fps_str']}")
        except Exception as setup_err:
            err_msg = f"Setup/probe failure: {setup_err}"
            print(f"\n[ERROR] {err_msg}")
            fail_row = {
                "session_id": session_id,
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                "video_path": abs_input,
                "video_filename": os.path.basename(abs_input),
                "content_category": category,
                "pipeline": "setup",
                "crf": None,
                "requested_budget_bytes": None,
                "actual_container_size_bytes": 0,
                "actual_video_stream_bytes": None,
                "actual_audio_stream_bytes": None,
                "container_overhead_bytes": None,
                "is_video_bytes_exact": False,
                "container_bitrate_kbps": 0.0,
                "video_stream_bitrate_kbps": None,
                "budget_compliance_ratio": None,
                "size_reduction_pct": 0.0,
                "evaluated_frames": 0,
                "execution_path": "FAILED",
                "frame_correspondence_verified": False,
                "psnr_avg_db": None,
                "psnr_y_db": None,
                "psnr_u_db": None,
                "psnr_v_db": None,
                "ssim_all": None,
                "ssim_y": None,
                "ssim_u": None,
                "ssim_v": None,
                "encode_time_sec": 0.0,
                "analysis_time_sec": 0.0,
                "optimization_time_sec": 0.0,
                "total_pipeline_time_sec": 0.0,
                "status": "FAILED",
                "error_message": err_msg
            }
            results.append(fail_row)
            append_csv_row(csv_path, {k: fail_row.get(k) for k in JASPER_COMPARISON_CSV_HEADER})

            session_manifest_entry = {
                "session_id": session_id,
                "session_type": "jasper_comparison",
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                "video_path": abs_input,
                "video_filename": os.path.basename(abs_input),
                "content_category": category,
                "evaluated_frames": 0,
                "cadence": None,
                "fixed_crf_runs": [],
                "jasper_runs": [],
                "status": "FAILED",
                "error_message": err_msg
            }
            save_reproducibility_manifest(manifest_path, session_manifest_entry, env)
            return results

        # 2. Execute Fixed-CRF Sweep
        fixed_crf_sizes: Dict[int, int] = {}
        for crf in crf_list:
            print(f"\n---> Running Fixed-CRF {crf}...")
            try:
                res = execute_fixed_crf_run(
                    input_video=abs_input,
                    crf=crf,
                    session_id=session_id,
                    content_category=category,
                    out_dir=out_dir,
                    session_artifacts_dir=session_artifacts_dir,
                    orig_meta=meta,
                    cadence=cadence,
                    ref_timestamps=ts_list,
                    ffmpeg_bin=ffmpeg_bin,
                    ffprobe_bin=ffprobe_bin
                )
            except Exception as e:
                res = {
                    "session_id": session_id,
                    "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "video_path": abs_input,
                    "video_filename": os.path.basename(abs_input),
                    "content_category": category,
                    "pipeline": "fixed_crf",
                    "crf": crf,
                    "requested_budget_bytes": None,
                    "actual_container_size_bytes": 0,
                    "actual_video_stream_bytes": None,
                    "actual_audio_stream_bytes": None,
                    "container_overhead_bytes": None,
                    "is_video_bytes_exact": False,
                    "container_bitrate_kbps": 0.0,
                    "video_stream_bitrate_kbps": None,
                    "budget_compliance_ratio": None,
                    "size_reduction_pct": 0.0,
                    "evaluated_frames": 0,
                    "execution_path": "FIXED_CRF",
                    "frame_correspondence_verified": False,
                    "psnr_avg_db": None,
                    "psnr_y_db": None,
                    "psnr_u_db": None,
                    "psnr_v_db": None,
                    "ssim_all": None,
                    "ssim_y": None,
                    "ssim_u": None,
                    "ssim_v": None,
                    "encode_time_sec": 0.0,
                    "analysis_time_sec": 0.0,
                    "optimization_time_sec": 0.0,
                    "total_pipeline_time_sec": 0.0,
                    "status": "FAILED",
                    "error_message": str(e)
                }

            results.append(res)
            append_csv_row(csv_path, {k: res.get(k) for k in JASPER_COMPARISON_CSV_HEADER})
            if res["status"] == "SUCCESS":
                fixed_crf_sizes[crf] = res["actual_container_size_bytes"]
                print(f"     Status: [{res['status']}] | Size: {res['actual_container_size_bytes'] / (1024*1024):.2f}MB | Video Bitrate: {res['video_stream_bitrate_kbps']} kbps (Exact: {res['is_video_bytes_exact']}) | PSNR: {res['psnr_avg_db']} dB | SSIM: {res['ssim_all']}")
            else:
                print(f"     Status: [{res['status']}] | Error: {res['error_message']}")

        # 3. Determine Adaptive Target Budgets based on measured Fixed-CRF baseline anchors
        successful_sizes = [v for k, v in fixed_crf_sizes.items() if v > 0]
        if successful_sizes:
            s_20 = fixed_crf_sizes.get(20, min(successful_sizes))
            s_26 = fixed_crf_sizes.get(26, int(s_20 * 0.65))
            s_34 = fixed_crf_sizes.get(34, max(successful_sizes))
        else:
            orig_bytes = meta.get("size_bytes", os.path.getsize(abs_input))
            s_20 = int(orig_bytes * 0.70)
            s_26 = int(orig_bytes * 0.45)
            s_34 = int(orig_bytes * 0.25)

        # Validate that all budget factors are finite, positive numbers
        for f in budget_factors:
            if not math.isfinite(f) or f <= 0:
                raise ValueError(
                    f"Invalid budget factor {f!r}: all budget factors must be finite, positive numbers (> 0)."
                )

        # Explicit baseline anchor mapping: supports 4 factors (full sweep) or 1 factor (pilot)
        if len(budget_factors) == 4:
            anchors = [s_20, s_26, s_26, s_34]
        elif len(budget_factors) == 1:
            anchors = [s_26]
        else:
            raise ValueError(
                f"Unsupported number of budget factors ({len(budget_factors)} provided: {budget_factors}). "
                f"Accepted factor counts are 1 (single pilot anchor mapped to CRF 26 baseline) or "
                f"4 (standard sweep mapped to [CRF 20, CRF 26, CRF 26, CRF 34] baseline anchors)."
            )

        target_budgets = [max(1024, int(anchor * factor)) for anchor, factor in zip(anchors, budget_factors)]

        # 4. Execute JASPER Adaptive Sweep
        for idx, b_bytes in enumerate(target_budgets):
            b_mb = round(b_bytes / (1024 * 1024), 2)
            print(f"\n---> Running JASPER Adaptive (Target Budget: {b_bytes} bytes / ~{b_mb} MB)...")
            try:
                res = execute_jasper_attempt_run(
                    input_video=abs_input,
                    budget_bytes=b_bytes,
                    token_budget=token_budget,
                    lambda_tradeoff=lambda_tradeoff,
                    quality_floor_crf=quality_floor_crf,
                    session_id=session_id,
                    content_category=category,
                    out_dir=out_dir,
                    session_artifacts_dir=session_artifacts_dir,
                    orig_meta=meta,
                    cadence=cadence,
                    ref_timestamps=ts_list,
                    attempt_idx=idx,
                    ffmpeg_bin=ffmpeg_bin,
                    ffprobe_bin=ffprobe_bin
                )
            except Exception as e:
                res = {
                    "session_id": session_id,
                    "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "video_path": abs_input,
                    "video_filename": os.path.basename(abs_input),
                    "content_category": category,
                    "pipeline": "jasper_adaptive",
                    "crf": None,
                    "requested_budget_bytes": b_bytes,
                    "actual_container_size_bytes": 0,
                    "actual_video_stream_bytes": None,
                    "actual_audio_stream_bytes": None,
                    "container_overhead_bytes": None,
                    "is_video_bytes_exact": False,
                    "container_bitrate_kbps": 0.0,
                    "video_stream_bitrate_kbps": None,
                    "budget_compliance_ratio": 0.0,
                    "size_reduction_pct": 0.0,
                    "evaluated_frames": 0,
                    "execution_path": "FAILED",
                    "frame_correspondence_verified": False,
                    "psnr_avg_db": None,
                    "psnr_y_db": None,
                    "psnr_u_db": None,
                    "psnr_v_db": None,
                    "ssim_all": None,
                    "ssim_y": None,
                    "ssim_u": None,
                    "ssim_v": None,
                    "encode_time_sec": 0.0,
                    "analysis_time_sec": 0.0,
                    "optimization_time_sec": 0.0,
                    "total_pipeline_time_sec": 0.0,
                    "status": "FAILED",
                    "error_message": str(e)
                }

            results.append(res)
            append_csv_row(csv_path, {k: res.get(k) for k in JASPER_COMPARISON_CSV_HEADER})
            if res["status"] == "SUCCESS":
                print(f"     Status: [{res['status']}] ({res['execution_path']}) | Size: {res['actual_container_size_bytes'] / (1024*1024):.2f}MB (Requested: ~{b_mb}MB, Ratio: {res['budget_compliance_ratio']}) | Video Bitrate: {res['video_stream_bitrate_kbps']} kbps (Exact: {res['is_video_bytes_exact']}) | PSNR: {res['psnr_avg_db']} dB | SSIM: {res['ssim_all']}")
            else:
                print(f"     Status: [{res['status']}] ({res.get('execution_path')}) | Error: {res['error_message']}")

        # 5. Persist Session to Manifest with rigorous status determination
        total_runs = len(results)
        success_runs = sum(1 for r in results if r.get("status") == "SUCCESS")
        failed_runs = sum(1 for r in results if r.get("status") in ("FAILED", "INVALID_TIMELINE", "INVALID_ALIGNMENT", "EXCLUDED_EXECUTION_PATH"))

        if total_runs > 0 and success_runs == total_runs:
            session_status = "COMPLETED"
        elif success_runs > 0 and failed_runs > 0:
            session_status = "PARTIAL_FAILURE"
        else:
            session_status = "FAILED"

        # Collect failure messages across runs
        collected_errors = [
            f"[{r.get('pipeline')}{':crf' + str(r.get('crf')) if r.get('crf') is not None else ''}]: {r.get('status')} - {r.get('error_message')}"
            for r in results if r.get("status") != "SUCCESS"
        ]

        session_manifest_entry = {
            "session_id": session_id,
            "session_type": "jasper_comparison",
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "video_path": abs_input,
            "video_filename": os.path.basename(abs_input),
            "content_category": category,
            "evaluated_frames": len(ts_list),
            "cadence": cadence,
            "fixed_crf_runs": [r for r in results if r["pipeline"] == "fixed_crf"],
            "jasper_runs": [r for r in results if r["pipeline"] == "jasper_adaptive"],
            "status": session_status,
            "errors": collected_errors if collected_errors else None
        }
        save_reproducibility_manifest(manifest_path, session_manifest_entry, env)

    except Exception as unhandled_err:
        err_msg = f"Unhandled exception escaping clip benchmark: {type(unhandled_err).__name__}: {unhandled_err}"
        print(f"\n[FATAL ERROR] {err_msg}")
        fail_row = {
            "session_id": session_id,
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "video_path": abs_input,
            "video_filename": os.path.basename(abs_input),
            "content_category": category,
            "pipeline": "benchmark_runner",
            "crf": None,
            "requested_budget_bytes": None,
            "actual_container_size_bytes": 0,
            "actual_video_stream_bytes": None,
            "actual_audio_stream_bytes": None,
            "container_overhead_bytes": None,
            "is_video_bytes_exact": False,
            "container_bitrate_kbps": 0.0,
            "video_stream_bitrate_kbps": None,
            "budget_compliance_ratio": None,
            "size_reduction_pct": 0.0,
            "evaluated_frames": 0,
            "execution_path": "FAILED",
            "frame_correspondence_verified": False,
            "psnr_avg_db": None,
            "psnr_y_db": None,
            "psnr_u_db": None,
            "psnr_v_db": None,
            "ssim_all": None,
            "ssim_y": None,
            "ssim_u": None,
            "ssim_v": None,
            "encode_time_sec": 0.0,
            "analysis_time_sec": 0.0,
            "optimization_time_sec": 0.0,
            "total_pipeline_time_sec": 0.0,
            "status": "FAILED",
            "error_message": err_msg
        }
        results.append(fail_row)
        append_csv_row(csv_path, {k: fail_row.get(k) for k in JASPER_COMPARISON_CSV_HEADER})

        session_manifest_entry = {
            "session_id": session_id,
            "session_type": "jasper_comparison",
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "video_path": abs_input,
            "video_filename": os.path.basename(abs_input),
            "content_category": category,
            "evaluated_frames": 0,
            "cadence": None,
            "fixed_crf_runs": [r for r in results if r.get("pipeline") == "fixed_crf"],
            "jasper_runs": [r for r in results if r.get("pipeline") == "jasper_adaptive"],
            "status": "FAILED",
            "error_message": err_msg
        }
        save_reproducibility_manifest(manifest_path, session_manifest_entry, env)
        raise

    return results


RESULTS_CSV_FIELDS: List[str] = [
    "video_relpath",
    "video_filename",
    "status",
    "exclude_reason",
    "width",
    "height",
    "fps",
    "duration_s",
    "has_audio",
    "method",
    "crf_or_summary",
    "note",
    "budget_ratio",
    "budget_bytes",
    "original_size_bytes",
    "size_bytes",
    "size_reduction_pct",
    "compression_ratio",
    "video_bitrate_kbps",
    "psnr_db",
    "psnr_capped",
    "ssim",
    "vmaf",
    "vmaf_model",
    "vmaf_subsample",
    "encode_time_sec_mean",
    "encode_time_sec_std",
    "repeats",
    "estimated_bytes",
    "measured_bytes",
    "estimate_error_pct",
    "budget_met",
    "execution_path",
    "path_verified",
    "frame_count_orig",
    "frame_count_comp",
    "frame_count_match",
    "pts_offset_sec",
    "pts_drift_sec",
    "fallback_used",
    "fallback_reason",
    "per_segment_crfs",
    "per_segment_tokens",
    "matched_fixed_method",
    "matched_fixed_crf",
    "matched_size_diff_pct",
    "delta_psnr_db",
    "delta_ssim",
    "delta_vmaf",
]

EXCLUDED_CSV_FIELDS: List[str] = [
    "video_relpath",
    "video_filename",
    "method",
    "budget_ratio",
    "budget_bytes",
    "exclude_reason",
    "timestamp_utc",
]

VIDEO_LIST_CSV_FIELDS: List[str] = [
    "video_relpath",
    "video_filename",
    "width",
    "height",
    "fps",
    "duration_s",
    "frame_count",
    "size_bytes",
    "has_audio",
]

SUMMARY_CSV_FIELDS: List[str] = [
    "summary_type",
    "method",
    "videos_evaluated",
    "runs_ok",
    "runs_excluded",
    "size_bytes_mean",
    "size_bytes_std",
    "psnr_db_mean",
    "psnr_db_std",
    "ssim_mean",
    "ssim_std",
    "vmaf_mean",
    "vmaf_std",
    "encode_time_sec_mean",
    "encode_time_sec_std",
    "budget_met_count",
    "jasper_wins_psnr",
    "jasper_ties_psnr",
    "jasper_loses_psnr",
    "jasper_wins_ssim",
    "jasper_ties_ssim",
    "jasper_loses_ssim",
    "jasper_wins_vmaf",
    "jasper_ties_vmaf",
    "jasper_loses_vmaf",
    "bd_psnr_db",
    "bd_vmaf",
    "bd_rate_psnr_pct",
    "notes",
]


def _repo_relpath(path: str) -> str:
    try:
        abs_p = os.path.abspath(path)
        rel = os.path.relpath(abs_p, str(PROJECT_ROOT))
        if not rel.startswith(".."):
            return rel.replace("\\", "/")
    except Exception:
        pass
    return os.path.basename(str(path))


def _sanitize_cmd_for_repo(parts: Union[List[str], str]) -> str:
    root_fwd = str(PROJECT_ROOT).replace("\\", "/")
    root_bk = str(PROJECT_ROOT).replace("/", "\\")
    if isinstance(parts, str):
        raw = parts
    else:
        raw = " ".join(str(p) for p in parts)
    cleaned = raw.replace(root_bk + "\\", "").replace(root_fwd + "/", "")
    cleaned = cleaned.replace(root_bk, ".").replace(root_fwd, ".")
    return cleaned.replace("\\", "/")


def _get_ram_gb() -> float:
    try:
        if os.name == "nt":
            import ctypes

            class _MemStat(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = _MemStat()
            stat.dwLength = ctypes.sizeof(_MemStat)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return round(stat.ullTotalPhys / (1024 ** 3), 2)
        elif os.path.exists("/proc/meminfo"):
            with open("/proc/meminfo", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("MemTotal:"):
                        kb = int(line.split()[1])
                        return round(kb / (1024 ** 2), 2)
    except Exception:
        pass
    return 0.0


def _mean_std(vals: List[float]) -> Tuple[float, float]:
    import statistics

    if not vals:
        return 0.0, 0.0
    m = sum(vals) / len(vals)
    s = statistics.stdev(vals) if len(vals) >= 2 else 0.0
    return round(m, 4), round(s, 4)


def _piecewise_bd_metrics(
    points_a: List[Tuple[float, float]],
    points_b: List[Tuple[float, float]],
) -> Tuple[float, float, str]:
    """
    Computes piecewise-linear log-rate BD-Quality (metric_A - metric_B) and
    BD-Rate % ((rate_A - rate_B)/rate_B * 100, negative = bitrate savings) over the
    overlapping range when >= 2 positive rate points exist for each curve.
    """
    pts_a = sorted([(math.log10(r), q) for r, q in points_a if r > 0 and math.isfinite(q)])
    pts_b = sorted([(math.log10(r), q) for r, q in points_b if r > 0 and math.isfinite(q)])
    if len(pts_a) < 2 or len(pts_b) < 2:
        return 0.0, 0.0, "insufficient_points"

    lo_r = max(pts_a[0][0], pts_b[0][0])
    hi_r = min(pts_a[-1][0], pts_b[-1][0])
    if hi_r <= lo_r + 1e-6:
        return 0.0, 0.0, "no_rate_overlap"

    def _interp_x(pts: List[Tuple[float, float]], x: float) -> float:
        for i in range(len(pts) - 1):
            x0, y0 = pts[i]
            x1, y1 = pts[i + 1]
            if x0 <= x <= x1:
                if abs(x1 - x0) <= 1e-12:
                    return 0.5 * (y0 + y1)
                return y0 + (y1 - y0) * ((x - x0) / (x1 - x0))
        return pts[-1][1]

    steps = 100
    step_dx = (hi_r - lo_r) / steps
    area_diff = 0.0
    for i in range(steps + 1):
        w = 0.5 if (i == 0 or i == steps) else 1.0
        xr = lo_r + i * step_dx
        area_diff += w * (_interp_x(pts_a, xr) - _interp_x(pts_b, xr))
    bd_qual = round((area_diff * step_dx) / (hi_r - lo_r), 3)

    qa_by_q = sorted([(q, lr) for lr, q in pts_a])
    qb_by_q = sorted([(q, lr) for lr, q in pts_b])
    lo_q = max(qa_by_q[0][0], qb_by_q[0][0])
    hi_q = min(qa_by_q[-1][0], qb_by_q[-1][0])
    bd_rate = 0.0
    note = "computed"
    if hi_q > lo_q + 1e-6:
        step_dq = (hi_q - lo_q) / steps
        rate_diff = 0.0
        for i in range(steps + 1):
            w = 0.5 if (i == 0 or i == steps) else 1.0
            yq = lo_q + i * step_dq
            rate_diff += w * (_interp_x(qa_by_q, yq) - _interp_x(qb_by_q, yq))
        avg_log_diff = (rate_diff * step_dq) / (hi_q - lo_q)
        bd_rate = round((math.pow(10.0, avg_log_diff) - 1.0) * 100.0, 2)
    else:
        note = "bd_qual_only_no_quality_overlap"
    return bd_qual, bd_rate, note


def _run_single_pass_ffmpeg(
    input_path: str,
    output_path: str,
    crf_val: float,
    has_audio: bool,
    preset: str = "faster",
    ffmpeg_bin: str = "ffmpeg",
) -> Tuple[float, List[str]]:
    crf_str = str(int(crf_val)) if float(crf_val).is_integer() else f"{float(crf_val):.2f}".rstrip("0").rstrip(".")
    cmd = [
        ffmpeg_bin, "-nostdin", "-y",
        "-i", input_path,
        "-c:v", "libx264",
        "-crf", crf_str,
        "-preset", preset,
    ]
    if has_audio:
        cmd.extend(["-c:a", "aac", "-b:a", "128k"])
    else:
        cmd.append("-an")
    cmd.extend(["-pix_fmt", "yuv420p", "-movflags", "+faststart", output_path])
    t0 = time.perf_counter()
    res = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
    elapsed = round(time.perf_counter() - t0, 3)
    if res.returncode != 0 or not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
        raise RuntimeError(f"FFmpeg fixed-CRF ({crf_str}) failed exit={res.returncode}: {(res.stderr or '').strip()[-240:]}")
    return elapsed, cmd


def _build_excluded_row(
    video_relpath: str,
    video_filename: str,
    method: str,
    budget_ratio: float,
    budget_bytes: int,
    orig_meta: Dict[str, Any],
    reason: str,
) -> Dict[str, Any]:
    return {
        "video_relpath": video_relpath,
        "video_filename": video_filename,
        "status": "EXCLUDED",
        "exclude_reason": reason or "unknown_error",
        "width": int(orig_meta.get("width") or 0),
        "height": int(orig_meta.get("height") or 0),
        "fps": round(float(orig_meta.get("fps") or 0.0), 3),
        "duration_s": round(float(orig_meta.get("duration") or 0.0), 2),
        "has_audio": bool(orig_meta.get("audio_codec") and orig_meta.get("audio_codec") != "none"),
        "method": method,
        "crf_or_summary": "excluded",
        "note": "excluded_due_to_failure",
        "budget_ratio": round(float(budget_ratio), 2),
        "budget_bytes": int(budget_bytes),
        "original_size_bytes": int(orig_meta.get("size_bytes") or 0),
        "size_bytes": 0,
        "size_reduction_pct": 0.0,
        "compression_ratio": 0.0,
        "video_bitrate_kbps": 0.0,
        "psnr_db": 0.0,
        "psnr_capped": False,
        "ssim": 0.0,
        "vmaf": 0.0,
        "vmaf_model": str(settings.vmaf_model),
        "vmaf_subsample": int(settings.vmaf_subsample),
        "encode_time_sec_mean": 0.0,
        "encode_time_sec_std": 0.0,
        "repeats": 0,
        "estimated_bytes": 0,
        "measured_bytes": 0,
        "estimate_error_pct": 0.0,
        "budget_met": False,
        "execution_path": "EXCLUDED",
        "path_verified": False,
        "frame_count_orig": 0,
        "frame_count_comp": 0,
        "frame_count_match": False,
        "pts_offset_sec": 0.0,
        "pts_drift_sec": 0.0,
        "fallback_used": False,
        "fallback_reason": "none",
        "per_segment_crfs": "[]",
        "per_segment_tokens": "[]",
        "matched_fixed_method": "none",
        "matched_fixed_crf": "none",
        "matched_size_diff_pct": 0.0,
        "delta_psnr_db": 0.0,
        "delta_ssim": 0.0,
        "delta_vmaf": 0.0,
    }


def _measure_output_row(
    video_path: str,
    output_path: str,
    orig_meta: Dict[str, Any],
    orig_bytes: int,
    has_audio: bool,
    method: str,
    crf_or_summary: str,
    note: str,
    budget_ratio: float,
    budget_bytes: int,
    encode_times: List[float],
    estimated_bytes: int,
    execution_path: str,
    fallback_used: bool,
    fallback_reason: str,
    per_segment_crfs: List[Any],
    per_segment_tokens: List[int],
    boundary_verified: Optional[bool] = None,
) -> Dict[str, Any]:
    comp_fmt = probe_format_info(output_path)
    comp_bytes = int(comp_fmt.get("size_bytes") or os.stat(output_path).st_size)
    comp_meta = asyncio.run(extract_metadata(output_path))
    psnr_res = asyncio.run(compute_psnr_ssim(video_path, output_path))
    vmaf_res = asyncio.run(compute_vmaf(video_path, output_path))

    psnr_val = psnr_res.get("psnr_db")
    ssim_val = psnr_res.get("ssim")
    vmaf_val = vmaf_res.get("vmaf")
    if psnr_val is None or ssim_val is None or vmaf_val is None:
        raise RuntimeError(f"Metric measurement incomplete (PSNR={psnr_val}, SSIM={ssim_val}, VMAF={vmaf_val})")

    pm = probe_stream_path_metrics(video_path, output_path)
    fps = float(orig_meta.get("fps") or comp_meta.get("fps") or 30.0)
    drift_limit = max(0.05, 1.5 / max(1.0, fps))
    pts_drift = float(pm["pts_drift_s"]) if pm.get("pts_drift_s") is not None else 999.0
    pts_offset = float(pm["pts_offset_s"]) if pm.get("pts_offset_s") is not None else 0.0
    fc_match = bool(pm.get("frame_count_match"))
    path_ok = (not fallback_used) and fc_match and (pts_drift <= drift_limit)
    if boundary_verified is not None:
        path_ok = path_ok and bool(boundary_verified)

    t_mean, t_std = _mean_std(encode_times)
    dur = float(comp_meta.get("duration") or orig_meta.get("duration") or 0.0)
    bitrate_kbps = compute_bitrate_kbps(comp_meta, comp_bytes, dur) or 0.0
    red_pct = round(((orig_bytes - comp_bytes) / orig_bytes) * 100.0, 2) if orig_bytes > 0 else 0.0
    ratio_val = round(orig_bytes / max(1, comp_bytes), 2)
    est_bytes_int = int(max(1, estimated_bytes))
    est_err_pct = round(((comp_bytes - est_bytes_int) / est_bytes_int) * 100.0, 2)

    return {
        "video_relpath": _repo_relpath(video_path),
        "video_filename": os.path.basename(video_path),
        "status": "OK",
        "exclude_reason": "none",
        "width": int(orig_meta.get("width") or 0),
        "height": int(orig_meta.get("height") or 0),
        "fps": round(fps, 3),
        "duration_s": round(float(orig_meta.get("duration") or 0.0), 2),
        "has_audio": bool(has_audio),
        "method": method,
        "crf_or_summary": crf_or_summary,
        "note": note,
        "budget_ratio": round(float(budget_ratio), 2),
        "budget_bytes": int(budget_bytes),
        "original_size_bytes": int(orig_bytes),
        "size_bytes": int(comp_bytes),
        "size_reduction_pct": red_pct,
        "compression_ratio": ratio_val,
        "video_bitrate_kbps": round(float(bitrate_kbps), 2),
        "psnr_db": round(float(psnr_val), 2),
        "psnr_capped": bool(psnr_res.get("psnr_capped", False)),
        "ssim": round(float(ssim_val), 4),
        "vmaf": round(float(vmaf_val), 2),
        "vmaf_model": str(vmaf_res.get("vmaf_model") or settings.vmaf_model),
        "vmaf_subsample": int(vmaf_res.get("vmaf_subsample") or settings.vmaf_subsample),
        "encode_time_sec_mean": t_mean,
        "encode_time_sec_std": t_std,
        "repeats": len(encode_times),
        "estimated_bytes": est_bytes_int,
        "measured_bytes": int(comp_bytes),
        "estimate_error_pct": est_err_pct,
        "budget_met": bool(comp_bytes <= budget_bytes),
        "execution_path": execution_path,
        "path_verified": bool(path_ok),
        "frame_count_orig": int(pm.get("original_frames") or 0),
        "frame_count_comp": int(pm.get("output_frames") or 0),
        "frame_count_match": fc_match,
        "pts_offset_sec": round(pts_offset, 4),
        "pts_drift_sec": round(pts_drift, 4),
        "fallback_used": bool(fallback_used),
        "fallback_reason": fallback_reason or "none",
        "per_segment_crfs": json.dumps(per_segment_crfs),
        "per_segment_tokens": json.dumps(per_segment_tokens),
        "matched_fixed_method": "self",
        "matched_fixed_crf": crf_or_summary,
        "matched_size_diff_pct": 0.0,
        "delta_psnr_db": 0.0,
        "delta_ssim": 0.0,
        "delta_vmaf": 0.0,
    }


def _select_uniform_segment_crf(candidates: List[SegmentCandidate], budget_bytes: int, opt: JasperOptimizer) -> int:
    best_crf = 26
    best_diff = float("inf")
    for crf in range(16, 35):
        est = sum(opt.estimate_segment_storage(c.base_size_bytes, crf, candidate=c) for c in candidates)
        diff = abs(est - budget_bytes) + (0 if est <= budget_bytes else int(budget_bytes * 0.05))
        if diff < best_diff:
            best_diff = diff
            best_crf = crf
    return best_crf


def _build_custom_allocations(
    candidates: List[SegmentCandidate],
    raw_segments: List[Dict[str, Any]],
    crfs: List[int],
    tokens: List[int],
    opt: JasperOptimizer,
) -> List[Dict[str, Any]]:
    allocs: List[Dict[str, Any]] = []
    for idx, c in enumerate(candidates):
        q_i = int(crfs[idx])
        z_i = int(tokens[idx])
        s_i = opt.estimate_segment_storage(c.base_size_bytes, q_i, candidate=c)
        uncal_s_i = opt.estimate_uncalibrated_storage(c.base_size_bytes, q_i, candidate=c)
        util, r_val, l_val = opt.compute_utility(c.u_i, c.r_i, c.p_i, c.c_i, q_i, z_i)
        seg = raw_segments[idx] if idx < len(raw_segments) else {}
        allocs.append({
            "segment_id": c.segment_id,
            "q_i": q_i,
            "z_i": z_i,
            "s_i": s_i,
            "uncalibrated_s_i": uncal_s_i,
            "u_i": c.u_i,
            "r_i": c.r_i,
            "p_i": c.p_i,
            "c_i": c.c_i,
            "R_i": r_val,
            "L_i": l_val,
            "net_utility": util,
            "tier": opt.determine_tier(z_i, c.u_i),
            "start_time": seg.get("start_time", c.start_time),
            "end_time": seg.get("end_time", c.end_time),
            "duration": seg.get("duration", c.duration),
            "title": seg.get("title", ""),
            "summary": seg.get("summary", ""),
            "facts": seg.get("facts", []),
            "keyframe_path": seg.get("keyframe_path", ""),
        })
    return allocs


def run_videos_dir_benchmark(
    videos_dir: str,
    out_dir: str,
    repeats: int = 3,
    fixed_crfs: Optional[List[int]] = None,
    budget_ratios: Optional[List[float]] = None,
    ablation_limit: int = 4,
    token_budget: int = 800,
    lambda_tradeoff: float = 1.0,
    quality_floor_crf: int = 34,
    ffmpeg_bin: str = "ffmpeg",
    ffprobe_bin: str = "ffprobe",
) -> int:
    import copy
    import datetime

    vdir = os.path.abspath(videos_dir)
    if not os.path.isdir(vdir):
        raise FileNotFoundError(f"--videos-dir directory not found: '{videos_dir}'")

    exts = {".mp4", ".mov", ".mkv", ".webm", ".avi"}
    video_paths = sorted(
        os.path.join(vdir, fn)
        for fn in os.listdir(vdir)
        if os.path.splitext(fn)[1].lower() in exts and os.path.isfile(os.path.join(vdir, fn))
    )
    if not video_paths:
        raise RuntimeError(f"No supported video files found inside '{vdir}'.")

    os.makedirs(out_dir, exist_ok=True)
    repeats = max(1, int(repeats))
    fixed_crfs = fixed_crfs or [23, 26, 28, 30]
    budget_ratios = budget_ratios or [0.35, 0.55, 0.75]

    all_rows: List[Dict[str, Any]] = []
    excluded_rows: List[Dict[str, Any]] = []
    video_inventory: List[Dict[str, Any]] = []
    exact_commands: List[str] = [_sanitize_cmd_for_repo(sys.argv)]
    opt = JasperOptimizer(q_floor=quality_floor_crf, lambda_tradeoff=lambda_tradeoff)

    print("=" * 72, flush=True)
    print(f"MULTI-VIDEO JASPER BENCHMARK ({len(video_paths)} videos, repeats={repeats})", flush=True)
    print(f"Output Dir : {_repo_relpath(out_dir)}", flush=True)
    print("=" * 72, flush=True)

    with tempfile.TemporaryDirectory(prefix="jasper_bench_", dir=out_dir) as work_root:
        for v_idx, vpath in enumerate(video_paths):
            vname = os.path.basename(vpath)
            vrel = _repo_relpath(vpath)
            print(f"\n[{v_idx + 1}/{len(video_paths)}] {vname}", flush=True)

            orig_meta = asyncio.run(extract_metadata(vpath))
            orig_fmt = probe_format_info(vpath)
            orig_bytes = int(orig_fmt.get("size_bytes") or os.stat(vpath).st_size)
            orig_meta["size_bytes"] = orig_bytes
            duration = float(orig_meta.get("duration") or 0.0)
            has_audio = bool(orig_meta.get("audio_codec") and orig_meta.get("audio_codec") != "none")
            fc_probe = probe_stream_path_metrics(vpath, vpath)
            video_inventory.append({
                "video_relpath": vrel,
                "video_filename": vname,
                "width": int(orig_meta.get("width") or 0),
                "height": int(orig_meta.get("height") or 0),
                "fps": round(float(orig_meta.get("fps") or 0.0), 3),
                "duration_s": round(duration, 2),
                "frame_count": int(fc_probe.get("original_frames") or 0),
                "size_bytes": orig_bytes,
                "has_audio": has_audio,
            })

            v_work = os.path.join(work_root, f"v_{v_idx:02d}")
            os.makedirs(v_work, exist_ok=True)
            v_rows: List[Dict[str, Any]] = []

            def _record_excluded(method_name: str, b_ratio: float, b_bytes: int, err: Exception) -> None:
                msg = f"{type(err).__name__}: {err}"
                print(f"  [EXCLUDED] {method_name}: {msg}", flush=True)
                ex_row = _build_excluded_row(vrel, vname, method_name, b_ratio, b_bytes, orig_meta, msg)
                v_rows.append(ex_row)
                excluded_rows.append({
                    "video_relpath": vrel,
                    "video_filename": vname,
                    "method": method_name,
                    "budget_ratio": round(b_ratio, 2),
                    "budget_bytes": int(b_bytes),
                    "exclude_reason": msg,
                    "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                })

            primary_budget = JasperOptimizer.scale_budget_for_video(orig_bytes, 0.55)
            fixed_crf_metric_cache: Dict[str, Dict[str, Any]] = {}
            segmented_metric_cache: Dict[int, Dict[str, Any]] = {}

            # (a) Single-pass Fixed CRF at integer values [23, 26, 28, 30]
            for crf in fixed_crfs:
                m_name = f"fixed_crf_{crf}"
                try:
                    times = []
                    rep_out = ""
                    for rep in range(repeats):
                        rep_out = os.path.join(v_work, f"{m_name}_r{rep}.mp4")
                        dt, cmd_used = _run_single_pass_ffmpeg(vpath, rep_out, float(crf), has_audio, "faster", ffmpeg_bin)
                        times.append(dt)
                        if rep == 0 and len(exact_commands) < 12:
                            exact_commands.append(_sanitize_cmd_for_repo(cmd_used))
                    est_b = opt.estimate_uncalibrated_storage(orig_bytes, int(crf))
                    row = _measure_output_row(
                        vpath, rep_out, orig_meta, orig_bytes, has_audio, m_name,
                        f"CRF {crf}", "single_pass_integer_crf", 0.55, primary_budget,
                        times, est_b, "FIXED_CRF", False, "none", [int(crf)], [0],
                    )
                    fixed_crf_metric_cache[str(int(crf))] = row
                    v_rows.append(row)
                    print(f"  -> {m_name}: {row['size_bytes']:,} B | PSNR={row['psnr_db']} VMAF={row['vmaf']} | t={row['encode_time_sec_mean']:.2f}s", flush=True)
                except Exception as exc:
                    _record_excluded(m_name, 0.55, primary_budget, exc)

            # Shared content analysis & R-D calibration once per video so segment boundaries match across JASPER/Segmented-CRF/Ablations
            analysis = asyncio.run(analyze_video_jasper(
                job_id=f"bench_{v_idx}",
                filepath=vpath,
                total_bytes=orig_bytes,
                duration=duration,
                output_dir=os.path.join(v_work, "keyframes"),
                width=int(orig_meta.get("width") or 1280),
                height=int(orig_meta.get("height") or 720),
                fps=float(orig_meta.get("fps") or 30.0),
            ))
            cands = analysis["segment_candidates"]
            raw_segs = analysis["segments"]
            asyncio.run(calibrate_jasper_segments(
                input_file=vpath,
                candidates=cands,
                segments_raw=raw_segs,
                output_dir=os.path.join(v_work, "calibration"),
            ))

            # Run (d) JASPER-AW, (b) Fixed CRF size-matched, and (c) Segmented Fixed CRF for each budget ratio
            for b_ratio in budget_ratios:
                b_bytes = JasperOptimizer.scale_budget_for_video(orig_bytes, b_ratio)
                tag = f"{b_ratio:.2f}"
                jasper_size_for_match = b_bytes

                # (d) JASPER-AW
                m_j = f"jasper_aw_{tag}"
                try:
                    j_opt_res = opt.optimize(cands, B_v=b_bytes, B_t=token_budget)
                    base_allocs = j_opt_res["allocations"]
                    for a in base_allocs:
                        sm = next((s for s in raw_segs if s["segment_id"] == a["segment_id"]), None)
                        if sm:
                            a.update({k: sm[k] for k in ("start_time", "end_time", "duration", "title", "summary", "facts", "keyframe_path") if k in sm})
                    times = []
                    last_res: Dict[str, Any] = {}
                    for rep in range(repeats):
                        alloc_copy = copy.deepcopy(base_allocs)
                        last_res = asyncio.run(compress_video_jasper(
                            job_id=f"j_{v_idx}_{tag}_{rep}",
                            input_file=vpath,
                            allocations=alloc_copy,
                            output_dir=os.path.join(v_work, f"{m_j}_r{rep}"),
                            budget_v_bytes=b_bytes,
                            quality_floor_crf=quality_floor_crf,
                            probe_cache=None,
                            adjust_to_budget=True,
                            compute_quality_metrics=False,
                        ))
                        times.append(float(last_res["encode_time_sec"]))
                    if len(exact_commands) < 20:
                        for c_str in (last_res.get("environment") or {}).get("command_lines", [])[:2]:
                            exact_commands.append(_sanitize_cmd_for_repo(c_str))
                    crfs_used = [int(sc["final_crf"]) for sc in last_res.get("segment_calibration", [])] or [int(a["q_i"]) for a in base_allocs]
                    toks_used = [int(a.get("z_i", 0)) for a in base_allocs]
                    jasper_size_for_match = int(last_res["compressed_size_bytes"])
                    row = _measure_output_row(
                        vpath, last_res["compressed_filepath"], orig_meta, orig_bytes, has_audio,
                        m_j, str(last_res["crf_used"]), "jasper_adaptive_calibrated",
                        b_ratio, b_bytes, times, int(last_res.get("estimated_bytes") or b_bytes),
                        str(last_res["execution_path"]), bool(last_res.get("fallback_used")),
                        str(last_res.get("fallback_reason") or "none"),
                        crfs_used, toks_used,
                        boundary_verified=(last_res.get("boundary_trace") or {}).get("verified"),
                    )
                    v_rows.append(row)
                    print(f"  -> {m_j}: {row['size_bytes']:,} B (budget_met={row['budget_met']}) | PSNR={row['psnr_db']} VMAF={row['vmaf']}", flush=True)
                except Exception as exc:
                    _record_excluded(m_j, b_ratio, b_bytes, exc)

                # (b) Fixed CRF size-matched via bisection (fractional CRF permitted)
                m_fm = f"fixed_crf_matched_{tag}"
                try:
                    lo, hi = 12.0, 44.0
                    best_crf = 26.0
                    best_diff = float("inf")
                    tested: Dict[float, Tuple[int, float, str]] = {}
                    for step in range(8):
                        mid = round((lo + hi) * 0.5, 2)
                        if mid in tested:
                            sz, dt_s, p_out = tested[mid]
                        else:
                            p_out = os.path.join(v_work, f"{m_fm}_search_{step}.mp4")
                            dt_s, _ = _run_single_pass_ffmpeg(vpath, p_out, mid, has_audio, "faster", ffmpeg_bin)
                            sz = int(probe_format_info(p_out).get("size_bytes") or os.stat(p_out).st_size)
                            tested[mid] = (sz, dt_s, p_out)
                        rel = abs(sz - jasper_size_for_match) / float(max(1, jasper_size_for_match))
                        if rel < best_diff:
                            best_diff = rel
                            best_crf = mid
                        if rel <= 0.015:
                            break
                        if sz > jasper_size_for_match:
                            lo = mid
                        else:
                            hi = mid
                        if (hi - lo) < 0.05:
                            break
                    crf_lbl = f"{best_crf:.2f}".rstrip("0").rstrip(".")
                    if crf_lbl in fixed_crf_metric_cache:
                        cached_row = dict(fixed_crf_metric_cache[crf_lbl])
                        cached_row["method"] = m_fm
                        cached_row["note"] = "fractional_crf_bisection_matched"
                        cached_row["budget_ratio"] = round(float(b_ratio), 2)
                        cached_row["budget_bytes"] = int(b_bytes)
                        cached_row["budget_met"] = bool(int(cached_row["size_bytes"]) <= int(b_bytes))
                        row = cached_row
                    else:
                        times = []
                        rep_out = ""
                        for rep in range(repeats):
                            rep_out = os.path.join(v_work, f"{m_fm}_r{rep}.mp4")
                            dt_r, _ = _run_single_pass_ffmpeg(vpath, rep_out, best_crf, has_audio, "faster", ffmpeg_bin)
                            times.append(dt_r)
                        est_m = int(round(orig_bytes * math.pow(2.0, (26.0 - best_crf) / 6.0)))
                        row = _measure_output_row(
                            vpath, rep_out, orig_meta, orig_bytes, has_audio, m_fm,
                            f"CRF {crf_lbl}", "fractional_crf_bisection_matched",
                            b_ratio, b_bytes, times, est_m, "FIXED_CRF", False, "none",
                            [best_crf], [0],
                        )
                        fixed_crf_metric_cache[crf_lbl] = row
                    v_rows.append(row)
                    print(f"  -> {m_fm}: {row['crf_or_summary']} -> {row['size_bytes']:,} B | PSNR={row['psnr_db']} VMAF={row['vmaf']}", flush=True)
                except Exception as exc:
                    _record_excluded(m_fm, b_ratio, b_bytes, exc)

                # (c) Segmented Fixed CRF (exact same segment boundaries as JASPER-AW, one uniform CRF)
                m_sf = f"segmented_fixed_crf_{tag}"
                try:
                    u_crf = _select_uniform_segment_crf(cands, b_bytes, opt)
                    if u_crf in segmented_metric_cache:
                        row = dict(segmented_metric_cache[u_crf])
                        row["method"] = m_sf
                        row["budget_ratio"] = round(float(b_ratio), 2)
                        row["budget_bytes"] = int(b_bytes)
                        row["budget_met"] = bool(int(row["size_bytes"]) <= int(b_bytes))
                    else:
                        base_seg_allocs = _build_custom_allocations(
                            cands, raw_segs, [u_crf] * len(cands), [0] * len(cands), opt
                        )
                        times = []
                        last_res = {}
                        for rep in range(repeats):
                            last_res = asyncio.run(compress_video_jasper(
                                job_id=f"sf_{v_idx}_{tag}_{rep}",
                                input_file=vpath,
                                allocations=copy.deepcopy(base_seg_allocs),
                                output_dir=os.path.join(v_work, f"{m_sf}_r{rep}"),
                                budget_v_bytes=b_bytes,
                                quality_floor_crf=quality_floor_crf,
                                probe_cache=None,
                                adjust_to_budget=False,
                                compute_quality_metrics=False,
                            ))
                            times.append(float(last_res["encode_time_sec"]))
                        row = _measure_output_row(
                            vpath, last_res["compressed_filepath"], orig_meta, orig_bytes, has_audio,
                            m_sf, f"CRF {u_crf} (segmented)", "segmented_uniform_crf_control",
                            b_ratio, b_bytes, times, int(last_res.get("estimated_bytes") or b_bytes),
                            str(last_res["execution_path"]), bool(last_res.get("fallback_used")),
                            str(last_res.get("fallback_reason") or "none"),
                            [u_crf] * len(cands), [0] * len(cands),
                            boundary_verified=(last_res.get("boundary_trace") or {}).get("verified"),
                        )
                        segmented_metric_cache[u_crf] = row
                    v_rows.append(row)
                    print(f"  -> {m_sf}: {row['size_bytes']:,} B | PSNR={row['psnr_db']} VMAF={row['vmaf']}", flush=True)
                except Exception as exc:
                    _record_excluded(m_sf, b_ratio, b_bytes, exc)

            # (e) Ablations on up to `ablation_limit` videos (default 4) at budget ratio 0.55
            if v_idx < ablation_limit:
                b_abl = primary_budget
                # e1: uniform CRF + adaptive tokens
                try:
                    j_opt_tok = opt.optimize(cands, B_v=b_abl, B_t=token_budget)
                    u_crf = _select_uniform_segment_crf(cands, b_abl, opt)
                    toks_z = [int(a.get("z_i", 0)) for a in j_opt_tok["allocations"]]
                    abl1_allocs = _build_custom_allocations(cands, raw_segs, [u_crf] * len(cands), toks_z, opt)
                    times = []
                    last_res = {}
                    for rep in range(repeats):
                        last_res = asyncio.run(compress_video_jasper(
                            job_id=f"ab1_{v_idx}_{rep}", input_file=vpath,
                            allocations=copy.deepcopy(abl1_allocs),
                            output_dir=os.path.join(v_work, f"abl_ucrf_r{rep}"),
                            budget_v_bytes=b_abl, quality_floor_crf=quality_floor_crf,
                            probe_cache=None, adjust_to_budget=False,
                        ))
                        times.append(float(last_res["encode_time_sec"]))
                    v_rows.append(_measure_output_row(
                        vpath, last_res["compressed_filepath"], orig_meta, orig_bytes, has_audio,
                        "ablation_uniform_crf", f"CRF {u_crf} (uniform)", "ablation_uniform_crf_with_tokens",
                        0.55, b_abl, times, int(last_res.get("estimated_bytes") or b_abl),
                        str(last_res["execution_path"]), bool(last_res.get("fallback_used")),
                        str(last_res.get("fallback_reason") or "none"),
                        [u_crf] * len(cands), toks_z,
                        boundary_verified=(last_res.get("boundary_trace") or {}).get("verified"),
                    ))
                except Exception as exc:
                    _record_excluded("ablation_uniform_crf", 0.55, b_abl, exc)

                # e2: no context tokens Z={0}
                try:
                    j_notok = opt.optimize(cands, B_v=b_abl, B_t=0)
                    allocs_nt = j_notok["allocations"]
                    for a in allocs_nt:
                        sm = next((s for s in raw_segs if s["segment_id"] == a["segment_id"]), None)
                        if sm:
                            a.update({k: sm[k] for k in ("start_time", "end_time", "duration", "title", "summary", "facts", "keyframe_path") if k in sm})
                    times = []
                    last_res = {}
                    for rep in range(repeats):
                        last_res = asyncio.run(compress_video_jasper(
                            job_id=f"ab2_{v_idx}_{rep}", input_file=vpath,
                            allocations=copy.deepcopy(allocs_nt),
                            output_dir=os.path.join(v_work, f"abl_notok_r{rep}"),
                            budget_v_bytes=b_abl, quality_floor_crf=quality_floor_crf,
                            probe_cache=None, adjust_to_budget=True,
                        ))
                        times.append(float(last_res["encode_time_sec"]))
                    crfs_nt = [int(sc["final_crf"]) for sc in last_res.get("segment_calibration", [])] or [int(a["q_i"]) for a in allocs_nt]
                    v_rows.append(_measure_output_row(
                        vpath, last_res["compressed_filepath"], orig_meta, orig_bytes, has_audio,
                        "ablation_no_tokens", str(last_res["crf_used"]), "ablation_zero_context_tokens",
                        0.55, b_abl, times, int(last_res.get("estimated_bytes") or b_abl),
                        str(last_res["execution_path"]), bool(last_res.get("fallback_used")),
                        str(last_res.get("fallback_reason") or "none"),
                        crfs_nt, [0] * len(cands),
                        boundary_verified=(last_res.get("boundary_trace") or {}).get("verified"),
                    ))
                except Exception as exc:
                    _record_excluded("ablation_no_tokens", 0.55, b_abl, exc)

                # e3: no quality floor (allow up to CRF 46)
                try:
                    opt_nf = JasperOptimizer(q_floor=46, lambda_tradeoff=lambda_tradeoff)
                    opt_nf.CRF_CHOICES = list(range(16, 48, 2))
                    j_nf = opt_nf.optimize(cands, B_v=b_abl, B_t=token_budget)
                    allocs_nf = j_nf["allocations"]
                    for a in allocs_nf:
                        sm = next((s for s in raw_segs if s["segment_id"] == a["segment_id"]), None)
                        if sm:
                            a.update({k: sm[k] for k in ("start_time", "end_time", "duration", "title", "summary", "facts", "keyframe_path") if k in sm})
                    times = []
                    last_res = {}
                    for rep in range(repeats):
                        last_res = asyncio.run(compress_video_jasper(
                            job_id=f"ab3_{v_idx}_{rep}", input_file=vpath,
                            allocations=copy.deepcopy(allocs_nf),
                            output_dir=os.path.join(v_work, f"abl_nofloor_r{rep}"),
                            budget_v_bytes=b_abl, quality_floor_crf=46,
                            probe_cache=None, adjust_to_budget=True,
                        ))
                        times.append(float(last_res["encode_time_sec"]))
                    crfs_nf = [int(sc["final_crf"]) for sc in last_res.get("segment_calibration", [])] or [int(a["q_i"]) for a in allocs_nf]
                    toks_nf = [int(a.get("z_i", 0)) for a in allocs_nf]
                    v_rows.append(_measure_output_row(
                        vpath, last_res["compressed_filepath"], orig_meta, orig_bytes, has_audio,
                        "ablation_no_floor", str(last_res["crf_used"]), "ablation_unconstrained_quality_floor",
                        0.55, b_abl, times, int(last_res.get("estimated_bytes") or b_abl),
                        str(last_res["execution_path"]), bool(last_res.get("fallback_used")),
                        str(last_res.get("fallback_reason") or "none"),
                        crfs_nf, toks_nf,
                        boundary_verified=(last_res.get("boundary_trace") or {}).get("verified"),
                    ))
                except Exception as exc:
                    _record_excluded("ablation_no_floor", 0.55, b_abl, exc)

            # Populate Matched-Size Comparison for every JASPER-AW row on this video
            fixed_candidates = [
                r for r in v_rows
                if r["status"] == "OK" and (r["method"].startswith("fixed_crf_"))
            ]
            for r in v_rows:
                if r["status"] == "OK" and r["method"].startswith("jasper_aw_") and fixed_candidates:
                    closest = min(
                        fixed_candidates,
                        key=lambda fx: abs(fx["size_bytes"] - r["size_bytes"]) / float(max(1, r["size_bytes"]))
                    )
                    r["matched_fixed_method"] = closest["method"]
                    r["matched_fixed_crf"] = closest["crf_or_summary"]
                    r["matched_size_diff_pct"] = round(
                        ((r["size_bytes"] - closest["size_bytes"]) / float(max(1, closest["size_bytes"]))) * 100.0, 2
                    )
                    r["delta_psnr_db"] = round(r["psnr_db"] - closest["psnr_db"], 2)
                    r["delta_ssim"] = round(r["ssim"] - closest["ssim"], 4)
                    r["delta_vmaf"] = round(r["vmaf"] - closest["vmaf"], 2)

            all_rows.extend(v_rows)

    # Compute Summary CSV (method aggregates + JASPER wins/ties/loses + BD metrics)
    method_order: List[str] = []
    for r in all_rows:
        if r["method"] not in method_order:
            method_order.append(r["method"])

    # Per-video BD curves comparing jasper_aw_* vs fixed_crf_matched_*
    bd_psnr_vals: List[float] = []
    bd_vmaf_vals: List[float] = []
    bd_rate_vals: List[float] = []
    for v_rel in sorted({r["video_relpath"] for r in all_rows}):
        j_pts_p = [(r["video_bitrate_kbps"], r["psnr_db"]) for r in all_rows if r["video_relpath"] == v_rel and r["status"] == "OK" and r["method"].startswith("jasper_aw_")]
        f_pts_p = [(r["video_bitrate_kbps"], r["psnr_db"]) for r in all_rows if r["video_relpath"] == v_rel and r["status"] == "OK" and r["method"].startswith("fixed_crf_matched_")]
        j_pts_v = [(r["video_bitrate_kbps"], r["vmaf"]) for r in all_rows if r["video_relpath"] == v_rel and r["status"] == "OK" and r["method"].startswith("jasper_aw_")]
        f_pts_v = [(r["video_bitrate_kbps"], r["vmaf"]) for r in all_rows if r["video_relpath"] == v_rel and r["status"] == "OK" and r["method"].startswith("fixed_crf_matched_")]
        bd_p, bd_r, p_note = _piecewise_bd_metrics(j_pts_p, f_pts_p)
        bd_v, _, v_note = _piecewise_bd_metrics(j_pts_v, f_pts_v)
        if p_note != "insufficient_points" and p_note != "no_rate_overlap":
            bd_psnr_vals.append(bd_p)
            if p_note == "computed":
                bd_rate_vals.append(bd_r)
        if v_note != "insufficient_points" and v_note != "no_rate_overlap":
            bd_vmaf_vals.append(bd_v)

    avg_bd_psnr = _mean_std(bd_psnr_vals)[0] if bd_psnr_vals else 0.0
    avg_bd_vmaf = _mean_std(bd_vmaf_vals)[0] if bd_vmaf_vals else 0.0
    avg_bd_rate = _mean_std(bd_rate_vals)[0] if bd_rate_vals else 0.0

    summary_rows: List[Dict[str, Any]] = []
    for m_name in method_order:
        m_ok = [r for r in all_rows if r["method"] == m_name and r["status"] == "OK"]
        m_ex = [r for r in all_rows if r["method"] == m_name and r["status"] == "EXCLUDED"]
        sz_m, sz_s = _mean_std([float(r["size_bytes"]) for r in m_ok])
        p_m, p_s = _mean_std([float(r["psnr_db"]) for r in m_ok])
        s_m, s_s = _mean_std([float(r["ssim"]) for r in m_ok])
        v_m, v_s = _mean_std([float(r["vmaf"]) for r in m_ok])
        t_m, t_s = _mean_std([float(r["encode_time_sec_mean"]) for r in m_ok])

        wins_p = sum(1 for r in m_ok if m_name.startswith("jasper_aw_") and r["delta_psnr_db"] > 0.01)
        ties_p = sum(1 for r in m_ok if m_name.startswith("jasper_aw_") and abs(r["delta_psnr_db"]) <= 0.01)
        loses_p = sum(1 for r in m_ok if m_name.startswith("jasper_aw_") and r["delta_psnr_db"] < -0.01)

        wins_s = sum(1 for r in m_ok if m_name.startswith("jasper_aw_") and r["delta_ssim"] > 0.0005)
        ties_s = sum(1 for r in m_ok if m_name.startswith("jasper_aw_") and abs(r["delta_ssim"]) <= 0.0005)
        loses_s = sum(1 for r in m_ok if m_name.startswith("jasper_aw_") and r["delta_ssim"] < -0.0005)

        wins_v = sum(1 for r in m_ok if m_name.startswith("jasper_aw_") and r["delta_vmaf"] > 0.05)
        ties_v = sum(1 for r in m_ok if m_name.startswith("jasper_aw_") and abs(r["delta_vmaf"]) <= 0.05)
        loses_v = sum(1 for r in m_ok if m_name.startswith("jasper_aw_") and r["delta_vmaf"] < -0.05)

        summary_rows.append({
            "summary_type": "method_aggregate",
            "method": m_name,
            "videos_evaluated": len({r["video_relpath"] for r in m_ok}),
            "runs_ok": len(m_ok),
            "runs_excluded": len(m_ex),
            "size_bytes_mean": sz_m,
            "size_bytes_std": sz_s,
            "psnr_db_mean": p_m,
            "psnr_db_std": p_s,
            "ssim_mean": s_m,
            "ssim_std": s_s,
            "vmaf_mean": v_m,
            "vmaf_std": v_s,
            "encode_time_sec_mean": t_m,
            "encode_time_sec_std": t_s,
            "budget_met_count": sum(1 for r in m_ok if r["budget_met"]),
            "jasper_wins_psnr": wins_p,
            "jasper_ties_psnr": ties_p,
            "jasper_loses_psnr": loses_p,
            "jasper_wins_ssim": wins_s,
            "jasper_ties_ssim": ties_s,
            "jasper_loses_ssim": loses_s,
            "jasper_wins_vmaf": wins_v,
            "jasper_ties_vmaf": ties_v,
            "jasper_loses_vmaf": loses_v,
            "bd_psnr_db": avg_bd_psnr if m_name.startswith("jasper_aw_") else 0.0,
            "bd_vmaf": avg_bd_vmaf if m_name.startswith("jasper_aw_") else 0.0,
            "bd_rate_psnr_pct": avg_bd_rate if m_name.startswith("jasper_aw_") else 0.0,
            "notes": "aggregated_across_ok_runs",
        })

    # Overall JASPER-AW across all budget tiers vs closest matched Fixed-CRF
    j_all = [r for r in all_rows if r["status"] == "OK" and r["method"].startswith("jasper_aw_")]
    if j_all:
        sz_m, sz_s = _mean_std([float(r["size_bytes"]) for r in j_all])
        p_m, p_s = _mean_std([float(r["psnr_db"]) for r in j_all])
        s_m, s_s = _mean_std([float(r["ssim"]) for r in j_all])
        v_m, v_s = _mean_std([float(r["vmaf"]) for r in j_all])
        t_m, t_s = _mean_std([float(r["encode_time_sec_mean"]) for r in j_all])
        summary_rows.append({
            "summary_type": "overall_jasper_vs_fixed",
            "method": "jasper_aw_all_budgets",
            "videos_evaluated": len({r["video_relpath"] for r in j_all}),
            "runs_ok": len(j_all),
            "runs_excluded": len(excluded_rows),
            "size_bytes_mean": sz_m,
            "size_bytes_std": sz_s,
            "psnr_db_mean": p_m,
            "psnr_db_std": p_s,
            "ssim_mean": s_m,
            "ssim_std": s_s,
            "vmaf_mean": v_m,
            "vmaf_std": v_s,
            "encode_time_sec_mean": t_m,
            "encode_time_sec_std": t_s,
            "budget_met_count": sum(1 for r in j_all if r["budget_met"]),
            "jasper_wins_psnr": sum(1 for r in j_all if r["delta_psnr_db"] > 0.01),
            "jasper_ties_psnr": sum(1 for r in j_all if abs(r["delta_psnr_db"]) <= 0.01),
            "jasper_loses_psnr": sum(1 for r in j_all if r["delta_psnr_db"] < -0.01),
            "jasper_wins_ssim": sum(1 for r in j_all if r["delta_ssim"] > 0.0005),
            "jasper_ties_ssim": sum(1 for r in j_all if abs(r["delta_ssim"]) <= 0.0005),
            "jasper_loses_ssim": sum(1 for r in j_all if r["delta_ssim"] < -0.0005),
            "jasper_wins_vmaf": sum(1 for r in j_all if r["delta_vmaf"] > 0.05),
            "jasper_ties_vmaf": sum(1 for r in j_all if abs(r["delta_vmaf"]) <= 0.05),
            "jasper_loses_vmaf": sum(1 for r in j_all if r["delta_vmaf"] < -0.05),
            "bd_psnr_db": avg_bd_psnr,
            "bd_vmaf": avg_bd_vmaf,
            "bd_rate_psnr_pct": avg_bd_rate,
            "notes": f"bd_computed_across_{len(bd_psnr_vals)}_videos",
        })

    # Write results.csv, summary.csv, excluded_runs.csv, video_list.csv, environment.json
    def _write_csv(filename: str, fieldnames: List[str], rows_data: List[Dict[str, Any]]) -> str:
        out_p = os.path.join(out_dir, filename)
        with open(out_p, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for r in rows_data:
                clean_r = {}
                for k in fieldnames:
                    val = r.get(k)
                    if val is None or val == "":
                        clean_r[k] = "none"
                    else:
                        clean_r[k] = val
                writer.writerow(clean_r)
        return out_p

    results_csv = _write_csv("results.csv", RESULTS_CSV_FIELDS, all_rows)
    summary_csv = _write_csv("summary.csv", SUMMARY_CSV_FIELDS, summary_rows)
    excluded_csv = _write_csv("excluded_runs.csv", EXCLUDED_CSV_FIELDS, excluded_rows)
    videolist_csv = _write_csv("video_list.csv", VIDEO_LIST_CSV_FIELDS, video_inventory)

    enc_env = get_encoder_environment()
    env_payload = {
        "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "cpu": enc_env.get("cpu_model"),
        "ram_gb": _get_ram_gb(),
        "os": enc_env.get("os"),
        "python_version": platform.python_version(),
        "ffmpeg_version": enc_env.get("ffmpeg_version"),
        "libx264_version": enc_env.get("x264_version"),
        "libvmaf_model": settings.vmaf_model,
        "libvmaf_subsample": settings.vmaf_subsample,
        "preset": "faster",
        "repeats": repeats,
        "videos_dir": _repo_relpath(vdir),
        "video_count": len(video_inventory),
        "budget_ratios": budget_ratios,
        "fixed_crfs": fixed_crfs,
        "ablation_video_limit": ablation_limit,
        "exact_commands": exact_commands,
        "outputs": {
            "results_csv": _repo_relpath(results_csv),
            "summary_csv": _repo_relpath(summary_csv),
            "excluded_runs_csv": _repo_relpath(excluded_csv),
            "video_list_csv": _repo_relpath(videolist_csv),
        },
    }
    env_json_path = os.path.join(out_dir, "environment.json")
    with open(env_json_path, "w", encoding="utf-8") as f:
        json.dump(env_payload, f, indent=2)

    print("\n" + "=" * 72, flush=True)
    print(f"COMPLETED: {len(all_rows)} rows ({len(excluded_rows)} excluded)", flush=True)
    print(f"  results.csv      -> {_repo_relpath(results_csv)}", flush=True)
    print(f"  summary.csv      -> {_repo_relpath(summary_csv)}", flush=True)
    print(f"  excluded_runs.csv-> {_repo_relpath(excluded_csv)}", flush=True)
    print(f"  video_list.csv   -> {_repo_relpath(videolist_csv)}", flush=True)
    print(f"  environment.json -> {_repo_relpath(env_json_path)}", flush=True)
    print("=" * 72, flush=True)
    return 0


def main():
    parser = argparse.ArgumentParser(
        description="SmartCompress / JASPER Comparative Benchmark Runner",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )

    # Multi-video directory mode (Task 6)
    parser.add_argument("--videos-dir", type=str, default="", help="Folder of videos to evaluate across all baselines, JASPER-AW, and ablations")
    parser.add_argument("--repeats", type=int, default=3, help="Number of encode repeats per (video, method) for mean/std encode_time_sec")
    parser.add_argument("--fixed-crfs", nargs="+", type=int, default=[23, 26, 28, 30], help="Integer single-pass Fixed-CRF values for --videos-dir mode")
    parser.add_argument("--budget-ratios", nargs="+", type=float, default=[0.35, 0.55, 0.75], help="JASPER-AW & matched/segmented budget ratios for --videos-dir mode")
    parser.add_argument("--ablation-videos", type=int, default=4, help="Maximum number of videos to run ablation studies on in --videos-dir mode")

    # Pilot video inputs via explicit command-line flags
    parser.add_argument("--talking-head", type=str, default="", help="Path to talking-head / lecture pilot clip")
    parser.add_argument("--high-motion", type=str, default="", help="Path to high-motion pilot clip")
    parser.add_argument("--screencast", type=str, default="", help="Path to screencast / technical pilot clip")
    parser.add_argument("--multi-scene", type=str, default="", help="Path to heterogeneous multi-scene pilot clip")

    # Single-clip execution override
    parser.add_argument("--input-video", type=str, default="", help="Path to a single video clip to benchmark")
    parser.add_argument("--category", type=str, default="general", help="Category label for single clip")

    # Output directory
    parser.add_argument("--output-dir", type=str, default="", help="Root directory for experiment outputs")

    # Sweep settings
    parser.add_argument("--crfs", nargs="+", type=int, default=PRIMARY_CRFS, help="Primary overlapping Fixed-CRF list")
    parser.add_argument("--include-crf35", action="store_true", help="Include optional non-overlapping CRF 35 baseline point")
    parser.add_argument("--budget-factors", nargs="+", type=float, default=[0.90, 0.75, 0.55, 1.05], help="4 budget multiplier anchors")
    parser.add_argument("--token-budget", type=int, default=800, help="JASPER context token budget B_t")
    parser.add_argument("--lambda-tradeoff", type=float, default=1.0, help="JASPER recovery penalty lambda")
    parser.add_argument("--quality-floor", type=int, default=34, help="JASPER quality floor CRF")

    # Binaries
    parser.add_argument("--ffmpeg-bin", type=str, default="ffmpeg", help="Path to ffmpeg binary")
    parser.add_argument("--ffprobe-bin", type=str, default="ffprobe", help="Path to ffprobe binary")

    args = parser.parse_args()

    if args.videos_dir:
        out_dir = os.path.abspath(args.output_dir or str(PROJECT_ROOT / "experiments" / "results"))
        sys.exit(
            run_videos_dir_benchmark(
                videos_dir=args.videos_dir,
                out_dir=out_dir,
                repeats=args.repeats,
                fixed_crfs=args.fixed_crfs,
                budget_ratios=args.budget_ratios,
                ablation_limit=args.ablation_videos,
                token_budget=args.token_budget,
                lambda_tradeoff=args.lambda_tradeoff,
                quality_floor_crf=args.quality_floor,
                ffmpeg_bin=args.ffmpeg_bin,
                ffprobe_bin=args.ffprobe_bin,
            )
        )

    out_dir = os.path.abspath(args.output_dir or "storage/experiments/crf_study_v2")
    os.makedirs(out_dir, exist_ok=True)

    crf_list = sorted(list(set(args.crfs)))
    if args.include_crf35 and 35 not in crf_list:
        crf_list.append(35)
        crf_list.sort()

    # Collect execution queue
    queue: List[Tuple[str, str]] = []
    if args.input_video:
        queue.append((args.input_video, args.category))
    else:
        if args.talking_head:
            queue.append((args.talking_head, "talking_head"))
        if args.high_motion:
            queue.append((args.high_motion, "high_motion"))
        if args.screencast:
            queue.append((args.screencast, "screencast"))
        if args.multi_scene:
            queue.append((args.multi_scene, "multi_scene"))

    if not queue:
        parser.error(
            "No input video clips specified. Please provide at least one clip via "
            "--input-video <path> or the category flags (--talking-head, --high-motion, "
            "--screencast, --multi-scene)."
        )

    print("=" * 70)
    print("SMARTCOMPRESS / JASPER RESEARCH BENCHMARK RUNNER")
    print("=" * 70)
    print(f"Output Directory : {out_dir}")
    print(f"CRF Matrix       : {crf_list}")
    print(f"Budget Anchors   : {args.budget_factors}")
    print(f"Clip Queue ({len(queue)}):")
    for path, cat in queue:
        print(f"  [{cat.upper()}] {path}")
    print("=" * 70 + "\n")

    any_clip_failed = False
    for path, cat in queue:
        try:
            run_benchmark_for_clip(
                clip_path=path,
                category=cat,
                out_dir=out_dir,
                crf_list=crf_list,
                budget_factors=args.budget_factors,
                token_budget=args.token_budget,
                lambda_tradeoff=args.lambda_tradeoff,
                quality_floor_crf=args.quality_floor,
                ffmpeg_bin=args.ffmpeg_bin,
                ffprobe_bin=args.ffprobe_bin
            )
        except Exception as clip_err:
            any_clip_failed = True
            print(f"\n[ERROR] Benchmark execution failed for clip '{path}': {clip_err}")

    print("\n" + "=" * 70)
    if any_clip_failed:
        print("BENCHMARK COMPLETED WITH FAILURES (see CSV and reproducibility manifest for details).")
    else:
        print("ALL BENCHMARK RUNS COMPLETED SUCCESSFULLY.")
    print(f"Results CSV : {os.path.join(out_dir, 'jasper_comparison_results.csv')}")
    print(f"Manifest    : {os.path.join(out_dir, 'reproducibility_manifest.json')}")
    print("=" * 70)


if __name__ == "__main__":
    main()
