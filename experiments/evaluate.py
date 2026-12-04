"""
Multi-video compression, size-matched Fixed CRF baseline, token-budget QA,
human-gradable answer logging, summary statistics, and manifest generator.

Usage:
    python experiments/evaluate.py --videos path/to/video.mp4 --budget-ratio 0.55 --token-budgets 200 800 2000
    python experiments/evaluate.py --video-dir path/to/folder --budget-ratio 0.75
"""
import argparse
import asyncio
import csv
import datetime
import glob
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import settings
from app.services.jasper_analyzer import analyze_video_jasper, populate_segment_contexts
from app.services.jasper_compression import (
    calibrate_jasper_segments,
    compress_video_jasper,
    compute_psnr_ssim,
    compute_vmaf,
)
from app.services.jasper_context_store import JasperContextStore
from app.services.jasper_eval import JasperEvaluator
from app.services.jasper_optimizer import JasperOptimizer
from app.services.jasper_qa_recovery import (
    JasperQARecoveryEngine,
    STANDARD_QA_MODEL,
    STANDARD_QA_PROMPT_TEMPLATE,
    grade_qa_answer,
    load_qa_ground_truth,
)
from app.services.result_validation import validate_video_result
from app.utils.ffmpeg import compute_bitrate_kbps, extract_metadata

def _to_repo_relpath(path: str) -> str:
    try:
        rel = os.path.relpath(os.path.abspath(path), str(REPO_ROOT))
        if not rel.startswith(".."):
            return rel.replace("\\", "/")
    except Exception:
        pass
    return os.path.basename(str(path))
    "video_filename",
    "video_path",
    "status",
    "resolution",
    "frame_count",
    "fps",
    "duration_s",
    "has_audio",
    "original_size_bytes",
    "original_size_mb",
    "method",
    "compression_mode",
    "crf_used",
    "budget_ratio",
    "requested_budget_bytes",
    "requested_budget_mb",
    "compressed_size_bytes",
    "compressed_size_mb",
    "size_diff_vs_jasper_pct",
    "size_reduction_pct",
    "compression_ratio",
    "original_bitrate_kbps",
    "output_bitrate_kbps",
    "psnr_db",
    "ssim",
    "vmaf",
    "encode_time_sec",
    "execution_path",
    "path_verified",
    "fallback_used",
    "fallback_reason",
    "boundary_delta_bytes",
    "budget_met",
    "validation_status",
    "quality_threshold_passed",
    "calibration_used",
    "budget_tuning_iterations",
    "segment_pred_vs_actual",
    "tokens_budget",
    "tokens_used",
    "segment_crfs",
    "segment_tokens",
    "qa_model",
    "qa_questions_count",
    "qa_context_only_correct",
    "qa_context_only_partly",
    "qa_context_only_wrong",
    "qa_context_only_accuracy_pct",
    "qa_recovery_correct",
    "qa_recovery_partly",
    "qa_recovery_wrong",
    "qa_total",
    "qa_recovery_accuracy_pct",
    "qa_confidence_pct",
    "qa_avg_latency_ms",
    "qa_source_recoveries",
    "error_reason",
]

QA_ANSWERS_HEADERS = [
    "video_filename",
    "budget_ratio",
    "token_budget",
    "condition",
    "qa_model",
    "question_idx",
    "question",
    "correct_answer",
    "tier_used",
    "source_recovery_triggered",
    "answer_text",
    "latency_ms",
    "confidence",
    "auto_grade",
    "human_grade",
    "auto_human_agree",
]

SUMMARY_HEADERS = [
    "budget_ratio",
    "videos_total",
    "videos_succeeded",
    "videos_failed",
    "avg_size_diff_pct",
    "avg_psnr_diff_db",
    "avg_ssim_diff",
    "avg_vmaf_diff",
    "jasper_wins_vmaf",
    "fixed_wins_vmaf",
    "ties_vmaf",
    "jasper_wins_psnr",
    "fixed_wins_psnr",
    "ties_psnr",
]


def discover_videos(explicit_videos: Optional[List[str]], video_dir: Optional[str]) -> List[str]:
    found: List[str] = []
    if explicit_videos:
        for v in explicit_videos:
            if os.path.isfile(v):
                found.append(os.path.abspath(v))
    if video_dir and os.path.isdir(video_dir):
        for ext in ("*.mp4", "*.mkv", "*.mov", "*.webm", "*.avi"):
            found.extend(sorted(glob.glob(os.path.join(video_dir, ext))))
    if not found:
        job_inputs = sorted(glob.glob(str(REPO_ROOT / "storage" / "jobs" / "*" / "input.*")))
        found.extend([p for p in job_inputs if os.path.isfile(p)])
        default_test = BACKEND_DIR / "test_video.mp4"
        if default_test.is_file():
            found.append(str(default_test))
    seen = set()
    unique: List[str] = []
    for p in found:
        ap = os.path.abspath(p)
        if ap not in seen:
            seen.add(ap)
            unique.append(ap)
    return unique


def probe_stream_stats(filepath: str) -> Dict[str, Any]:
    """Probes exact resolution, decoded/container frame count, fps, and audio presence."""
    cmd = [
        settings.ffprobe_path, "-v", "error",
        "-select_streams", "v:0",
        "-count_packets",
        "-show_entries", "stream=width,height,nb_frames,nb_read_packets,r_frame_rate,avg_frame_rate",
        "-of", "json",
        filepath,
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"ffprobe failed for {filepath}: {(res.stderr or '').strip()[-200:]}")
    streams = json.loads(res.stdout or "{}").get("streams", [])
    if not streams:
        raise RuntimeError(f"No video stream found in {filepath}")
    st = streams[0]
    w = int(st.get("width") or 0)
    h = int(st.get("height") or 0)
    raw_frames = st.get("nb_frames") or st.get("nb_read_packets") or "0"
    frame_count = int(raw_frames)
    fps_str = st.get("avg_frame_rate") or st.get("r_frame_rate") or "0/1"
    fps_val = 0.0
    if "/" in str(fps_str):
        num, den = str(fps_str).split("/", 1)
        if float(den) > 0:
            fps_val = round(float(num) / float(den), 3)
    else:
        fps_val = round(float(fps_str or 0), 3)
    return {
        "width": w,
        "height": h,
        "resolution": f"{w}x{h}",
        "frame_count": frame_count,
        "fps": fps_val,
    }


def verify_stream_parity(orig_stats: Dict[str, Any], out_path: str, label: str) -> Dict[str, Any]:
    """Prints resolution/frame count/fps for original vs output and stops with error if they differ."""
    out_stats = probe_stream_stats(out_path)
    print(
        f"    [Parity:{label}] orig=({orig_stats['resolution']}, {orig_stats['frame_count']} frames, {orig_stats['fps']} fps) "
        f"| out=({out_stats['resolution']}, {out_stats['frame_count']} frames, {out_stats['fps']} fps)",
        flush=True,
    )
    if orig_stats["width"] != out_stats["width"] or orig_stats["height"] != out_stats["height"]:
        raise RuntimeError(
            f"Resolution mismatch on {label}: orig={orig_stats['resolution']} vs out={out_stats['resolution']}"
        )
    if orig_stats["frame_count"] != out_stats["frame_count"]:
        raise RuntimeError(
            f"Frame count mismatch on {label}: orig={orig_stats['frame_count']} vs out={out_stats['frame_count']}"
        )
    if abs(orig_stats["fps"] - out_stats["fps"]) > 0.15:
        raise RuntimeError(
            f"FPS mismatch on {label}: orig={orig_stats['fps']} vs out={out_stats['fps']}"
        )
    return out_stats


async def encode_fixed_crf_once(
    input_path: str,
    output_path: str,
    crf: float,
    has_audio: bool,
) -> Tuple[int, float]:
    crf_str = f"{crf:.2f}".rstrip("0").rstrip(".") if isinstance(crf, float) else str(crf)
    cmd = [
        settings.ffmpeg_path, "-nostdin", "-y",
        "-i", input_path,
        "-c:v", "libx264",
        "-crf", crf_str,
        "-preset", "faster",
    ]
    if has_audio:
        cmd.extend(["-c:a", "aac", "-b:a", "128k"])
    else:
        cmd.append("-an")
    cmd.extend(["-pix_fmt", "yuv420p", "-movflags", "+faststart", output_path])

    t0 = time.time()
    proc = await asyncio.to_thread(
        subprocess.run, cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False
    )
    elapsed = round(time.time() - t0, 2)
    if proc.returncode != 0 or not os.path.isfile(output_path) or os.path.getsize(output_path) == 0:
        raise RuntimeError(
            f"Fixed CRF-{crf_str} FFmpeg failed (exit {proc.returncode}): {(proc.stderr or '').strip()[-300:]}"
        )
    return os.path.getsize(output_path), elapsed


async def find_size_matched_fixed_crf(
    input_path: str,
    work_dir: str,
    stem: str,
    target_bytes: int,
    orig_meta: Dict[str, Any],
    orig_stats: Dict[str, Any],
    budget_ratio: float,
    crf_min: float = 14.0,
    crf_max: float = 38.0,
) -> Dict[str, Any]:
    """
    Searches over `-crf` (supporting decimals via bisection) to find the Fixed CRF encode
    whose output size is closest to JASPER-AW's compressed_size_bytes (target <= 2% delta).
    """
    has_audio = bool(orig_meta.get("audio_codec") and orig_meta.get("audio_codec") != "none")
    tested: Dict[float, Tuple[int, float, str]] = {}

    async def _probe(crf_val: float) -> Tuple[int, float, str]:
        key = round(crf_val, 2)
        if key in tested:
            return tested[key]
        out_fp = os.path.join(work_dir, f"{stem}_r{budget_ratio}_fixed_crf{key}.mp4")
        sz, dt = await encode_fixed_crf_once(input_path, out_fp, key, has_audio)
        tested[key] = (sz, dt, out_fp)
        return sz, dt, out_fp

    lo, hi = crf_min, crf_max
    best_crf = 26.0
    best_diff = float("inf")

    for step_idx in range(8):
        mid = round((lo + hi) / 2.0, 2)
        if step_idx < 4:
            mid = float(round(mid))
        sz, _, _ = await _probe(mid)
        rel_diff = abs(sz - target_bytes) / float(max(1, target_bytes))
        if rel_diff < best_diff:
            best_diff = rel_diff
            best_crf = mid
        print(
            f"    [Fixed-Match step {step_idx+1}] crf={mid} -> {sz:,} B (target={target_bytes:,} B, diff={((sz-target_bytes)/max(1,target_bytes))*100:+.2f}%)",
            flush=True,
        )
        if rel_diff <= 0.015:
            break
        # Larger CRF => smaller file
        if sz > target_bytes:
            lo = mid
        else:
            hi = mid
        if (hi - lo) < 0.05:
            break

    comp_bytes, encode_time_sec, output_path = tested[best_crf]
    out_stats = verify_stream_parity(orig_stats, output_path, f"Fixed CRF {best_crf}")
    orig_bytes = os.path.getsize(input_path)
    comp_meta = await extract_metadata(output_path)
    psnr_res = await compute_psnr_ssim(input_path, output_path)
    vmaf_res = await compute_vmaf(input_path, output_path)
    psnr_db = psnr_res.get("psnr_db")
    ssim_score = psnr_res.get("ssim")
    psnr_capped = bool(psnr_res.get("psnr_capped", False))
    vmaf_score = vmaf_res.get("vmaf")
    vmaf_model = vmaf_res.get("vmaf_model")
    vmaf_subsample = vmaf_res.get("vmaf_subsample")

    reduction_pct = round(((orig_bytes - comp_bytes) / orig_bytes) * 100.0, 2) if orig_bytes > 0 else 0.0
    duration = float(comp_meta.get("duration") or orig_meta.get("duration") or 0.0)
    orig_dur = float(orig_meta.get("duration") or 0.0)
    orig_kbps = compute_bitrate_kbps(orig_meta, orig_bytes, orig_dur)
    out_kbps = compute_bitrate_kbps(comp_meta, comp_bytes, duration)
    size_diff_pct = round(((comp_bytes - target_bytes) / float(max(1, target_bytes))) * 100.0, 2)

    crf_label = f"{best_crf:.2f}".rstrip("0").rstrip(".")
    validation = validate_video_result(
        original_path=input_path,
        output_path=output_path,
        original_metadata=orig_meta,
        output_metadata=comp_meta,
        original_size_bytes=orig_bytes,
        output_size_bytes=comp_bytes,
        reported_size_reduction_pct=reduction_pct,
        psnr_db=psnr_db,
        ssim=ssim_score,
        vmaf=vmaf_score,
        psnr_capped=psnr_capped,
        vmaf_model=vmaf_model,
        vmaf_subsample=vmaf_subsample,
        original_bitrate_kbps=orig_kbps,
        output_bitrate_kbps=out_kbps,
        encode_time_sec=encode_time_sec,
        crf_used=crf_label,
        compression_mode="fixed_crf_matched",
        execution_path="FIXED_CRF",
        path_verified=True,
        fallback_used=False,
    )

    return {
        "method": "Fixed CRF (size-matched)",
        "compression_mode": "fixed_crf_matched",
        "crf_used": f"CRF {crf_label}",
        "budget_ratio": budget_ratio,
        "requested_budget_bytes": target_bytes,
        "compressed_size_bytes": comp_bytes,
        "size_diff_vs_jasper_pct": size_diff_pct,
        "size_reduction_pct": reduction_pct,
        "compression_ratio": round(orig_bytes / max(1, comp_bytes), 2),
        "original_bitrate_kbps": orig_kbps,
        "output_bitrate_kbps": out_kbps,
        "psnr_db": psnr_db,
        "ssim": ssim_score,
        "vmaf": vmaf_score,
        "encode_time_sec": encode_time_sec,
        "execution_path": "FIXED_CRF",
        "path_verified": True,
        "fallback_used": False,
        "fallback_reason": "none",
        "boundary_delta_bytes": 0,
        "budget_met": bool(comp_bytes <= target_bytes),
        "validation": validation,
        "calibration_used": False,
        "budget_tuning_iterations": 0,
        "segment_calibration": [],
        "tokens_budget": 0,
        "tokens_used": 0,
        "segment_crfs": [best_crf],
        "segment_tokens": [0],
        "frame_count": out_stats["frame_count"],
        "fps": out_stats["fps"],
    }


async def run_qa_matrix(
    video_path: str,
    compressed_filepath: str,
    orig_bytes: int,
    compressed_bytes: int,
    duration: float,
    psnr_db: Optional[float],
    ssim_score: Optional[float],
    scaled_budget_bytes: int,
    lambda_tradeoff: float,
    quality_floor_crf: int,
    analysis: Dict[str, Any],
    base_allocations: List[Dict[str, Any]],
    token_budgets: List[int],
    budget_ratio: float,
    qa_csv_path: str,
    qa_model: str,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """
    Evaluates QA under both `stored_context_only` and `recovery_enabled` conditions
    for each token budget (`B_t`), returning primary summary and all answer rows.
    """
    gt_rows = load_qa_ground_truth(qa_csv_path, os.path.basename(video_path))
    questions = [r["question"] for r in gt_rows] if gt_rows else list(JasperEvaluator.BENCHMARK_QUESTIONS)
    stem = Path(video_path).stem
    caption_cache: Dict[Tuple[int, int], Tuple[str, List[str]]] = {}
    answer_rows: List[Dict[str, Any]] = []
    summaries_by_bt: Dict[int, Dict[str, Any]] = {}

    for bt in token_budgets:
        opt_bt = JasperOptimizer(q_floor=quality_floor_crf, lambda_tradeoff=lambda_tradeoff).optimize(
            analysis["segment_candidates"], B_v=scaled_budget_bytes, B_t=bt
        )
        bt_allocs = opt_bt["allocations"]
        raw_segs = analysis["segments"]
        # Preserve physical CRF q_i chosen for the video encode while varying z_i / tier for token budget B_t
        for alloc in bt_allocs:
            orig_phys = next((a for a in base_allocations if a["segment_id"] == alloc["segment_id"]), None)
            if orig_phys:
                alloc["q_i"] = orig_phys["q_i"]
            match = next((s for s in raw_segs if s["segment_id"] == alloc["segment_id"]), None)
            if match:
                alloc["start_time"] = match["start_time"]
                alloc["end_time"] = match["end_time"]
                alloc["duration"] = match["duration"]
                alloc["start_formatted"] = match.get("start_formatted", "")
                alloc["end_formatted"] = match.get("end_formatted", "")
                alloc["title"] = match.get("title", "")
                alloc["keyframe_path"] = match.get("keyframe_path", "")

        print(f"    [QA B_t={bt}] Populating token-capped segment contexts (z_i={[a['z_i'] for a in bt_allocs]}, tiers={[a['tier'] for a in bt_allocs]})...", flush=True)
        await populate_segment_contexts(bt_allocs, model_name=qa_model, caption_cache=caption_cache)

        qa_job_id = f"eval_{stem}_bt{bt}_{int(time.time())}"
        JasperContextStore.save_job_context(
            job_id=qa_job_id,
            original_filepath=video_path,
            compressed_filepath=compressed_filepath,
            total_duration=duration,
            original_size=orig_bytes,
            compressed_size=compressed_bytes,
            psnr=psnr_db or 0.0,
            ssim=ssim_score or 0.0,
            budget_v=scaled_budget_bytes,
            budget_t=bt,
            total_tokens=opt_bt["total_context_tokens"],
            lambda_tradeoff=lambda_tradeoff,
            segments=bt_allocs,
        )

        cond_stats: Dict[str, Dict[str, Any]] = {}
        for cond in ("stored_context_only", "recovery_enabled"):
            grades, confs, lats = [], [], []
            rec_count = 0
            for q_idx, q_text in enumerate(questions):
                res = await JasperQARecoveryEngine.answer_question(
                    qa_job_id, q_text, model_name=qa_model, recovery_mode=cond
                )
                if res.get("source_recovery_triggered"):
                    rec_count += 1
                confs.append(float(res.get("confidence", 0.0)) * 100.0)
                lats.append(float(res.get("latency_ms", 0.0)))
                ref_ans = gt_rows[q_idx]["correct_answer"] if gt_rows else ""
                graded = grade_qa_answer(res.get("answer", ""), ref_ans) if gt_rows else {"grade": "not measured", "score": 0.0}
                grades.append(graded)

                answer_rows.append({
                    "video_filename": os.path.basename(video_path),
                    "budget_ratio": budget_ratio,
                    "token_budget": bt,
                    "condition": cond,
                    "qa_model": res.get("model_used", qa_model),
                    "question_idx": q_idx + 1,
                    "question": q_text,
                    "correct_answer": ref_ans,
                    "tier_used": res.get("tier_used", ""),
                    "source_recovery_triggered": bool(res.get("source_recovery_triggered")),
                    "answer_text": res.get("answer", ""),
                    "latency_ms": res.get("latency_ms", 0.0),
                    "confidence": res.get("confidence", 0.0),
                    "auto_grade": graded["grade"],
                    "human_grade": "",
                    "auto_human_agree": "",
                })
                print(
                    f"      [{cond} B_t={bt} Q{q_idx+1}] tier={res.get('tier_used')} rec={res.get('source_recovery_triggered')} "
                    f"grade={graded['grade']} ({res.get('latency_ms')}ms): {res.get('answer', '')[:85]}",
                    flush=True,
                )

            q_total = len(gt_rows) if gt_rows else 0
            c_cnt = sum(1 for g in grades if g["grade"] == "correct") if gt_rows else "not measured"
            p_cnt = sum(1 for g in grades if g["grade"] == "partly_correct") if gt_rows else "not measured"
            w_cnt = sum(1 for g in grades if g["grade"] == "wrong") if gt_rows else "not measured"
            acc_pct = round((sum(g["score"] for g in grades) / q_total) * 100.0, 1) if gt_rows and q_total > 0 else "not measured"
            cond_stats[cond] = {
                "correct": c_cnt,
                "partly": p_cnt,
                "wrong": w_cnt,
                "total": q_total if q_total > 0 else "not measured",
                "accuracy_pct": acc_pct,
                "confidence_pct": round(sum(confs) / max(1, len(confs)), 1),
                "latency_ms": round(sum(lats) / max(1, len(lats)), 1),
                "recoveries": rec_count,
            }

        summaries_by_bt[bt] = {
            "model": qa_model,
            "count": len(questions),
            "tokens_used": opt_bt["total_context_tokens"],
            "segment_tokens": [a.get("z_i") for a in bt_allocs],
            "context_only": cond_stats["stored_context_only"],
            "recovery": cond_stats["recovery_enabled"],
        }

    # Primary QA summary uses middle token budget (or last available) for main CSV row
    primary_bt = 800 if 800 in summaries_by_bt else token_budgets[-1]
    return summaries_by_bt[primary_bt], answer_rows


async def evaluate_video(
    video_path: str,
    budget_ratio: float,
    token_budgets: List[int],
    quality_floor_crf: int,
    lambda_tradeoff: float,
    work_dir: str,
    qa_csv_path: str,
    qa_model: str,
    calibrate: bool = True,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    orig_meta = await extract_metadata(video_path)
    orig_stats = probe_stream_stats(video_path)
    orig_bytes = os.path.getsize(video_path)
    duration = float(orig_meta.get("duration") or 10.0)
    has_audio = bool(orig_meta.get("audio_codec") and orig_meta.get("audio_codec") != "none")
    stem = Path(video_path).stem

    # 1. JASPER-AW Adaptive run first so Fixed CRF can match JASPER-AW's output byte size fairly
    scaled_budget_bytes = JasperOptimizer.scale_budget_for_video(orig_bytes, target_ratio=budget_ratio)
    primary_bt = 800 if 800 in token_budgets else token_budgets[-1]
    print(f"    [JASPER-AW] Analyzing video (budget_ratio={budget_ratio}, budget={scaled_budget_bytes:,} B, audio={has_audio})...", flush=True)
    kf_dir = os.path.join(work_dir, f"{stem}_r{budget_ratio}_jasper_kf")
    out_dir = os.path.join(work_dir, f"{stem}_r{budget_ratio}_jasper_out")

    analysis = await analyze_video_jasper(
        job_id=f"eval_{stem}",
        filepath=video_path,
        total_bytes=orig_bytes,
        duration=duration,
        output_dir=kf_dir,
    )

    probe_cache = None
    if calibrate:
        print(f"    [JASPER-AW] Calibrating {len(analysis['segment_candidates'])} segments across CRFs {JasperOptimizer.DEFAULT_CALIBRATION_CRFS}...", flush=True)
        probe_cache = await calibrate_jasper_segments(
            input_file=video_path,
            candidates=analysis["segment_candidates"],
            segments_raw=analysis["segments"],
            output_dir=os.path.join(work_dir, f"{stem}_r{budget_ratio}_cal"),
        )

    optimizer = JasperOptimizer(q_floor=quality_floor_crf, lambda_tradeoff=lambda_tradeoff)
    opt_res = optimizer.optimize(analysis["segment_candidates"], B_v=scaled_budget_bytes, B_t=primary_bt)

    allocations = opt_res["allocations"]
    raw_segments = analysis["segments"]
    for alloc in allocations:
        match = next((s for s in raw_segments if s["segment_id"] == alloc["segment_id"]), None)
        if match:
            alloc["start_time"] = match["start_time"]
            alloc["end_time"] = match["end_time"]
            alloc["duration"] = match["duration"]
            alloc["start_formatted"] = match.get("start_formatted", "")
            alloc["end_formatted"] = match.get("end_formatted", "")
            alloc["title"] = match.get("title", "")
            alloc["keyframe_path"] = match.get("keyframe_path", "")

    print(f"    [JASPER-AW] Compressing {len(allocations)} segments (initial CRFs={[a['q_i'] for a in allocations]})...", flush=True)
    comp_res = await compress_video_jasper(
        job_id=f"eval_{stem}",
        input_file=video_path,
        allocations=allocations,
        output_dir=out_dir,
        budget_v_bytes=scaled_budget_bytes,
        quality_floor_crf=quality_floor_crf,
        probe_cache=probe_cache,
        adjust_to_budget=True,
    )

    jasper_out_stats = verify_stream_parity(orig_stats, comp_res["compressed_filepath"], "JASPER-AW")
    for sc in comp_res.get("segment_calibration", []):
        print(
            f"      Seg {sc['segment_id']} (CRF {sc['final_crf']}): uncal={sc['uncalibrated_pred_bytes']:,} B | "
            f"cal={sc['calibrated_pred_bytes']:,} B | actual={sc['actual_bytes']:,} B "
            f"(cal_err={sc['calibrated_error_pct']}%)",
            flush=True,
        )

    jasper_val = validate_video_result(
        original_path=video_path,
        output_path=comp_res["compressed_filepath"],
        original_metadata=orig_meta,
        output_metadata=comp_res.get("compressed_metadata"),
        original_size_bytes=comp_res["original_size_bytes"],
        output_size_bytes=comp_res["compressed_size_bytes"],
        reported_size_reduction_pct=comp_res["size_reduction_pct"],
        reported_duration_preserved=comp_res["duration_preserved"],
        reported_budget_met=comp_res["budget_met"],
        budget_bytes=scaled_budget_bytes,
        psnr_db=comp_res["psnr_db"],
        ssim=comp_res["ssim_score"],
        vmaf=comp_res.get("vmaf_score"),
        psnr_capped=bool(comp_res.get("psnr_capped", False)),
        vmaf_model=comp_res.get("vmaf_model"),
        vmaf_subsample=comp_res.get("vmaf_subsample"),
        original_bitrate_kbps=comp_res.get("original_bitrate_kbps"),
        output_bitrate_kbps=comp_res.get("output_bitrate_kbps"),
        encode_time_sec=comp_res.get("encode_time_sec"),
        crf_used=comp_res.get("crf_used"),
        compression_mode=comp_res.get("compression_mode"),
        execution_path=comp_res.get("execution_path"),
        path_verified=comp_res.get("path_verified"),
        fallback_used=comp_res.get("fallback_used"),
        fallback_reason=comp_res.get("fallback_reason"),
        segment_allocations=allocations,
        boundary_trace=comp_res.get("boundary_trace"),
    )

    # 2. Fair size-matched Fixed CRF baseline matching JASPER-AW output byte size
    fixed_res = await find_size_matched_fixed_crf(
        input_path=video_path,
        work_dir=work_dir,
        stem=stem,
        target_bytes=comp_res["compressed_size_bytes"],
        orig_meta=orig_meta,
        orig_stats=orig_stats,
        budget_ratio=budget_ratio,
    )

    # 3. Repeatable Q&A Evaluation across all requested token budgets (both stored_context_only & recovery_enabled)
    qa_summary, qa_answer_rows = await run_qa_matrix(
        video_path=video_path,
        compressed_filepath=comp_res["compressed_filepath"],
        orig_bytes=orig_bytes,
        compressed_bytes=comp_res["compressed_size_bytes"],
        duration=duration,
        psnr_db=comp_res["psnr_db"],
        ssim_score=comp_res["ssim_score"],
        scaled_budget_bytes=scaled_budget_bytes,
        lambda_tradeoff=lambda_tradeoff,
        quality_floor_crf=quality_floor_crf,
        analysis=analysis,
        base_allocations=allocations,
        token_budgets=token_budgets,
        budget_ratio=budget_ratio,
        qa_csv_path=qa_csv_path,
        qa_model=qa_model,
    )

    jasper_res = {
        "method": "JASPER-AW",
        "compression_mode": comp_res.get("compression_mode"),
        "crf_used": comp_res.get("crf_used"),
        "budget_ratio": budget_ratio,
        "requested_budget_bytes": scaled_budget_bytes,
        "compressed_size_bytes": comp_res["compressed_size_bytes"],
        "size_diff_vs_jasper_pct": 0.0,
        "size_reduction_pct": comp_res["size_reduction_pct"],
        "compression_ratio": round(orig_bytes / max(1, comp_res["compressed_size_bytes"]), 2),
        "original_bitrate_kbps": comp_res.get("original_bitrate_kbps"),
        "output_bitrate_kbps": comp_res.get("output_bitrate_kbps"),
        "psnr_db": comp_res.get("psnr_db"),
        "ssim": comp_res.get("ssim_score"),
        "vmaf": comp_res.get("vmaf_score"),
        "encode_time_sec": comp_res.get("encode_time_sec"),
        "execution_path": comp_res.get("execution_path"),
        "path_verified": comp_res.get("path_verified"),
        "fallback_used": comp_res.get("fallback_used"),
        "fallback_reason": comp_res.get("fallback_reason"),
        "boundary_delta_bytes": (comp_res.get("boundary_trace") or {}).get("boundary_delta_bytes"),
        "budget_met": comp_res.get("budget_met"),
        "validation": jasper_val,
        "calibration_used": bool(calibrate),
        "budget_tuning_iterations": comp_res.get("budget_tuning_iterations", 0),
        "segment_calibration": comp_res.get("segment_calibration", []),
        "tokens_budget": primary_bt,
        "tokens_used": qa_summary["tokens_used"],
        "segment_crfs": [a.get("q_i") for a in allocations],
        "segment_tokens": qa_summary["segment_tokens"],
        "frame_count": jasper_out_stats["frame_count"],
        "fps": jasper_out_stats["fps"],
    }

    rows = [
        _build_csv_row(video_path, orig_stats["resolution"], duration, has_audio, orig_bytes, fixed_res, qa=None),
        _build_csv_row(video_path, orig_stats["resolution"], duration, has_audio, orig_bytes, jasper_res, qa=qa_summary),
    ]
    return rows, qa_answer_rows


def _build_csv_row(
    video_path: str,
    resolution: str,
    duration: float,
    has_audio: bool,
    orig_bytes: int,
    run: Dict[str, Any],
    qa: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    val = run["validation"]
    calc = val.get("calculated_metrics", {})
    budget_bytes = run.get("requested_budget_bytes")
    return {
        "video_filename": os.path.basename(video_path),
        "video_path": _to_repo_relpath(video_path),
        "status": "OK",
        "resolution": resolution,
        "frame_count": run.get("frame_count", 0),
        "fps": run.get("fps", 0),
        "duration_s": round(duration, 2),
        "has_audio": has_audio,
        "original_size_bytes": orig_bytes,
        "original_size_mb": round(orig_bytes / 1_000_000, 2),
        "method": run["method"],
        "compression_mode": run["compression_mode"],
        "crf_used": run["crf_used"],
        "budget_ratio": run.get("budget_ratio", 0.0),
        "requested_budget_bytes": budget_bytes if budget_bytes is not None else 0,
        "requested_budget_mb": round(budget_bytes / 1_000_000, 2) if budget_bytes is not None else 0.0,
        "compressed_size_bytes": run["compressed_size_bytes"],
        "compressed_size_mb": round(run["compressed_size_bytes"] / 1_000_000, 2),
        "size_diff_vs_jasper_pct": run.get("size_diff_vs_jasper_pct", 0.0),
        "size_reduction_pct": run["size_reduction_pct"],
        "compression_ratio": run["compression_ratio"],
        "original_bitrate_kbps": run["original_bitrate_kbps"] if run["original_bitrate_kbps"] is not None else 0.0,
        "output_bitrate_kbps": run["output_bitrate_kbps"] if run["output_bitrate_kbps"] is not None else 0.0,
        "psnr_db": run["psnr_db"] if run["psnr_db"] is not None else 0.0,
        "ssim": run["ssim"] if run["ssim"] is not None else 0.0,
        "vmaf": run["vmaf"] if run["vmaf"] is not None else 0.0,
        "encode_time_sec": run["encode_time_sec"],
        "execution_path": run["execution_path"],
        "path_verified": run["path_verified"],
        "fallback_used": run["fallback_used"],
        "fallback_reason": run.get("fallback_reason") or "none",
        "boundary_delta_bytes": run["boundary_delta_bytes"] if run["boundary_delta_bytes"] is not None else 0,
        "budget_met": bool(run["budget_met"]) if run["budget_met"] is not None else False,
        "validation_status": val.get("status"),
        "quality_threshold_passed": calc.get("quality_threshold_passed") if calc.get("quality_threshold_passed") is not None else False,
        "calibration_used": run.get("calibration_used", False),
        "budget_tuning_iterations": run.get("budget_tuning_iterations", 0),
        "segment_pred_vs_actual": json.dumps(run.get("segment_calibration", [])),
        "tokens_budget": run["tokens_budget"],
        "tokens_used": run["tokens_used"],
        "segment_crfs": json.dumps(run["segment_crfs"]),
        "segment_tokens": json.dumps(run["segment_tokens"]),
        "qa_model": qa["model"] if qa else "none",
        "qa_questions_count": qa["count"] if qa else 0,
        "qa_context_only_correct": qa["context_only"]["correct"] if qa else 0,
        "qa_context_only_partly": qa["context_only"]["partly"] if qa else 0,
        "qa_context_only_wrong": qa["context_only"]["wrong"] if qa else 0,
        "qa_context_only_accuracy_pct": qa["context_only"]["accuracy_pct"] if qa else 0.0,
        "qa_recovery_correct": qa["recovery"]["correct"] if qa else 0,
        "qa_recovery_partly": qa["recovery"]["partly"] if qa else 0,
        "qa_recovery_wrong": qa["recovery"]["wrong"] if qa else 0,
        "qa_total": qa["recovery"]["total"] if qa else 0,
        "qa_recovery_accuracy_pct": qa["recovery"]["accuracy_pct"] if qa else 0.0,
        "qa_confidence_pct": qa["recovery"]["confidence_pct"] if qa else "",
        "qa_avg_latency_ms": qa["recovery"]["latency_ms"] if qa else "",
        "qa_source_recoveries": qa["recovery"]["recoveries"] if qa else "",
        "error_reason": "",
    }


def _build_failed_row(video_path: str, budget_ratio: float, reason: str) -> Dict[str, Any]:
    row = {h: "" for h in CSV_HEADERS}
    row.update({
        "video_filename": os.path.basename(video_path),
        "video_path": video_path,
        "status": "FAILED",
        "budget_ratio": budget_ratio,
        "validation_status": "FAILED",
        "error_reason": reason[:500],
    })
    return row


def compute_summary_rows(rows: List[Dict[str, Any]], budget_ratio: float) -> List[Dict[str, Any]]:
    by_video: Dict[str, Dict[str, Dict[str, Any]]] = {}
    failed_videos = set()
    all_videos = set()
    for r in rows:
        vp = r["video_path"]
        all_videos.add(vp)
        if r.get("status") == "FAILED":
            failed_videos.add(vp)
            continue
        by_video.setdefault(vp, {})[r["method"]] = r

    psnr_diffs, ssim_diffs, vmaf_diffs, size_diffs = [], [], [], []
    j_vmaf_wins = f_vmaf_wins = t_vmaf = 0
    j_psnr_wins = f_psnr_wins = t_psnr = 0
    succeeded = 0

    for vp, pair in by_video.items():
        j = pair.get("JASPER-AW")
        f = pair.get("Fixed CRF (size-matched)")
        if not j or not f:
            continue
        succeeded += 1
        if f.get("size_diff_vs_jasper_pct") not in ("", None):
            size_diffs.append(float(f["size_diff_vs_jasper_pct"]))
        if j.get("psnr_db") not in ("", None) and f.get("psnr_db") not in ("", None):
            dp = float(j["psnr_db"]) - float(f["psnr_db"])
            psnr_diffs.append(dp)
            if abs(dp) < 0.05:
                t_psnr += 1
            elif dp > 0:
                j_psnr_wins += 1
            else:
                f_psnr_wins += 1
        if j.get("ssim") not in ("", None) and f.get("ssim") not in ("", None):
            ssim_diffs.append(float(j["ssim"]) - float(f["ssim"]))
        if j.get("vmaf") not in ("", None) and f.get("vmaf") not in ("", None):
            dv = float(j["vmaf"]) - float(f["vmaf"])
            vmaf_diffs.append(dv)
            if abs(dv) < 0.1:
                t_vmaf += 1
            elif dv > 0:
                j_vmaf_wins += 1
            else:
                f_vmaf_wins += 1

    return [{
        "budget_ratio": budget_ratio,
        "videos_total": len(all_videos),
        "videos_succeeded": succeeded,
        "videos_failed": len(failed_videos),
        "avg_size_diff_pct": round(sum(size_diffs) / len(size_diffs), 3) if size_diffs else "",
        "avg_psnr_diff_db": round(sum(psnr_diffs) / len(psnr_diffs), 3) if psnr_diffs else "",
        "avg_ssim_diff": round(sum(ssim_diffs) / len(ssim_diffs), 4) if ssim_diffs else "",
        "avg_vmaf_diff": round(sum(vmaf_diffs) / len(vmaf_diffs), 3) if vmaf_diffs else "",
        "jasper_wins_vmaf": j_vmaf_wins,
        "fixed_wins_vmaf": f_vmaf_wins,
        "ties_vmaf": t_vmaf,
        "jasper_wins_psnr": j_psnr_wins,
        "fixed_wins_psnr": f_psnr_wins,
        "ties_psnr": t_psnr,
    }]


def get_ffmpeg_version() -> str:
    res = subprocess.run([settings.ffmpeg_path, "-version"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
    lines = (res.stdout or "").splitlines()
    return lines[0].strip() if lines else "unknown"


async def main_async(args: argparse.Namespace) -> int:
    videos = discover_videos(args.videos, args.video_dir)
    if not videos:
        print("No input videos found. Pass --videos or --video-dir.", file=sys.stderr)
        return 1

    token_budgets = sorted(list(dict.fromkeys(args.token_budgets or [args.token_budget])))
    all_rows: List[Dict[str, Any]] = []
    all_qa_rows: List[Dict[str, Any]] = []

    with tempfile.TemporaryDirectory(prefix="jasper_eval_") as tmp_dir:
        for idx, video_path in enumerate(videos, start=1):
            print(f"[{idx}/{len(videos)}] Evaluating {os.path.basename(video_path)} ...", flush=True)
            try:
                rows, qa_rows = await evaluate_video(
                    video_path=video_path,
                    budget_ratio=args.budget_ratio,
                    token_budgets=token_budgets,
                    quality_floor_crf=args.quality_floor_crf,
                    lambda_tradeoff=args.lambda_tradeoff,
                    work_dir=tmp_dir,
                    qa_csv_path=args.qa_csv,
                    qa_model=args.qa_model,
                    calibrate=not args.no_calibrate,
                )
                all_rows.extend(rows)
                all_qa_rows.extend(qa_rows)
                for r in rows:
                    print(
                        f"  -> {r['method']}: {r['compressed_size_mb']} MB (diff={r['size_diff_vs_jasper_pct']}%, budget_met={r['budget_met']}) | "
                        f"PSNR={r['psnr_db']} dB | SSIM={r['ssim']} | VMAF={r['vmaf']}",
                        flush=True,
                    )
            except Exception as exc:
                print(f"  -> FAILED on {os.path.basename(video_path)}: {exc}", file=sys.stderr, flush=True)
                all_rows.append(_build_failed_row(video_path, args.budget_ratio, str(exc)))

    out_csv = os.path.abspath(
        args.output_csv or str(REPO_ROOT / "experiments" / f"results_budget_{args.budget_ratio:.2f}.csv")
    )
    out_dir = os.path.dirname(out_csv)
    os.makedirs(out_dir, exist_ok=True)
    stem_tag = Path(out_csv).stem.replace("results_", "")

    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_HEADERS)
        writer.writeheader()
        writer.writerows(all_rows)

    qa_out_csv = os.path.join(out_dir, f"qa_answers_{stem_tag}.csv")
    with open(qa_out_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=QA_ANSWERS_HEADERS)
        writer.writeheader()
        writer.writerows(all_qa_rows)

    summary_rows = compute_summary_rows(all_rows, args.budget_ratio)
    summary_csv = os.path.join(out_dir, f"summary_{stem_tag}.csv")
    with open(summary_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=SUMMARY_HEADERS)
        writer.writeheader()
        writer.writerows(summary_rows)

    manifest_path = os.path.join(out_dir, f"run_manifest_{stem_tag}.json")
    manifest = {
        "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "command": " ".join([_to_repo_relpath(a) if os.path.exists(a) else a for a in sys.argv]),
        "cwd": ".",
        "python_version": sys.version.split()[0],
        "ffmpeg_version": get_ffmpeg_version(),
        "qa_model": args.qa_model,
        "qa_prompt_template": STANDARD_QA_PROMPT_TEMPLATE,
        "settings": {
            "budget_ratio": args.budget_ratio,
            "token_budgets": token_budgets,
            "quality_floor_crf": args.quality_floor_crf,
            "lambda_tradeoff": args.lambda_tradeoff,
            "calibration_enabled": not args.no_calibrate,
            "calibration_crfs": JasperOptimizer.DEFAULT_CALIBRATION_CRFS,
            "qa_csv": _to_repo_relpath(args.qa_csv),
            "videos": [_to_repo_relpath(v) for v in videos],
        },
        "outputs": {
            "results_csv": _to_repo_relpath(out_csv),
            "qa_answers_csv": _to_repo_relpath(qa_out_csv),
            "summary_csv": _to_repo_relpath(summary_csv),
        },
    }
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

    print(f"\nSaved {len(all_rows)} rows -> {out_csv}")
    print(f"Saved {len(all_qa_rows)} QA answers -> {qa_out_csv}")
    print(f"Saved summary -> {summary_csv}")
    print(f"Saved manifest -> {manifest_path}")
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Multi-video compression, validation, and Q&A evaluation runner.")
    parser.add_argument("--videos", nargs="+", default=None, help="Explicit list of video file paths.")
    parser.add_argument("--video-dir", default=None, help="Directory containing test videos.")
    parser.add_argument("--budget-ratio", type=float, default=0.55, help="Target adaptive budget ratio of each video's size.")
    parser.add_argument("--token-budget", type=int, default=800, help="Single context token budget B_t.")
    parser.add_argument("--token-budgets", nargs="+", type=int, default=None, help="List of token budgets (e.g. 200 800 2000).")
    parser.add_argument("--quality-floor-crf", type=int, default=34, help="Max CRF quality floor.")
    parser.add_argument("--lambda-tradeoff", type=float, default=1.0, help="Retrieval risk tradeoff factor.")
    parser.add_argument(
        "--qa-csv",
        default=str(REPO_ROOT / "experiments" / "qa_ground_truth.csv"),
        help="CSV file containing ground-truth video, question, and correct_answer rows.",
    )
    parser.add_argument(
        "--qa-model",
        default=STANDARD_QA_MODEL,
        help="Fixed QA vision model ID used identically across all experiment runs.",
    )
    parser.add_argument(
        "--no-calibrate",
        action="store_true",
        help="Disable multi-CRF segment calibration.",
    )
    parser.add_argument(
        "--output-csv",
        default=None,
        help="Path to output CSV file (defaults to experiments/results_budget_<ratio>.csv).",
    )
    return parser.parse_args()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main_async(parse_args())))
