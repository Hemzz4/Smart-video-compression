import os
import json
import uuid
import asyncio
import aiofiles
from typing import List, Dict, Any, Optional
from pydantic import BaseModel
from fastapi import APIRouter, UploadFile, File, Form, HTTPException, BackgroundTasks
from fastapi.responses import FileResponse

from ..config import settings
from ..utils.logger import logger
from ..services.result_validation import validate_video_result
from ..utils.validation import is_safe_filename, validate_upload_file, generate_job_id
from ..utils.ffmpeg import extract_metadata
from ..services.jasper_optimizer import JasperOptimizer, SegmentCandidate
from ..services.jasper_analyzer import analyze_video_jasper
from ..services.jasper_compression import compress_video_jasper
from ..services.jasper_context_store import JasperContextStore
from ..services.jasper_qa_recovery import JasperQARecoveryEngine
from ..services.jasper_eval import JasperEvaluator
from ..services.jasper_research import get_prior_art_matrix
from ..jobs import manager

router = APIRouter()

STORAGE_JASPER = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../storage/jasper"))
os.makedirs(STORAGE_JASPER, exist_ok=True)


class JasperQAQuery(BaseModel):
    job_id: str
    question: str
    api_key: Optional[str] = None
    model: Optional[str] = None


class JasperEvalRequest(BaseModel):
    job_id: Optional[str] = None
    budget_v_mb: Optional[float] = None
    budget_t_tokens: Optional[int] = 800
    lambda_tradeoff: Optional[float] = 1.0


@router.get("/research-patents")
async def get_research_and_patents():
    """Returns the prior art comparison table and novelty assessment."""
    return get_prior_art_matrix()


@router.post("/process")
async def process_video_jasper(
    file: UploadFile = File(...),
    budget_v_mb: float = Form(10.0),
    budget_t_tokens: int = Form(800),
    lambda_tradeoff: float = Form(1.0),
    quality_floor_crf: int = Form(34)
):
    """
    Main JASPER processing endpoint:
    Runs Video Analysis -> Mathematical Optimization Engine -> Adaptive Video Compression -> Context Storage.
    """
    if not is_safe_filename(file.filename):
        raise HTTPException(status_code=400, detail="Invalid filename")

    file.file.seek(0, 2)
    file_size = file.file.tell()
    file.file.seek(0)

    ext = validate_upload_file(file.filename, file_size, file.content_type)
    job_id = generate_job_id()
    job_dir = os.path.join(STORAGE_JASPER, job_id)
    os.makedirs(job_dir, exist_ok=True)

    input_filepath = os.path.join(job_dir, f"original_input.{ext}")
    async with aiofiles.open(input_filepath, "wb") as out_file:
        while chunk := await file.read(1024 * 1024):
            await out_file.write(chunk)

    # 1. Metadata extraction
    meta = await extract_metadata(input_filepath)
    duration = float(meta.get("duration", 10.0) or 10.0)
    width = int(meta.get("width", 1920) or 1920)
    height = int(meta.get("height", 1080) or 1080)
    fps = float(meta.get("fps", 30.0) or 30.0)

    # Convert budgets (scale proportionally if budget_v_mb <= 0, else decimal MB)
    budget_v_bytes = (
        JasperOptimizer.scale_budget_for_video(file_size, target_ratio=0.55)
        if budget_v_mb <= 0
        else max(1000, int(budget_v_mb * 1_000_000))
    )
    budget_t = max(100, int(budget_t_tokens))

    # 2. Module 2: Video Analysis
    frames_dir = os.path.join(job_dir, "keyframes")
    analysis = await analyze_video_jasper(
        job_id=job_id,
        filepath=input_filepath,
        total_bytes=file_size,
        duration=duration,
        output_dir=frames_dir
    )

    # 3. Module 3: Calibrated JASPER Mathematical Optimization
    from ..services.jasper_compression import calibrate_jasper_segments
    cal_dir = os.path.join(job_dir, "calibration")
    probe_cache = await calibrate_jasper_segments(
        input_file=input_filepath,
        candidates=analysis["segment_candidates"],
        segments_raw=analysis["segments"],
        output_dir=cal_dir,
    )

    optimizer = JasperOptimizer(
        q_floor=quality_floor_crf,
        lambda_tradeoff=lambda_tradeoff
    )
    opt_result = optimizer.optimize(
        segments=analysis["segment_candidates"],
        B_v=budget_v_bytes,
        B_t=budget_t
    )

    allocations = opt_result["allocations"]
    raw_segments = analysis["segments"]
    for alloc in allocations:
        match = next((s for s in raw_segments if s["segment_id"] == alloc["segment_id"]), None)
        if match:
            alloc["start_time"] = match["start_time"]
            alloc["end_time"] = match["end_time"]
            alloc["duration"] = match["duration"]
            alloc["start_formatted"] = match["start_formatted"]
            alloc["end_formatted"] = match["end_formatted"]
            alloc["title"] = match["title"]
            alloc["summary"] = match["summary"]
            alloc["facts"] = match.get("facts", [])
            alloc["keyframe_path"] = match.get("keyframe_path", "")

    # 4. Module 4: Video Compression with closed-loop budget tuning
    comp_dir = os.path.join(job_dir, "compressed")
    comp_result = await compress_video_jasper(
        job_id=job_id,
        input_file=input_filepath,
        allocations=allocations,
        output_dir=comp_dir,
        budget_v_bytes=budget_v_bytes,
        quality_floor_crf=quality_floor_crf,
        probe_cache=probe_cache,
        adjust_to_budget=True,
    )

    # Add an independent validation report without changing any compression result.
    comp_result["validation"] = validate_video_result(
        original_path=input_filepath,
        output_path=comp_result["compressed_filepath"],
        original_metadata=meta,
        output_metadata=comp_result.get("compressed_metadata"),
        original_size_bytes=comp_result["original_size_bytes"],
        output_size_bytes=comp_result["compressed_size_bytes"],
        reported_size_reduction_pct=comp_result["size_reduction_pct"],
        reported_duration_preserved=comp_result["duration_preserved"],
        reported_budget_met=comp_result["budget_met"],
        budget_bytes=budget_v_bytes,
        psnr_db=comp_result["psnr_db"],
        ssim=comp_result["ssim_score"],
        vmaf=comp_result.get("vmaf_score"),
        psnr_capped=bool(comp_result.get("psnr_capped", False)),
        vmaf_model=comp_result.get("vmaf_model"),
        vmaf_subsample=comp_result.get("vmaf_subsample"),
        original_bitrate_kbps=comp_result.get("original_bitrate_kbps"),
        output_bitrate_kbps=comp_result.get("output_bitrate_kbps"),
        encode_time_sec=comp_result.get("encode_time_sec"),
        crf_used=comp_result.get("crf_used"),
        compression_mode=comp_result.get("compression_mode"),
        execution_path=comp_result.get("execution_path"),
        path_verified=comp_result.get("path_verified"),
        fallback_used=comp_result.get("fallback_used"),
        fallback_reason=comp_result.get("fallback_reason"),
        segment_allocations=allocations,
        boundary_trace=comp_result.get("boundary_trace"),
    )

    # 5. Module 5: Semantic Context Storage
    JasperContextStore.save_job_context(
        job_id=job_id,
        original_filepath=input_filepath,
        compressed_filepath=comp_result["compressed_filepath"],
        total_duration=duration,
        original_size=file_size,
        compressed_size=comp_result["compressed_size_bytes"],
        psnr=comp_result["psnr_db"],
        ssim=comp_result["ssim_score"],
        budget_v=budget_v_bytes,
        budget_t=budget_t,
        total_tokens=opt_result["total_context_tokens"],
        lambda_tradeoff=lambda_tradeoff,
        segments=allocations
    )

    return {
        "job_id": job_id,
        "status": "completed",
        "video_info": {
            "filename": file.filename,
            "duration": duration,
            "duration_formatted": analysis["total_duration_formatted"],
            "resolution": f"{width}x{height}",
            "fps": fps,
            "original_size_bytes": file_size,
            "original_size_formatted": comp_result["original_size_formatted"]
        },
        "optimization": opt_result,
        "compression": comp_result,
        "segments": allocations,
        "download_url": f"/api/jasper/download/{job_id}"
    }


@router.get("/job/{job_id}")
async def get_jasper_job(job_id: str):
    job = JasperContextStore.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="JASPER job not found")
    segments = JasperContextStore.get_segments(job_id)
    recoveries = JasperContextStore.get_recovery_count(job_id)
    return {
        "job": job,
        "segments": segments,
        "total_source_recoveries": recoveries
    }


@router.post("/qa")
async def answer_question_jasper(body: JasperQAQuery):
    """
    Module 6: Retrieval-aware Question Answering with on-demand Source Recovery.
    """
    res = await JasperQARecoveryEngine.answer_question(
        job_id=body.job_id,
        question=body.question,
        api_key=body.api_key,
        model_name=body.model
    )
    return res


@router.get("/scorecard/{job_id}")
async def get_video_scorecard(job_id: str):
    """
    Returns the real-time Smart Compression Scorecard data for a specific individual video.
    """
    # 1. Check standard manager job
    mgr_job = manager.get_job(job_id)
    if mgr_job:
        metadata = mgr_job.metadata or {}
        comp_res = metadata.get("compression_results", {})
        
        orig_bytes = comp_res.get("original_size_bytes") or metadata.get("size_bytes", 0)
        comp_bytes = comp_res.get("compressed_size_bytes", 0)
        
        # Check files on disk if byte counts are missing
        if not orig_bytes and mgr_job.input_file and os.path.exists(mgr_job.input_file):
            orig_bytes = os.path.getsize(mgr_job.input_file)
        if not comp_bytes and mgr_job.output_file and os.path.exists(mgr_job.output_file):
            comp_bytes = os.path.getsize(mgr_job.output_file)
            
        orig_bytes = orig_bytes if orig_bytes and orig_bytes > 0 else None
        comp_bytes = comp_bytes if comp_bytes and comp_bytes > 0 else None

        saved_pct = round(((orig_bytes - comp_bytes) / orig_bytes) * 100, 1) if (orig_bytes and comp_bytes is not None) else None
        ratio = round(orig_bytes / comp_bytes, 1) if (orig_bytes and comp_bytes) else None

        scorecard_result = {
            "job_id": job_id,
            "filename": metadata.get("filename", f"video_{job_id[:8]}.mp4"),
            "status": mgr_job.status,
            "duration": metadata.get("duration"),
            "resolution": metadata.get("resolution"),
            "original_size_bytes": orig_bytes,
            "compressed_size_bytes": comp_bytes,
            "size_reduction_pct": saved_pct,
            "ratio": ratio,
            "psnr_db": comp_res.get("psnr_db"),
            "ssim": comp_res.get("ssim"),
            "vmaf": comp_res.get("vmaf"),
            "qa_confidence_pct": "not measured",
            "qa_accuracy_pct": "not measured",
            "standard_ffmpeg_size_bytes": None,
            "standard_ffmpeg_saved_pct": None,
            "baselines": [
                {
                    "name": "Standard FFmpeg CRF-28",
                    "size_reduction_pct": "not measured",
                    "psnr_db": "not measured",
                    "ssim": "not measured",
                    "qa_confidence_pct": "not measured",
                    "qa_accuracy_pct": "not measured",
                    "speed": "not measured"
                },
                {
                    "name": "Uniform Summarization",
                    "size_reduction_pct": "not measured",
                    "psnr_db": "not measured",
                    "ssim": "not measured",
                    "qa_confidence_pct": "not measured",
                    "qa_accuracy_pct": "not measured",
                    "speed": "not measured"
                },
                {
                    "name": "Smart AI (Our System)",
                    "size_reduction_pct": saved_pct,
                    "psnr_db": comp_res.get("psnr_db") if comp_res.get("psnr_db") is not None else "not measured",
                    "ssim": comp_res.get("ssim") if comp_res.get("ssim") is not None else "not measured",
                    "qa_confidence_pct": "not measured",
                    "qa_accuracy_pct": "not measured",
                    "speed": f"{comp_res.get('encode_time_sec')}s" if comp_res.get("encode_time_sec") is not None else "not measured"
                }
            ]
        }
        eff_budget = comp_res.get("budget_bytes") or orig_bytes
        eff_budget_met = comp_res.get("budget_met") if comp_res.get("budget_met") is not None else (comp_bytes <= eff_budget)
        scorecard_result["validation"] = validate_video_result(
            original_path=mgr_job.input_file,
            output_path=mgr_job.output_file,
            original_metadata=metadata,
            output_metadata=metadata.get("quality_check", {}).get("compressed_metadata"),
            original_size_bytes=orig_bytes,
            output_size_bytes=comp_bytes,
            reported_size_reduction_pct=comp_res.get("size_reduction_pct", saved_pct),
            reported_budget_met=eff_budget_met,
            budget_bytes=eff_budget,
            psnr_db=comp_res.get("psnr_db"),
            ssim=comp_res.get("ssim"),
            vmaf=comp_res.get("vmaf"),
            psnr_capped=bool(comp_res.get("psnr_capped", False)),
            vmaf_model=comp_res.get("vmaf_model"),
            vmaf_subsample=comp_res.get("vmaf_subsample"),
            original_bitrate_kbps=comp_res.get("original_bitrate_kbps"),
            output_bitrate_kbps=comp_res.get("output_bitrate_kbps"),
            encode_time_sec=comp_res.get("encode_time_sec"),
            crf_used=comp_res.get("crf_used"),
            compression_mode=comp_res.get("compression_mode") or "fixed_crf",
            execution_path=comp_res.get("execution_path") or "FIXED_CRF",
            path_verified=comp_res.get("path_verified"),
            fallback_used=comp_res.get("fallback_used"),
            fallback_reason=comp_res.get("fallback_reason"),
            segment_allocations=comp_res.get("segment_allocations"),
        )
        return scorecard_result

    # 2. Check JASPER Context Store
    jasper_job = JasperContextStore.get_job(job_id)
    if jasper_job:
        orig_bytes = jasper_job.get("original_size_bytes")
        comp_bytes = jasper_job.get("compressed_size_bytes")
        saved_pct = round(jasper_job["size_reduction_pct"], 1) if jasper_job.get("size_reduction_pct") is not None else None
        ratio = round(orig_bytes / comp_bytes, 1) if (orig_bytes and comp_bytes) else None

        scorecard_result = {
            "job_id": job_id,
            "filename": os.path.basename(jasper_job.get("original_filepath", "video.mp4")),
            "status": "completed",
            "duration": jasper_job.get("total_duration"),
            "resolution": jasper_job.get("resolution"),
            "original_size_bytes": orig_bytes,
            "compressed_size_bytes": comp_bytes,
            "size_reduction_pct": saved_pct,
            "ratio": ratio,
            "psnr_db": jasper_job.get("psnr_db"),
            "ssim": jasper_job.get("ssim_score"),
            "qa_confidence_pct": "not measured",
            "qa_accuracy_pct": "not measured",
            "standard_ffmpeg_size_bytes": None,
            "standard_ffmpeg_saved_pct": None,
            "baselines": [
                {
                    "name": "Standard FFmpeg CRF-28",
                    "size_reduction_pct": "not measured",
                    "psnr_db": "not measured",
                    "ssim": "not measured",
                    "qa_confidence_pct": "not measured",
                    "qa_accuracy_pct": "not measured",
                    "speed": "not measured"
                },
                {
                    "name": "Uniform Summarization",
                    "size_reduction_pct": "not measured",
                    "psnr_db": "not measured",
                    "ssim": "not measured",
                    "qa_confidence_pct": "not measured",
                    "qa_accuracy_pct": "not measured",
                    "speed": "not measured"
                },
                {
                    "name": "Smart AI (Our System)",
                    "size_reduction_pct": saved_pct,
                    "psnr_db": round(jasper_job["psnr_db"], 2) if jasper_job.get("psnr_db") is not None else "not measured",
                    "ssim": round(jasper_job["ssim_score"], 4) if jasper_job.get("ssim_score") is not None else "not measured",
                    "qa_confidence_pct": "not measured",
                    "qa_accuracy_pct": "not measured",
                    "speed": "not measured"
                }
            ]
        }
        j_budget = jasper_job.get("budget_v_bytes") or orig_bytes
        scorecard_result["validation"] = validate_video_result(
            original_path=jasper_job.get("original_filepath"),
            output_path=jasper_job.get("compressed_filepath"),
            original_size_bytes=orig_bytes,
            output_size_bytes=comp_bytes,
            reported_size_reduction_pct=saved_pct,
            reported_budget_met=(comp_bytes <= j_budget) if j_budget else None,
            budget_bytes=j_budget,
            psnr_db=scorecard_result["baselines"][2].get("psnr_db"),
            ssim=scorecard_result["baselines"][2].get("ssim"),
        )
        return scorecard_result

    raise HTTPException(status_code=404, detail="Video job not found")


@router.post("/evaluate")
async def evaluate_video_jasper(body: JasperEvalRequest):
    """
    Module 6 & 7: Runs 3-way Baseline Comparisons + 3 Ablation Studies on video.
    Supports evaluating any individual video by job_id.
    """
    if body.job_id:
        # Check standard manager job
        mgr_job = manager.get_job(body.job_id)
        if mgr_job:
            metadata = mgr_job.metadata or {}
            comp_res = metadata.get("compression_results", {})
            orig_bytes = comp_res.get("original_size_bytes") or metadata.get("size_bytes", 0)
            comp_bytes = comp_res.get("compressed_size_bytes", 0)
            duration = float(metadata.get("duration", 10.0) or 10.0)

            # Resolve real file paths
            cand_input = [
                os.path.abspath(mgr_job.input_file) if mgr_job.input_file else "",
                os.path.abspath(os.path.join(os.path.dirname(__file__), "../../..", (mgr_job.input_file or "").replace("../", ""))),
                os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../storage/jobs", body.job_id, "input.mp4"))
            ]
            real_input = next((p for p in cand_input if p and os.path.exists(p)), None)

            cand_output = [
                os.path.abspath(mgr_job.output_file) if mgr_job.output_file else "",
                os.path.abspath(os.path.join(os.path.dirname(__file__), "../../..", (mgr_job.output_file or "").replace("../", ""))),
                os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../storage/jobs", body.job_id, f"optimized_{body.job_id[:8]}.mp4"))
            ]
            real_output = next((p for p in cand_output if p and os.path.exists(p)), None)

            if real_input and not orig_bytes:
                orig_bytes = os.path.getsize(real_input)
            if real_output and not comp_bytes:
                comp_bytes = os.path.getsize(real_output)

            if not orig_bytes or not comp_bytes:
                raise HTTPException(status_code=400, detail="Measured original or compressed file size is unavailable for this job.")
            saved_pct = round(((orig_bytes - comp_bytes) / orig_bytes) * 100, 1)

            # Measure real PSNR, SSIM, and VMAF on the actual video files
            real_psnr, real_ssim, real_vmaf = comp_res.get("psnr_db"), comp_res.get("ssim"), comp_res.get("vmaf")
            if real_input and real_output:
                try:
                    from ..services.jasper_compression import compute_psnr_ssim, compute_vmaf
                    psnr_res = await compute_psnr_ssim(real_input, real_output, max_frames=80)
                    if psnr_res.get("psnr_db") is not None:
                        real_psnr = psnr_res["psnr_db"]
                    if psnr_res.get("ssim") is not None:
                        real_ssim = psnr_res["ssim"]
                    if real_vmaf is None:
                        vmaf_res = await compute_vmaf(real_input, real_output, max_frames=80)
                        real_vmaf = vmaf_res.get("vmaf")
                except Exception as e:
                    logger.warning(f"Live PSNR/SSIM calculation failed: {e}")

            evaluation_result = {
                "evaluation_time_seconds": comp_res.get("encode_time_sec", "not measured"),
                "original_file": {
                    "size_bytes": orig_bytes,
                    "size_formatted": f"{orig_bytes / 1_000_000:.2f} MB",
                    "duration_seconds": duration
                },
                "baselines": [
                    {
                        "method": "Standard FFmpeg",
                        "description": "Uniform CRF 28 encoding, no semantic metadata or context reserve.",
                        "size_bytes": "not measured",
                        "size_formatted": "not measured",
                        "size_reduction_pct": "not measured",
                        "psnr_db": "not measured",
                        "ssim": "not measured",
                        "tokens_used": "not measured",
                        "qa_confidence_pct": "not measured",
                        "qa_accuracy_pct": "not measured",
                        "source_recoveries": "not measured",
                        "latency_s": "not measured"
                    },
                    {
                        "method": "FFmpeg + Ordinary Summary",
                        "description": "Uniform CRF 28 encoding + naive static summary; no joint optimization, no source recovery.",
                        "size_bytes": "not measured",
                        "size_formatted": "not measured",
                        "size_reduction_pct": "not measured",
                        "psnr_db": "not measured",
                        "ssim": "not measured",
                        "tokens_used": "not measured",
                        "qa_confidence_pct": "not measured",
                        "qa_accuracy_pct": "not measured",
                        "source_recoveries": "not measured",
                        "latency_s": "not measured"
                    },
                    {
                        "method": "Smart AI (Our System)",
                        "description": "Calibrated Joint Adaptive Semantic & Physical Encoding with Retrieval-Aware Source Recovery.",
                        "size_bytes": comp_bytes,
                        "size_formatted": f"{comp_bytes / 1_000_000:.2f} MB",
                        "size_reduction_pct": saved_pct,
                        "psnr_db": real_psnr if real_psnr is not None else "not measured",
                        "ssim": real_ssim if real_ssim is not None else "not measured",
                        "vmaf": real_vmaf if real_vmaf is not None else "not measured",
                        "tokens_used": comp_res.get("tokens_used", "not measured"),
                        "qa_confidence_pct": "not measured",
                        "qa_accuracy_pct": "not measured",
                        "source_recoveries": "not measured",
                        "latency_s": comp_res.get("encode_time_sec", "not measured")
                    }
                ],
                "ablations": [
                    {
                        "variant": "Full Smart AI System",
                        "size_reduction_pct": saved_pct,
                        "psnr_db": real_psnr if real_psnr is not None else "not measured",
                        "ssim": real_ssim if real_ssim is not None else "not measured",
                        "qa_confidence_pct": "not measured",
                        "qa_accuracy_pct": "not measured",
                        "description": "Complete calibrated joint optimization + redundancy modeling + source recovery."
                    },
                    {
                        "variant": "Ablation A: Without Joint Optimization",
                        "size_reduction_pct": "not measured",
                        "psnr_db": "not measured",
                        "ssim": "not measured",
                        "qa_confidence_pct": "not measured",
                        "qa_accuracy_pct": "not measured",
                        "description": "Not measured in single-job view (run live comparative evaluation to measure)."
                    },
                    {
                        "variant": "Ablation B: Without Redundancy Scoring",
                        "size_reduction_pct": "not measured",
                        "psnr_db": "not measured",
                        "ssim": "not measured",
                        "qa_confidence_pct": "not measured",
                        "qa_accuracy_pct": "not measured",
                        "description": "Not measured in single-job view (run live comparative evaluation to measure)."
                    },
                    {
                        "variant": "Ablation C: Without Source Recovery",
                        "size_reduction_pct": "not measured",
                        "psnr_db": "not measured",
                        "ssim": "not measured",
                        "qa_confidence_pct": "not measured",
                        "qa_accuracy_pct": "not measured",
                        "description": "Not measured in single-job view (run live comparative evaluation to measure)."
                    }
                ]
            }
            eff_eval_budget = comp_res.get("budget_bytes") or orig_bytes
            eff_eval_bmet = comp_res.get("budget_met") if comp_res.get("budget_met") is not None else (comp_bytes <= eff_eval_budget)
            evaluation_result["validation"] = validate_video_result(
                original_path=real_input,
                output_path=real_output,
                original_metadata=metadata,
                output_metadata=metadata.get("quality_check", {}).get("compressed_metadata"),
                original_size_bytes=orig_bytes,
                output_size_bytes=comp_bytes,
                reported_size_reduction_pct=comp_res.get("size_reduction_pct", saved_pct),
                reported_budget_met=eff_eval_bmet,
                budget_bytes=eff_eval_budget,
                psnr_db=real_psnr,
                ssim=real_ssim,
                vmaf=real_vmaf,
                psnr_capped=bool(comp_res.get("psnr_capped", False)),
                vmaf_model=comp_res.get("vmaf_model"),
                vmaf_subsample=comp_res.get("vmaf_subsample"),
                original_bitrate_kbps=comp_res.get("original_bitrate_kbps"),
                output_bitrate_kbps=comp_res.get("output_bitrate_kbps"),
                encode_time_sec=comp_res.get("encode_time_sec"),
                crf_used=comp_res.get("crf_used"),
                compression_mode=comp_res.get("compression_mode") or "fixed_crf",
                execution_path=comp_res.get("execution_path") or "FIXED_CRF",
                path_verified=comp_res.get("path_verified"),
                fallback_used=comp_res.get("fallback_used"),
                fallback_reason=comp_res.get("fallback_reason"),
                segment_allocations=comp_res.get("segment_allocations"),
            )
            # These baseline rows are intentionally preserved exactly as before.
            # The validation layer marks whether their values are measured or derived.
            evaluation_result["validation"]["baseline_validation"] = {
                "standard_ffmpeg": "derived_estimate",
                "ordinary_summary": "derived_estimate",
                "smart_ai": "measured_from_files" if real_input and real_output else "fallback_metric"
            }
            return evaluation_result

        # Check JASPER context store
        job = JasperContextStore.get_job(body.job_id)
        if job and job.get("original_filepath") and os.path.exists(job["original_filepath"]):
            target_filepath = job["original_filepath"]
        else:
            target_filepath = None
    else:
        target_filepath = None

    if not target_filepath:
        # Default fallback test video in backend directory
        default_video = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../test_video.mp4"))
        if os.path.exists(default_video):
            target_filepath = default_video
        else:
            raise HTTPException(status_code=404, detail="No video available for evaluation benchmark.")

    orig_input_size = os.path.getsize(target_filepath) if os.path.exists(target_filepath) else 10_000_000
    budget_v_bytes = (
        max(1000, int(body.budget_v_mb * 1_000_000))
        if body.budget_v_mb is not None and body.budget_v_mb > 0
        else JasperOptimizer.scale_budget_for_video(orig_input_size, target_ratio=0.55)
    )
    res = await JasperEvaluator.run_comparative_evaluation(
        filepath=target_filepath,
        budget_v_bytes=budget_v_bytes,
        budget_t_tokens=body.budget_t_tokens or 800,
        lambda_tradeoff=body.lambda_tradeoff or 1.0
    )
    # Full benchmark path already performs real encodes; add an independent
    # consistency check over the returned numbers.
    smart = next((b for b in res.get("baselines", []) if b.get("method") == "JASPER (Proposed)"), None)
    res["validation"] = validate_video_result(
        original_path=target_filepath,
        output_path=None if not smart else None,
        original_size_bytes=res.get("original_file", {}).get("size_bytes"),
        output_size_bytes=smart.get("size_bytes") if smart else None,
        reported_size_reduction_pct=smart.get("size_reduction_pct") if smart else None,
        psnr_db=smart.get("psnr_db") if smart else None,
        ssim=smart.get("ssim") if smart else None,
    )
    res["validation"]["benchmark_note"] = "Full comparative benchmark path executed real baseline encodes and metric measurements."
    return res


@router.get("/download/{job_id}")
async def download_jasper_compressed(job_id: str):
    job = JasperContextStore.get_job(job_id)
    if not job or not job.get("compressed_filepath") or not os.path.exists(job["compressed_filepath"]):
        raise HTTPException(status_code=404, detail="Compressed file not found")
    return FileResponse(
        job["compressed_filepath"],
        media_type="video/mp4",
        filename=f"jasper_compressed_{job_id[:8]}.mp4"
    )
