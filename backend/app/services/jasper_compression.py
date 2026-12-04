import os
import re
import time
import json
import asyncio
import subprocess
from typing import List, Dict, Any, Optional, Tuple
from ..config import settings
from ..utils.logger import logger
from ..utils.ffmpeg import (
    compute_bitrate_kbps,
    extract_metadata,
    get_encoder_environment,
    probe_format_info,
    probe_stream_path_metrics,
)


def _parse_timescale(time_base: Optional[str]) -> Optional[int]:
    if not time_base or "/" not in str(time_base):
        return None
    try:
        num, den = str(time_base).split("/", 1)
        den_val = int(den)
        if int(num) == 1 and den_val >= 1000:
            return den_val
    except Exception:
        pass
    return None


def probe_video_timescale(filepath: str) -> Optional[int]:
    """Reads video stream timebase denominator via ffprobe for exact segment timescale alignment."""
    cmd = [
        settings.ffprobe_path, "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=time_base",
        "-of", "csv=p=0",
        filepath,
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
    if res.returncode == 0:
        for line in res.stdout.splitlines():
            ts = _parse_timescale(line.strip())
            if ts:
                return ts
    return None


async def encode_segment(
    input_file: str,
    output_file: str,
    start_time: float,
    duration: float,
    crf: int,
    preset: str = "faster",
    codec: str = "libx264",
    has_audio: bool = True,
    end_time: Optional[float] = None,
    is_last_segment: bool = False,
    timescale: Optional[int] = None,
) -> List[str]:
    """
    Encodes an individual video segment with frame-accurate filter trimming and
    zero-based PTS reset so concatenated adaptive segments avoid boundary jumps.
    Checks FFmpeg return code explicitly and raises RuntimeError on failure.
    Returns the executed command argument list.
    """
    effective_end = end_time if end_time is not None else round(start_time + duration, 6)
    if is_last_segment:
        vf_expr = f"trim=start={start_time},setpts=PTS-STARTPTS"
        af_expr = f"atrim=start={start_time},asetpts=PTS-STARTPTS"
    else:
        vf_expr = f"trim=start={start_time}:end={effective_end},setpts=PTS-STARTPTS"
        af_expr = f"atrim=start={start_time}:end={effective_end},asetpts=PTS-STARTPTS"

    cmd = [
        settings.ffmpeg_path, "-nostdin", "-y",
        "-i", input_file,
        "-vf", vf_expr,
        "-c:v", codec,
        "-crf", str(crf),
        "-preset", preset,
    ]
    if has_audio:
        cmd.extend(["-af", af_expr, "-c:a", "aac", "-b:a", "128k"])
    else:
        cmd.append("-an")
    cmd.extend(["-pix_fmt", "yuv420p"])
    if timescale and timescale >= 1000:
        cmd.extend(["-video_track_timescale", str(timescale)])
    cmd.append(output_file)

    def _run():
        return subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)

    res = await asyncio.to_thread(_run)
    if res.returncode != 0:
        err = (res.stderr or "").strip()[-300:]
        logger.error(f"FFmpeg segment encode failed (exit {res.returncode}): {err}")
        raise RuntimeError(f"FFmpeg segment encode failed (exit code {res.returncode}): {err}")
    if not os.path.exists(output_file) or os.path.getsize(output_file) == 0:
        raise RuntimeError("Encoded segment file is missing or empty after exit 0.")
    return cmd


async def concatenate_segments(
    segment_files: List[str],
    output_file: str,
    temp_dir: str
) -> List[str]:
    """
    Concatenates compressed segments using FFmpeg concat demuxer to preserve exact AV sync and duration.
    Checks FFmpeg return code explicitly and raises RuntimeError on failure.
    Returns the executed command argument list.
    """
    concat_list_file = os.path.join(temp_dir, "jasper_concat_list.txt")
    with open(concat_list_file, "w", encoding="utf-8") as f:
        for seg_file in segment_files:
            normalized_path = os.path.abspath(seg_file).replace("\\", "/")
            f.write(f"file '{normalized_path}'\n")

    cmd = [
        settings.ffmpeg_path, "-nostdin", "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", concat_list_file,
        "-c", "copy",
        "-movflags", "+faststart",
        output_file
    ]

    def _run():
        return subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)

    res = await asyncio.to_thread(_run)
    if res.returncode != 0:
        err = (res.stderr or "").strip()[-300:]
        logger.error(f"FFmpeg concat failed (exit {res.returncode}): {err}")
        raise RuntimeError(f"FFmpeg concat failed (exit code {res.returncode}): {err}")
    if not os.path.exists(output_file) or os.path.getsize(output_file) == 0:
        raise RuntimeError("Concatenated output file is missing or empty after exit 0.")
    return cmd


def inspect_concat_boundary_delta(
    segment_files: List[str],
    final_output_path: str,
) -> Dict[str, Any]:
    """
    Traces packet-level size differences across concatenated adaptive segments.
    MP4 concat demuxing (-c copy) prepends in-band H.264 extradata (SPS=7, PPS=8,
    typically ~38 bytes) to transition boundary keyframes, which accounts for small
    packet-size deltas between standalone segment files and the concatenated stream.
    """
    if not segment_files or not os.path.exists(final_output_path):
        return {"verified": False, "boundary_delta_bytes": None, "note": "Missing files for boundary trace."}

    def _probe_packets(path: str) -> Optional[List[int]]:
        cmd = [
            settings.ffprobe_path, "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "packet=size",
            "-of", "csv=p=0",
            path,
        ]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
        if res.returncode != 0:
            return None
        sizes = []
        for line in res.stdout.splitlines():
            line = line.strip()
            if line:
                try:
                    sizes.append(int(line))
                except ValueError:
                    return None
        return sizes

    seg_packet_lists: List[List[int]] = []
    for seg in segment_files:
        pkts = _probe_packets(seg)
        if not pkts:
            return {"verified": False, "boundary_delta_bytes": None, "note": f"Could not probe packets for {os.path.basename(seg)}."}
        seg_packet_lists.append(pkts)

    final_pkts = _probe_packets(final_output_path)
    expected_count = sum(len(p) for p in seg_packet_lists)
    if not final_pkts or len(final_pkts) != expected_count:
        return {
            "verified": False,
            "boundary_delta_bytes": None,
            "note": f"Packet count mismatch: expected {expected_count}, got {len(final_pkts) if final_pkts else 0}.",
        }

    offset = 0
    boundary_deltas: List[int] = []
    for idx, pkts in enumerate(seg_packet_lists):
        if idx > 0:
            delta = final_pkts[offset] - pkts[0]
            boundary_deltas.append(delta)
        offset += len(pkts)

    total_delta = sum(boundary_deltas)
    return {
        "verified": True,
        "packet_count": expected_count,
        "boundary_deltas_bytes": boundary_deltas,
        "boundary_delta_bytes": total_delta,
        "note": (
            f"Verified {expected_count} packets across {len(seg_packet_lists)} segment(s); "
            f"boundary extradata delta = {total_delta} B (in-band SPS/PPS NAL headers)."
        ),
    }


async def compute_psnr_ssim(
    original_file: str,
    compressed_file: str,
    max_frames: Optional[int] = None
) -> Dict[str, Any]:
    """
    Computes real PSNR (dB) and SSIM scores between compressed and original video using FFmpeg.
    Keeps FFmpeg input argument order `-i compressed_file -i original_file` (distorted first,
    reference second) with `setpts=PTS-STARTPTS`, reference scaling, and `yuv420p` normalisation.

    Weighting:
    - Aggregate PSNR uses FFmpeg `psnr` filter's `average` across Y, U, and V planes
      (derived from total channel-averaged MSE across 4:2:0 Y/U/V samples).
    - Aggregate SSIM uses FFmpeg `ssim` filter's `All` composite score
      (ffmpeg weighted 0.8*Y + 0.1*U + 0.1*V).

    Returns a structured dict: `{"psnr_db", "ssim", "psnr_capped"}`.
    Sets `psnr_capped=True` when FFmpeg emits `inf` and `99.0` dB is substituted.
    """
    orig_meta = await extract_metadata(original_file)
    comp_meta = await extract_metadata(compressed_file)
    ref_w = int(orig_meta.get("width") or 0)
    ref_h = int(orig_meta.get("height") or 0)
    comp_w = int(comp_meta.get("width") or 0)
    comp_h = int(comp_meta.get("height") or 0)
    needs_scale = (ref_w > 0 and ref_h > 0) and (comp_w != ref_w or comp_h != ref_h)
    scale_filter = f",scale={ref_w}:{ref_h}:flags=bicubic" if needs_scale else ""
    lavfi = (
        f"[0:v]setpts=PTS-STARTPTS{scale_filter},format=yuv420p,split=2[da][db];"
        f"[1:v]setpts=PTS-STARTPTS{scale_filter},format=yuv420p,split=2[ra][rb];"
        f"[da][ra]psnr;[db][rb]ssim"
    )
    cmd = [
        settings.ffmpeg_path,
        "-nostdin",
        "-i", compressed_file,
        "-i", original_file,
        "-lavfi", lavfi,
    ]
    if max_frames is not None and max_frames > 0:
        cmd.extend(["-vframes", str(max_frames)])
    cmd.extend(["-f", "null", "-"])

    def _run():
        return subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)

    res = await asyncio.to_thread(_run)
    if res.returncode != 0:
        logger.warning(f"FFmpeg PSNR/SSIM computation failed (exit {res.returncode}): {(res.stderr or '').strip()[-250:]}")
        return {"psnr_db": None, "ssim": None, "psnr_capped": False}

    combined_output = (res.stderr or "") + "\n" + (res.stdout or "")

    psnr_match = re.search(r"PSNR.*?average:([\d\.]+|inf)", combined_output, re.IGNORECASE)
    if not psnr_match:
        psnr_match = re.search(r"average:([\d\.]+|inf)", combined_output, re.IGNORECASE)

    psnr: Optional[float] = None
    psnr_capped = False
    if psnr_match:
        raw_psnr = psnr_match.group(1).lower()
        if raw_psnr == "inf":
            psnr = 99.0
            psnr_capped = True
        else:
            psnr = round(float(raw_psnr), 2)

    ssim_match = re.search(r"SSIM.*?All:([\d\.]+)", combined_output, re.IGNORECASE)
    if not ssim_match:
        ssim_match = re.search(r"All:([\d\.]+)", combined_output, re.IGNORECASE)
    ssim: Optional[float] = round(float(ssim_match.group(1)), 4) if ssim_match else None

    return {"psnr_db": psnr, "ssim": ssim, "psnr_capped": psnr_capped}


async def compute_vmaf(
    original_file: str,
    compressed_file: str,
    max_frames: Optional[int] = None
) -> Dict[str, Any]:
    """
    Computes real VMAF score via FFmpeg libvmaf using `settings.vmaf_subsample`
    (default 1 = every frame) and `settings.vmaf_model`.
    Keeps FFmpeg input argument order `-i compressed_file -i original_file` with
    `setpts=PTS-STARTPTS`, resolution scaling, and `yuv420p` normalisation.
    Returns `{"vmaf": float|None, "vmaf_model": str, "vmaf_subsample": int}`.
    """
    threads = min(8, os.cpu_count() or 4)
    subsample = max(1, int(settings.vmaf_subsample))
    vmaf_model = str(settings.vmaf_model or "vmaf_v0.6.1")
    orig_meta = await extract_metadata(original_file)
    comp_meta = await extract_metadata(compressed_file)
    ref_w = int(orig_meta.get("width") or 0)
    ref_h = int(orig_meta.get("height") or 0)
    comp_w = int(comp_meta.get("width") or 0)
    comp_h = int(comp_meta.get("height") or 0)
    needs_scale = (ref_w > 0 and ref_h > 0) and (comp_w != ref_w or comp_h != ref_h)
    scale_filter = f",scale={ref_w}:{ref_h}:flags=bicubic" if needs_scale else ""
    lavfi = (
        f"[0:v]setpts=PTS-STARTPTS{scale_filter},format=yuv420p[d];"
        f"[1:v]setpts=PTS-STARTPTS{scale_filter},format=yuv420p[r];"
        f"[d][r]libvmaf=n_threads={threads}:n_subsample={subsample}:model=version={vmaf_model}"
    )
    cmd = [
        settings.ffmpeg_path,
        "-nostdin",
        "-i", compressed_file,
        "-i", original_file,
        "-lavfi", lavfi,
    ]
    if max_frames is not None and max_frames > 0:
        cmd.extend(["-vframes", str(max_frames)])
    cmd.extend(["-f", "null", "-"])

    def _run():
        return subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)

    res = await asyncio.to_thread(_run)
    if res.returncode != 0:
        logger.info(f"VMAF computation failed/unavailable (exit {res.returncode}).")
        return {"vmaf": None, "vmaf_model": vmaf_model, "vmaf_subsample": subsample}

    combined = (res.stderr or "") + "\n" + (res.stdout or "")
    vmaf_match = re.search(r"VMAF score:\s*([\d\.]+)", combined, re.IGNORECASE)
    if not vmaf_match:
        return {"vmaf": None, "vmaf_model": vmaf_model, "vmaf_subsample": subsample}
    return {
        "vmaf": round(float(vmaf_match.group(1)), 2),
        "vmaf_model": vmaf_model,
        "vmaf_subsample": subsample,
    }


async def calibrate_jasper_segments(
    input_file: str,
    candidates: List[Any],
    segments_raw: List[Dict[str, Any]],
    output_dir: str,
    calibration_crfs: Optional[List[int]] = None,
) -> Dict[Tuple[int, int], str]:
    """
    Calibrates per-segment rate-distortion curves by encoding each segment at
    multiple CRF probe values (default [22, 28, 34]), fitting log2(size) vs CRF,
    and caching probe MP4s so matching final CRFs can be reused without re-encoding.
    """
    from .jasper_optimizer import JasperOptimizer

    crfs = calibration_crfs or list(JasperOptimizer.DEFAULT_CALIBRATION_CRFS)
    cache_dir = os.path.join(output_dir, "calibration_cache")
    os.makedirs(cache_dir, exist_ok=True)

    orig_meta = await extract_metadata(input_file)
    has_audio = bool(orig_meta.get("audio_codec") and orig_meta.get("audio_codec") != "none")
    timescale = await asyncio.to_thread(probe_video_timescale, input_file)

    probe_sizes: Dict[int, Dict[int, int]] = {}
    probe_cache: Dict[Tuple[int, int], str] = {}
    total_segs = len(candidates)

    for idx, cand in enumerate(candidates):
        seg_id = cand.segment_id
        seg_meta = next((s for s in segments_raw if s["segment_id"] == seg_id), None)
        st = float(seg_meta["start_time"] if seg_meta else cand.start_time)
        et = float(seg_meta["end_time"] if seg_meta else cand.end_time)
        dur = float(seg_meta["duration"] if seg_meta else cand.duration)
        is_last = (idx == total_segs - 1)

        probe_sizes[seg_id] = {}
        for crf in crfs:
            probe_out = os.path.join(cache_dir, f"probe_seg_{seg_id}_crf{crf}.mp4")
            try:
                await encode_segment(
                    input_file=input_file,
                    output_file=probe_out,
                    start_time=st,
                    duration=dur,
                    crf=int(crf),
                    preset="faster",
                    codec="libx264",
                    has_audio=has_audio,
                    end_time=et,
                    is_last_segment=is_last,
                    timescale=timescale,
                )
                if os.path.exists(probe_out) and os.path.getsize(probe_out) > 0:
                    sz = os.path.getsize(probe_out)
                    probe_sizes[seg_id][int(crf)] = sz
                    probe_cache[(seg_id, int(crf))] = probe_out
            except Exception as probe_err:
                logger.warning(f"Calibration probe failed for seg {seg_id} crf={crf}: {probe_err}")

    JasperOptimizer.apply_calibration(candidates, probe_sizes)
    return probe_cache


async def compress_video_jasper(
    job_id: str,
    input_file: str,
    allocations: List[Dict[str, Any]],
    output_dir: str,
    budget_v_bytes: int,
    quality_floor_crf: int = 34,
    q_min_crf: int = 16,
    probe_cache: Optional[Dict[Tuple[int, int], str]] = None,
    adjust_to_budget: bool = True,
    compute_quality_metrics: bool = True,
) -> Dict[str, Any]:
    """
    Module 4: Adaptive per-segment video compression with audio-video synchronization
    preservation and closed-loop post-encode CRF budget tuning within +-5%.
    """
    import shutil

    t_start = time.perf_counter()
    os.makedirs(output_dir, exist_ok=True)
    temp_dir = os.path.join(output_dir, "jasper_temp_segments")
    os.makedirs(temp_dir, exist_ok=True)

    orig_meta = await extract_metadata(input_file)
    orig_duration = float(orig_meta.get("duration", 0.0) or 0.0)
    orig_fmt = await asyncio.to_thread(probe_format_info, input_file)
    orig_size = int(orig_fmt.get("size_bytes") or (os.stat(input_file).st_size if os.path.exists(input_file) else orig_meta.get("size", 1)))
    has_audio = bool(orig_meta.get("audio_codec") and orig_meta.get("audio_codec") != "none")
    timescale = await asyncio.to_thread(probe_video_timescale, input_file)

    cache = dict(probe_cache or {})
    total_segs = len(allocations)
    seg_records: List[Dict[str, Any]] = []
    segment_failures: List[str] = []
    command_lines: List[str] = []

    async def _encode_or_reuse(idx: int, alloc: Dict[str, Any], crf: int) -> Tuple[bool, str, str]:
        seg_id = alloc["segment_id"]
        st = float(alloc.get("start_time", 0.0))
        et = alloc.get("end_time")
        dur = float(alloc.get("duration", 2.0))
        seg_output = os.path.join(temp_dir, f"seg_{seg_id}_crf{crf}.mp4")

        cached_file = cache.get((seg_id, crf))
        if cached_file and os.path.exists(cached_file) and os.path.getsize(cached_file) > 0:
            if os.path.abspath(cached_file) != os.path.abspath(seg_output):
                shutil.copy2(cached_file, seg_output)
            return True, seg_output, ""

        try:
            cmd = await encode_segment(
                input_file=input_file,
                output_file=seg_output,
                start_time=st,
                duration=dur,
                crf=crf,
                preset="faster",
                codec="libx264",
                has_audio=has_audio,
                end_time=float(et) if et is not None else None,
                is_last_segment=(idx == total_segs - 1),
                timescale=timescale,
            )
            command_lines.append(" ".join(cmd))
            cache[(seg_id, crf)] = seg_output
            return True, seg_output, ""
        except Exception as exc:
            return False, seg_output, str(exc)

    # 1. Initial encode for each segment with optimizer-chosen q_i
    for idx, alloc in enumerate(allocations):
        crf = int(alloc.get("q_i", 26))
        success, seg_output, err_msg = await _encode_or_reuse(idx, alloc, crf)
        if success:
            seg_records.append({
                "idx": idx,
                "alloc": alloc,
                "crf": crf,
                "file": seg_output,
                "actual_bytes": os.path.getsize(seg_output),
                "initial_crf": crf,
                "calibrated_pred_bytes": int(alloc.get("s_i") or 0),
                "uncalibrated_pred_bytes": int(alloc.get("uncalibrated_s_i") or 0),
            })
        else:
            segment_failures.append(f"seg_{alloc['segment_id']}: {err_msg}")
            logger.warning(f"Segment {alloc['segment_id']} encode failed: {err_msg}")

    # 1b. Closed-loop budget adjustment: enforce compressed size <= budget_v_bytes
    # and bring total within <= 5% under budget when possible without breaching floor.
    tuning_iterations = 0
    mux_overhead_margin = max(512, total_segs * 1024)
    if adjust_to_budget and budget_v_bytes > 0 and len(seg_records) == total_segs and total_segs > 0:
        max_iters = max(6, total_segs * 4)
        for _ in range(max_iters):
            cur_total = sum(r["actual_bytes"] for r in seg_records) + mux_overhead_margin
            if cur_total > budget_v_bytes:
                ordered = sorted(
                    [r for r in seg_records if r["crf"] < quality_floor_crf],
                    key=lambda r: (float(r["alloc"].get("u_i", 0.5)) * (1.0 - float(r["alloc"].get("r_i", 0.0))), r["crf"]),
                )
                if not ordered:
                    break
                step = 2 if (cur_total > budget_v_bytes * 1.15) else 1
                changed = False
                for rec in ordered:
                    new_crf = min(quality_floor_crf, rec["crf"] + step)
                    if new_crf == rec["crf"]:
                        continue
                    ok, seg_out, _ = await _encode_or_reuse(rec["idx"], rec["alloc"], new_crf)
                    if ok:
                        new_sz = os.path.getsize(seg_out)
                        if new_sz < rec["actual_bytes"] or len(ordered) == 1:
                            rec["crf"] = new_crf
                            rec["file"] = seg_out
                            rec["actual_bytes"] = new_sz
                            rec["alloc"]["q_i"] = new_crf
                            tuning_iterations += 1
                            changed = True
                            break
                if not changed:
                    break
            elif cur_total < budget_v_bytes * 0.95:
                ordered = sorted(
                    [r for r in seg_records if r["crf"] > q_min_crf],
                    key=lambda r: float(r["alloc"].get("u_i", 0.5)) * (1.0 - float(r["alloc"].get("r_i", 0.0))),
                    reverse=True,
                )
                changed = False
                for rec in ordered:
                    new_crf = rec["crf"] - 1
                    ok, seg_out, _ = await _encode_or_reuse(rec["idx"], rec["alloc"], new_crf)
                    if ok:
                        new_sz = os.path.getsize(seg_out)
                        projected_total = (cur_total - mux_overhead_margin) - rec["actual_bytes"] + new_sz + mux_overhead_margin
                        if projected_total <= budget_v_bytes:
                            rec["crf"] = new_crf
                            rec["file"] = seg_out
                            rec["actual_bytes"] = new_sz
                            rec["alloc"]["q_i"] = new_crf
                            tuning_iterations += 1
                            changed = True
                            break
                if not changed:
                    break
            else:
                break

    encoded_files = [r["file"] for r in seg_records]
    actual_seg_sizes = [r["actual_bytes"] for r in seg_records]

    # 2. Concatenate segments (plus post-concat strict budget guard)
    final_output = os.path.join(output_dir, f"jasper_compressed_{job_id[:8]}.mp4")
    concat_ok = False
    concat_err = ""
    if encoded_files and len(encoded_files) == len(allocations):
        try:
            concat_cmd = await concatenate_segments(encoded_files, final_output, temp_dir)
            command_lines.append(" ".join(concat_cmd))
            concat_ok = True
        except Exception as concat_exc:
            concat_ok = False
            concat_err = str(concat_exc)
    elif encoded_files:
        concat_err = f"Only {len(encoded_files)}/{len(allocations)} segments succeeded."

    if (
        adjust_to_budget
        and concat_ok
        and budget_v_bytes > 0
        and os.path.exists(final_output)
        and len(seg_records) == total_segs
    ):
        for _ in range(max(2, total_segs * 2)):
            if os.path.getsize(final_output) <= budget_v_bytes:
                break
            ordered = sorted(
                [r for r in seg_records if r["crf"] < quality_floor_crf],
                key=lambda r: (float(r["alloc"].get("u_i", 0.5)) * (1.0 - float(r["alloc"].get("r_i", 0.0))), r["crf"]),
            )
            if not ordered:
                break
            bumped = False
            for rec in ordered:
                new_crf = rec["crf"] + 1
                ok, seg_out, _ = await _encode_or_reuse(rec["idx"], rec["alloc"], new_crf)
                if ok:
                    rec["crf"] = new_crf
                    rec["file"] = seg_out
                    rec["actual_bytes"] = os.path.getsize(seg_out)
                    rec["alloc"]["q_i"] = new_crf
                    tuning_iterations += 1
                    bumped = True
                    break
            if not bumped:
                break
            encoded_files = [r["file"] for r in seg_records]
            actual_seg_sizes = [r["actual_bytes"] for r in seg_records]
            try:
                concat_cmd = await concatenate_segments(encoded_files, final_output, temp_dir)
                command_lines.append(" ".join(concat_cmd))
                concat_ok = True
            except Exception as concat_exc:
                concat_ok = False
                concat_err = str(concat_exc)
                break

    segment_calibration: List[Dict[str, Any]] = []
    for r in seg_records:
        act = r["actual_bytes"]
        cal_pred = r["calibrated_pred_bytes"]
        uncal_pred = r["uncalibrated_pred_bytes"]
        segment_calibration.append({
            "segment_id": r["alloc"]["segment_id"],
            "initial_crf": r["initial_crf"],
            "final_crf": r["crf"],
            "uncalibrated_pred_bytes": uncal_pred,
            "calibrated_pred_bytes": cal_pred,
            "estimated_bytes": cal_pred,
            "actual_bytes": act,
            "measured_bytes": act,
            "error_pct": round(((act - cal_pred) / cal_pred) * 100.0, 2) if (cal_pred > 0 and act > 0) else 0.0,
            "uncalibrated_error_pct": round(((uncal_pred - act) / act) * 100.0, 2) if (act > 0 and uncal_pred > 0) else 0.0,
            "calibrated_error_pct": round(((cal_pred - act) / act) * 100.0, 2) if (act > 0 and cal_pred > 0) else 0.0,
        })

    fallback_used = False
    fallback_reason = ""
    execution_path = "ADAPTIVE_CONCAT"

    # Fallback to single-pass if segment encoding or concatenation failed
    if not concat_ok or not os.path.exists(final_output) or os.path.getsize(final_output) == 0:
        fallback_used = True
        execution_path = "SINGLE_PASS_FALLBACK"
        fallback_reason = concat_err or "; ".join(segment_failures) or "Concatenation produced no valid output."
        logger.warning(f"JASPER job {job_id}: Using SINGLE_PASS_FALLBACK ({fallback_reason})")

        avg_crf = int(sum(a.get("q_i", 26) for a in allocations) / max(1, len(allocations)))
        cmd = [
            settings.ffmpeg_path, "-nostdin", "-y",
            "-i", input_file,
            "-c:v", "libx264",
            "-crf", str(avg_crf),
            "-preset", "faster",
        ]
        if has_audio:
            cmd.extend(["-c:a", "aac", "-b:a", "128k"])
        else:
            cmd.append("-an")
        cmd.extend([
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            final_output
        ])
        command_lines.append(" ".join(cmd))

        fb_res = await asyncio.to_thread(
            subprocess.run, cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False
        )
        if fb_res.returncode != 0 or not os.path.exists(final_output) or os.path.getsize(final_output) == 0:
            raise RuntimeError(
                f"JASPER single-pass fallback failed (exit {fb_res.returncode}): {(fb_res.stderr or '').strip()[-300:]}"
            )

    encode_time_sec = round(time.perf_counter() - t_start, 2)
    comp_fmt = await asyncio.to_thread(probe_format_info, final_output)
    compressed_size = int(comp_fmt.get("size_bytes") or os.stat(final_output).st_size)
    comp_meta = await extract_metadata(final_output)
    comp_duration = float(comp_meta.get("duration", orig_duration) or orig_duration)

    boundary_trace = (
        await asyncio.to_thread(inspect_concat_boundary_delta, encoded_files, final_output)
        if not fallback_used
        else {"verified": False, "boundary_delta_bytes": None, "note": "Single-pass fallback executed."}
    )
    path_metrics = await asyncio.to_thread(probe_stream_path_metrics, input_file, final_output)
    orig_fps = float(orig_meta.get("fps") or comp_meta.get("fps") or 30.0)
    drift_limit = max(0.05, 1.5 / max(1.0, orig_fps))
    pts_drift = path_metrics.get("pts_drift_s")
    path_verified = (
        (not fallback_used)
        and bool(boundary_trace.get("verified"))
        and bool(path_metrics.get("frame_count_match"))
        and pts_drift is not None
        and float(pts_drift) <= drift_limit
    )

    # 3. Calculate metrics
    size_reduction_pct = 0.0
    is_larger = False
    larger_explanation = ""
    if orig_size > 0:
        size_reduction_pct = round(((orig_size - compressed_size) / orig_size) * 100.0, 2)
        if size_reduction_pct < 0:
            is_larger = True
            larger_explanation = (
                f"The compressed file ({compressed_size / 1_000_000:.2f} MB) is larger than the original "
                f"({orig_size / 1_000_000:.2f} MB). This occurs when the input file is already heavily compressed, "
                f"or when high-fidelity preservation settings exceed the input's original sparse bitrate."
            )

    duration_preserved = abs(orig_duration - comp_duration) < 0.5
    if compute_quality_metrics:
        psnr_res = await compute_psnr_ssim(input_file, final_output)
        vmaf_res = await compute_vmaf(input_file, final_output)
    else:
        psnr_res = {"psnr_db": None, "ssim": None, "psnr_capped": False}
        vmaf_res = {"vmaf": None, "vmaf_model": settings.vmaf_model, "vmaf_subsample": settings.vmaf_subsample}
    psnr = psnr_res.get("psnr_db")
    ssim = psnr_res.get("ssim")
    psnr_capped = bool(psnr_res.get("psnr_capped", False))
    vmaf = vmaf_res.get("vmaf")
    vmaf_model = vmaf_res.get("vmaf_model")
    vmaf_subsample = vmaf_res.get("vmaf_subsample")

    total_estimated_bytes = sum(int(r["calibrated_pred_bytes"] or r["uncalibrated_pred_bytes"] or 0) for r in seg_records)
    size_estimate_error_pct = (
        round(((compressed_size - total_estimated_bytes) / total_estimated_bytes) * 100.0, 2)
        if total_estimated_bytes > 0
        else 0.0
    )
    env_info = get_encoder_environment()

    orig_bitrate_kbps = compute_bitrate_kbps(orig_meta, orig_size, orig_duration)
    out_bitrate_kbps = compute_bitrate_kbps(comp_meta, compressed_size, comp_duration)

    crfs = [int(a.get("q_i", 26)) for a in allocations] if allocations else [26]
    crf_summary = (
        f"Adaptive (CRF {min(crfs)}-{max(crfs)})" if min(crfs) != max(crfs) else f"CRF {crfs[0]}"
    )

    budget_met = compressed_size <= budget_v_bytes
    budget_warning = ""
    if not budget_met:
        excess_mb = (compressed_size - budget_v_bytes) / 1_000_000
        budget_warning = (
            f"The final output ({compressed_size / 1_000_000:.2f} MB) exceeds the requested budget "
            f"({budget_v_bytes / 1_000_000:.2f} MB) by {excess_mb:.2f} MB. "
            f"Quality floor CRF {quality_floor_crf} was maintained to prevent visual breakdown."
        )

    return {
        "compressed_filepath": final_output,
        "compressed_filename": os.path.basename(final_output),
        "original_size_bytes": orig_size,
        "compressed_size_bytes": compressed_size,
        "estimated_bytes": total_estimated_bytes,
        "measured_bytes": compressed_size,
        "size_estimate_error_pct": size_estimate_error_pct,
        "original_size_formatted": f"{orig_size / 1_000_000:.2f} MB" if orig_size >= 1_000_000 else f"{orig_size / 1_000:.1f} KB",
        "compressed_size_formatted": f"{compressed_size / 1_000_000:.2f} MB" if compressed_size >= 1_000_000 else f"{compressed_size / 1_000:.1f} KB",
        "size_reduction_pct": size_reduction_pct,
        "is_larger": is_larger,
        "larger_explanation": larger_explanation,
        "original_duration": orig_duration,
        "compressed_duration": comp_duration,
        "duration_preserved": duration_preserved,
        "psnr_db": psnr,
        "ssim_score": ssim,
        "psnr_capped": psnr_capped,
        "vmaf_score": vmaf,
        "vmaf_model": vmaf_model,
        "vmaf_subsample": vmaf_subsample,
        "original_bitrate_kbps": orig_bitrate_kbps,
        "output_bitrate_kbps": out_bitrate_kbps,
        "encode_time_sec": encode_time_sec,
        "crf_used": crf_summary,
        "compression_mode": "adaptive_fallback" if fallback_used else "adaptive_jasper",
        "execution_path": execution_path,
        "path_verified": path_verified,
        "path_metrics": path_metrics,
        "fallback_used": fallback_used,
        "fallback_reason": fallback_reason,
        "boundary_trace": boundary_trace,
        "budget_v_bytes": budget_v_bytes,
        "budget_met": budget_met,
        "budget_warning": budget_warning,
        "segment_calibration": segment_calibration,
        "budget_tuning_iterations": tuning_iterations,
        "compressed_metadata": comp_meta,
        "environment": {
            "ffmpeg_version": env_info.get("ffmpeg_version"),
            "libx264_version": env_info.get("x264_version"),
            "vmaf_model": vmaf_model,
            "vmaf_subsample": vmaf_subsample,
            "preset": "faster",
            "command_lines": command_lines,
            "cpu_model": env_info.get("cpu_model"),
            "os": env_info.get("os"),
        },
    }
