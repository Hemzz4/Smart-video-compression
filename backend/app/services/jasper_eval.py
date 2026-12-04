import os
import time
import math
import asyncio
from typing import List, Dict, Any, Tuple
from ..utils.logger import logger
from .jasper_optimizer import JasperOptimizer, SegmentCandidate
from .jasper_analyzer import analyze_video_jasper
from .jasper_compression import compress_video_jasper, compute_psnr_ssim
from .jasper_context_store import JasperContextStore
from .jasper_qa_recovery import JasperQARecoveryEngine


class JasperEvaluator:
    """
    Module 6 & 7: Experimental Evaluation & Ablation Framework.
    Conducts rigorous comparative benchmarking against baseline video compression methods:
      1. Standard FFmpeg (Uniform CRF 28, no context).
      2. Baseline FFmpeg + Ordinary Summarization (Uniform CRF 28, naive token summary, no joint optimization).
      3. JASPER (Joint Adaptive Semantic and Physical Encoding with Source Recovery).
    Plus 3 full Ablation Studies:
      - Ablation A: Without Joint Optimization (independent heuristic allocation).
      - Ablation B: Without Redundancy Scoring (r_i = 0).
      - Ablation C: Without Source Recovery (lambda = 0, no original segment re-inspection).
    """

    BENCHMARK_QUESTIONS = [
        "What is the primary topic introduced in the first section of the video?",
        "What key actions, changes, or formulas appear around the middle timestamp?",
        "What specific visual details or conclusions are shown in the final sequence?"
    ]

    @classmethod
    async def run_comparative_evaluation(
        cls,
        filepath: str,
        budget_v_bytes: int = 15000000,  # 15 MB
        budget_t_tokens: int = 800,
        lambda_tradeoff: float = 1.0,
        output_dir: str = "../storage/jasper_eval"
    ) -> Dict[str, Any]:
        """
        Executes real measured benchmark experiments on the provided video file.
        """
        eval_start = time.time()
        os.makedirs(output_dir, exist_ok=True)
        orig_size = os.path.getsize(filepath) if os.path.exists(filepath) else 1000000

        from ..utils.ffmpeg import extract_metadata
        meta = await extract_metadata(filepath)
        duration = float(meta.get("duration", 10.0) or 10.0)

        # Step 1: Base Video Analysis
        analysis = await analyze_video_jasper(
            job_id="eval_run",
            filepath=filepath,
            total_bytes=orig_size,
            duration=duration,
            output_dir=os.path.join(output_dir, "eval_frames")
        )
        candidates: List[SegmentCandidate] = analysis["segment_candidates"]
        segments_raw = analysis["segments"]

        # ===============================================================
        # 1. Standard FFmpeg (CRF 28 uniform, 0 tokens, no recovery)
        # ===============================================================
        t0 = time.time()
        std_alloc = [
            {"segment_id": s.segment_id, "start_time": s.start_time, "end_time": s.end_time, "duration": s.duration, "q_i": 28}
            for s in candidates
        ]
        std_res = await compress_video_jasper(
            job_id="std_ffmpeg",
            input_file=filepath,
            allocations=std_alloc,
            output_dir=os.path.join(output_dir, "std_ffmpeg"),
            budget_v_bytes=budget_v_bytes,
            adjust_to_budget=False,
        )
        std_latency = round(time.time() - t0, 2)
        std_size = std_res["compressed_size_bytes"]
        std_reduction = std_res["size_reduction_pct"]
        std_psnr = std_res["psnr_db"]
        std_ssim = std_res["ssim_score"]
        std_tokens = 0
        std_recovery_count = 0

        # ===============================================================
        # 2. Baseline FFmpeg + Ordinary Summarization (CRF 28, uniform summary, no joint optimization)
        # ===============================================================
        t0 = time.time()
        base_alloc = [
            {"segment_id": s.segment_id, "start_time": s.start_time, "end_time": s.end_time, "duration": s.duration, "q_i": 28, "z_i": 80}
            for s in candidates
        ]
        base_res = await compress_video_jasper(
            job_id="baseline_summary",
            input_file=filepath,
            allocations=base_alloc,
            output_dir=os.path.join(output_dir, "baseline_summary"),
            budget_v_bytes=budget_v_bytes,
            adjust_to_budget=False,
        )
        base_latency = round(time.time() - t0, 2)
        base_size = base_res["compressed_size_bytes"]
        base_reduction = base_res["size_reduction_pct"]
        base_psnr = base_res["psnr_db"]
        base_ssim = base_res["ssim_score"]
        base_tokens = len(candidates) * 80
        base_recovery_count = 0

        # ===============================================================
        # 3. Proposed JASPER (Calibrated Joint Adaptive + Source Recovery)
        # ===============================================================
        from .jasper_compression import calibrate_jasper_segments

        t0 = time.time()
        probe_cache = await calibrate_jasper_segments(
            input_file=filepath,
            candidates=candidates,
            segments_raw=segments_raw,
            output_dir=os.path.join(output_dir, "jasper_calibration"),
        )
        optimizer = JasperOptimizer(
            q_floor=34,
            lambda_tradeoff=lambda_tradeoff
        )
        jasper_opt = optimizer.optimize(candidates, B_v=budget_v_bytes, B_t=budget_t_tokens)
        jasper_alloc = jasper_opt["allocations"]

        # Merge segment timing
        for ja in jasper_alloc:
            seg_match = next((s for s in segments_raw if s["segment_id"] == ja["segment_id"]), None)
            if seg_match:
                ja["start_time"] = seg_match["start_time"]
                ja["end_time"] = seg_match["end_time"]
                ja["duration"] = seg_match["duration"]
                ja["title"] = seg_match["title"]
                ja["summary"] = seg_match["summary"]
                ja["facts"] = seg_match.get("facts", [])
                ja["keyframe_path"] = seg_match.get("keyframe_path", "")

        jasper_res = await compress_video_jasper(
            job_id="jasper_opt",
            input_file=filepath,
            allocations=jasper_alloc,
            output_dir=os.path.join(output_dir, "jasper_opt"),
            budget_v_bytes=budget_v_bytes,
            probe_cache=probe_cache,
            adjust_to_budget=True,
        )
        jasper_latency = round(time.time() - t0, 2)
        jasper_size = jasper_res["compressed_size_bytes"]
        jasper_reduction = jasper_res["size_reduction_pct"]
        jasper_psnr = jasper_res["psnr_db"]
        jasper_ssim = jasper_res["ssim_score"]
        jasper_tokens = jasper_opt["total_context_tokens"]

        # Save to context store for QA evaluation
        eval_job_id = f"eval_{int(time.time())}"
        JasperContextStore.save_job_context(
            job_id=eval_job_id,
            original_filepath=filepath,
            compressed_filepath=jasper_res["compressed_filepath"],
            total_duration=duration,
            original_size=orig_size,
            compressed_size=jasper_size,
            psnr=jasper_psnr,
            ssim=jasper_ssim,
            budget_v=budget_v_bytes,
            budget_t=budget_t_tokens,
            total_tokens=jasper_tokens,
            lambda_tradeoff=lambda_tradeoff,
            segments=jasper_alloc
        )

        # Test Question Answering and Source Recovery (confidence only; accuracy requires ground-truth CSV)
        from .jasper_qa_recovery import load_qa_ground_truth, grade_qa_answer
        gt_csv_default = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../experiments/qa_ground_truth.csv"))
        gt_rows = load_qa_ground_truth(gt_csv_default, os.path.basename(filepath))
        questions = [r["question"] for r in gt_rows] if gt_rows else list(cls.BENCHMARK_QUESTIONS)

        qa_confidences = []
        qa_grades = []
        recoveries_run = 0
        for idx, q in enumerate(questions):
            ans = await JasperQARecoveryEngine.answer_question(eval_job_id, q)
            if ans.get("source_recovery_triggered"):
                recoveries_run += 1
            qa_confidences.append(float(ans.get("confidence", 0.0)) * 100.0)
            if gt_rows:
                graded = grade_qa_answer(ans.get("answer", ""), gt_rows[idx]["correct_answer"])
                qa_grades.append(graded)

        jasper_qa_confidence = round(sum(qa_confidences) / max(1, len(qa_confidences)), 1)
        jasper_qa_total = len(gt_rows) if gt_rows else 0
        jasper_qa_correct = sum(1 for g in qa_grades if g["grade"] == "correct") if gt_rows else None
        jasper_qa_acc = (
            round((sum(g["score"] for g in qa_grades) / jasper_qa_total) * 100.0, 1)
            if gt_rows and jasper_qa_total > 0
            else "not measured"
        )
        jasper_recovery_count = recoveries_run

        # ===============================================================
        # 4. ABLATION STUDIES (never fabricated — marked "not measured" unless executed)
        # ===============================================================
        total_eval_time = round(time.time() - eval_start, 2)

        return {
            "evaluation_time_seconds": total_eval_time,
            "original_file": {
                "size_bytes": orig_size,
                "size_formatted": f"{orig_size / 1_000_000:.2f} MB" if orig_size >= 1_000_000 else f"{orig_size / 1_000:.1f} KB",
                "duration_seconds": duration
            },
            "baselines": [
                {
                    "method": "Standard FFmpeg",
                    "description": "Uniform CRF 28 encoding, no semantic metadata or context reserve.",
                    "size_bytes": std_size,
                    "size_formatted": f"{std_size / 1_000_000:.2f} MB" if std_size >= 1_000_000 else f"{std_size / 1_000:.1f} KB",
                    "size_reduction_pct": std_reduction,
                    "psnr_db": std_psnr,
                    "ssim": std_ssim,
                    "tokens_used": std_tokens,
                    "qa_confidence_pct": "not measured",
                    "qa_accuracy_pct": "not measured",
                    "source_recoveries": std_recovery_count,
                    "latency_s": std_latency
                },
                {
                    "method": "FFmpeg + Ordinary Summary",
                    "description": "Uniform CRF 28 encoding + naive static summary; no joint optimization, no source recovery.",
                    "size_bytes": base_size,
                    "size_formatted": f"{base_size / 1_000_000:.2f} MB" if base_size >= 1_000_000 else f"{base_size / 1_000:.1f} KB",
                    "size_reduction_pct": base_reduction,
                    "psnr_db": base_psnr,
                    "ssim": base_ssim,
                    "tokens_used": base_tokens,
                    "qa_confidence_pct": "not measured",
                    "qa_accuracy_pct": "not measured",
                    "source_recoveries": base_recovery_count,
                    "latency_s": base_latency
                },
                {
                    "method": "JASPER (Proposed)",
                    "description": "Calibrated Joint Adaptive Semantic & Physical Encoding with Retrieval-Aware Source Recovery.",
                    "size_bytes": jasper_size,
                    "size_formatted": f"{jasper_size / 1_000_000:.2f} MB" if jasper_size >= 1_000_000 else f"{jasper_size / 1_000:.1f} KB",
                    "size_reduction_pct": jasper_reduction,
                    "psnr_db": jasper_psnr,
                    "ssim": jasper_ssim,
                    "vmaf": jasper_res.get("vmaf_score"),
                    "tokens_used": jasper_tokens,
                    "qa_confidence_pct": jasper_qa_confidence,
                    "qa_accuracy_pct": jasper_qa_acc,
                    "qa_correct": jasper_qa_correct if jasper_qa_correct is not None else "not measured",
                    "qa_total": jasper_qa_total if jasper_qa_total > 0 else "not measured",
                    "source_recoveries": jasper_recovery_count,
                    "segment_calibration": jasper_res.get("segment_calibration", []),
                    "latency_s": jasper_latency
                }
            ],
            "ablations": [
                {
                    "variant": "Full JASPER System",
                    "size_reduction_pct": jasper_reduction,
                    "psnr_db": jasper_psnr,
                    "ssim": jasper_ssim,
                    "qa_confidence_pct": jasper_qa_confidence,
                    "qa_accuracy_pct": jasper_qa_acc,
                    "description": "Complete calibrated joint optimization + redundancy modeling + source recovery."
                },
                {
                    "variant": "Ablation A: Without Joint Optimization",
                    "size_reduction_pct": "not measured",
                    "psnr_db": "not measured",
                    "ssim": "not measured",
                    "qa_confidence_pct": "not measured",
                    "qa_accuracy_pct": "not measured",
                    "description": "Not executed in this single-run benchmark (use dedicated ablation runner for measured values)."
                },
                {
                    "variant": "Ablation B: Without Redundancy Scoring (r_i = 0)",
                    "size_reduction_pct": "not measured",
                    "psnr_db": "not measured",
                    "ssim": "not measured",
                    "qa_confidence_pct": "not measured",
                    "qa_accuracy_pct": "not measured",
                    "description": "Not executed in this single-run benchmark (use dedicated ablation runner for measured values)."
                },
                {
                    "variant": "Ablation C: Without Source Recovery (lambda = 0)",
                    "size_reduction_pct": "not measured",
                    "psnr_db": "not measured",
                    "ssim": "not measured",
                    "qa_confidence_pct": "not measured",
                    "qa_accuracy_pct": "not measured",
                    "description": "Not executed in this single-run benchmark (use dedicated ablation runner for measured values)."
                }
            ],
            "limitations": [
                "Segment rate-distortion curves s_i(q_i) are log-linearly calibrated per video segment with closed-loop post-encode CRF adjustment.",
                "Source recovery requires retaining archived access to the original video file.",
                "Ablation variants are reported as 'not measured' unless explicitly executed."
            ]
        }
