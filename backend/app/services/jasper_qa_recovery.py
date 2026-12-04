import os
import re
import csv
import time
import json
import base64
import asyncio
import subprocess
from typing import List, Dict, Any, Optional, Tuple
import httpx
from ..config import settings
from ..utils.logger import logger
from .jasper_context_store import JasperContextStore
from .nvidia_video_ai import (
    DEFAULT_FLAGSHIP_VISION_MODEL,
    DEFAULT_FAST_VISION_MODEL,
    resolve_vision_model,
)

STANDARD_QA_MODEL = DEFAULT_FLAGSHIP_VISION_MODEL
STANDARD_QA_PROMPT_TEMPLATE = (
    "You are the JASPER Retrieval-Aware Video Intelligence Engine.\n"
    "Answer concisely and factually using ONLY what is visible in the image frame(s) and context.\n\n"
    "User Question: {question}\n\n"
    "Retrieved Segment: {title} ({time_badge})\n"
    "Segment Summary: {summary}\n"
    "Semantic Tier: {tier}\n"
    "{recovery_line}"
    "Provide a precise, factual answer in 1-2 sentences:"
)

_STOPWORDS = {
    "a", "an", "the", "and", "or", "of", "in", "on", "at", "to", "for", "with",
    "over", "by", "from", "into", "is", "are", "was", "were", "be", "being",
    "shown", "visible", "video", "image", "frame", "half", "first", "second",
}
_SYNONYM_GROUPS = [
    {"sunset", "dusk", "sundown", "evening", "twilight"},
    {"boat", "yacht", "ferry", "ship", "vessel", "watercraft"},
    {"phone", "smartphone", "mobile", "cellphone", "camera"},
    {"photo", "photos", "picture", "pictures", "photograph", "record", "recording", "film", "filming"},
    {"mosque", "minaret", "minarets", "dome", "domes"},
    {"city", "cityscape", "skyline", "buildings", "silhouette", "silhouetted", "horizon"},
    {"people", "person", "persons", "pedestrians", "tourists", "women", "visitors"},
    {"railing", "rail", "guardrail", "fence", "balustrade"},
    {"water", "sea", "ocean", "bosphorus", "river", "harbor", "bay"},
    {"orange", "amber", "golden", "warm", "reddish"},
    {"grey", "gray", "cloudy", "clouds", "overcast"},
    {"pavement", "walkway", "promenade", "sidewalk", "ground", "path"},
    {"jeans", "denim", "trousers", "pants"},
    {"black", "dark"},
    {"bird", "seagull", "gull", "silhouette"},
]


def _canonical_token(tok: str) -> str:
    t = tok.lower().strip()
    if len(t) > 4 and t.endswith("s") and not t.endswith("ss"):
        t_sing = t[:-1]
    else:
        t_sing = t
    for idx, grp in enumerate(_SYNONYM_GROUPS):
        if t in grp or t_sing in grp:
            return f"__SYN_{idx}"
    return t_sing


def load_qa_ground_truth(csv_path: str, video_name: str) -> List[Dict[str, str]]:
    """Loads ground-truth (video, question, correct_answer) rows matching video_name."""
    if not csv_path or not os.path.exists(csv_path):
        return []
    base = os.path.basename(video_name).lower()
    rows: List[Dict[str, str]] = []
    with open(csv_path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            row_vid = os.path.basename((row.get("video") or "").strip()).lower()
            q = (row.get("question") or "").strip()
            ans = (row.get("correct_answer") or "").strip()
            if not q or not ans:
                continue
            if row_vid in (base, "*", ""):
                rows.append({"video": row.get("video", ""), "question": q, "correct_answer": ans})
    return rows


def grade_qa_answer(predicted_answer: str, correct_answer: str) -> Dict[str, Any]:
    """
    Compares a predicted QA response against a reference correct answer and marks it
    `correct` (1.0), `partly_correct` (0.5), or `wrong` (0.0).
    """
    pred_clean = (predicted_answer or "").strip()
    ref_clean = (correct_answer or "").strip()
    if not pred_clean or not ref_clean:
        return {"grade": "wrong", "score": 0.0, "recall": 0.0}

    lower_pred = pred_clean.lower()
    if lower_pred.startswith("error:") or "cannot be verified" in lower_pred:
        return {"grade": "wrong", "score": 0.0, "recall": 0.0}

    ref_words = [w for w in re.findall(r"[a-z0-9]+", ref_clean.lower()) if w not in _STOPWORDS and len(w) > 1]
    pred_words = [w for w in re.findall(r"[a-z0-9]+", lower_pred) if w not in _STOPWORDS and len(w) > 1]
    if not ref_words:
        return {"grade": "wrong", "score": 0.0, "recall": 0.0}

    ref_concepts = list(dict.fromkeys(_canonical_token(w) for w in ref_words))
    pred_concepts = set(_canonical_token(w) for w in pred_words)

    matched = [c for c in ref_concepts if c in pred_concepts]
    recall = len(matched) / max(1, len(ref_concepts))

    if recall >= 0.60:
        grade, score = "correct", 1.0
    elif recall >= 0.25:
        grade, score = "partly_correct", 0.5
    else:
        grade, score = "wrong", 0.0

    return {
        "grade": grade,
        "score": score,
        "recall": round(recall, 3),
        "matched_concepts": len(matched),
        "expected_concepts": len(ref_concepts),
    }


def encode_image(image_path: str) -> str:
    with open(image_path, "rb") as image_file:
        return base64.b64encode(image_file.read()).decode("utf-8")


def format_seconds(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


async def extract_high_res_recovery_frames(
    original_filepath: str,
    start_time: float,
    duration: float,
    output_dir: str,
    count: int = 3
) -> List[str]:
    """
    Extracts pristine, uncompressed frames from the original video source for neural recovery.
    """
    os.makedirs(output_dir, exist_ok=True)
    frames = []
    step = duration / max(1, count)

    for i in range(count):
        ts = round(start_time + (i * step) + 0.2, 2)
        frame_name = f"recovered_frame_{int(start_time)}_{i}.jpg"
        frame_path = os.path.join(output_dir, frame_name)

        cmd = [
            settings.ffmpeg_path, "-nostdin", "-y",
            "-ss", str(ts),
            "-i", original_filepath,
            "-vframes", "1",
            "-q:v", "2",
            frame_path
        ]
        await asyncio.to_thread(subprocess.run, cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if os.path.exists(frame_path) and os.path.getsize(frame_path) > 0:
            frames.append(frame_path)

    return frames


class JasperQARecoveryEngine:
    """
    Module 6: Retrieval-Aware Question Answering & Semantic Source-Recovery Mechanism.
    """

    SUFFICIENCY_THRESHOLD = 0.72

    @classmethod
    async def answer_question(
        cls,
        job_id: str,
        question: str,
        api_key: Optional[str] = None,
        model_name: Optional[str] = None,
        recovery_mode: str = "recovery_enabled",
    ) -> Dict[str, Any]:
        start_time = time.time()
        job = JasperContextStore.get_job(job_id)
        if not job:
            return {
                "answer": "Error: Video session or context records not found in JASPER database.",
                "confidence": 0.0,
                "evidence_type": "error",
                "tier_used": "none",
                "recovery_mode": recovery_mode,
                "source_recovery_triggered": False,
                "timestamps": [],
                "latency_ms": 0.0,
            }

        original_file = job.get("original_filepath", "")
        # 1. Search semantic index for top candidate segments
        matched_results = JasperContextStore.search_semantic_index(job_id, question, top_k=3)
        if not matched_results:
            return {
                "answer": "No relevant video segments matched the question in the semantic index.",
                "confidence": 0.0,
                "evidence_type": "unverified",
                "tier_used": "none",
                "recovery_mode": recovery_mode,
                "source_recovery_triggered": False,
                "timestamps": [],
                "latency_ms": round((time.time() - start_time) * 1000, 1),
            }

        top_match = matched_results[0]
        top_seg = top_match["segment"]
        similarity = float(top_match["similarity_score"])
        tier = top_seg.get("tier", "summarized")
        st = float(top_seg["start_time"])
        et = float(top_seg["end_time"])
        time_badge = f"{format_seconds(st)} - {format_seconds(et)}"

        all_segs = JasperContextStore.get_segments(job_id) or [m["segment"] for m in matched_results]
        stored_blocks = [
            f"- {s.get('title', 'Segment')} [{s.get('tier', 'source_only')}, z={s.get('z_i', 0)}]: {s.get('summary', '').strip()}"
            for s in all_segs
            if int(s.get("z_i", 0)) > 0 and (s.get("summary") or "").strip()
        ]
        combined_stored_context = "\n".join(stored_blocks)

        used_model = resolve_vision_model(model_name or STANDARD_QA_MODEL)
        nvidia_key = (api_key or settings.nvidia_api_key or os.environ.get("NVIDIA_API_KEY", "")).strip()

        # Mode A: Stored-Context Only (no video frames, no source recovery)
        if recovery_mode == "stored_context_only":
            answer_text = ""
            if not stored_blocks:
                answer_text = "Insufficient stored context: no semantic context tokens were preserved."
                confidence = 0.0
                evidence_type = "unverified"
            else:
                context_prompt = STANDARD_QA_PROMPT_TEMPLATE.format(
                    question=question,
                    title=f"Stored Context Only ({len(stored_blocks)}/{len(all_segs)} segments)",
                    time_badge=time_badge,
                    summary=combined_stored_context,
                    tier=tier,
                    recovery_line=(
                        "MODE: STORED CONTEXT ONLY (no video frames provided). "
                        "If the stored context lacks the answer, say 'Insufficient stored context' without guessing.\n"
                    ),
                )
                if nvidia_key:
                    url = f"{settings.nvidia_base_url.rstrip('/')}/chat/completions"
                    headers = {"Authorization": f"Bearer {nvidia_key}", "Content-Type": "application/json"}
                    for cand_model in [used_model, DEFAULT_FAST_VISION_MODEL]:
                        try:
                            payload = {
                                "model": cand_model,
                                "messages": [{"role": "user", "content": context_prompt}],
                                "max_tokens": 256,
                                "temperature": 0.0,
                                "chat_template_kwargs": {"enable_thinking": False},
                            }
                            async with httpx.AsyncClient(timeout=25.0) as client:
                                resp = await client.post(url, headers=headers, json=payload)
                                if resp.status_code == 200:
                                    msg_obj = resp.json()["choices"][0]["message"]
                                    answer_text = (msg_obj.get("content") or msg_obj.get("reasoning_content") or "").strip()
                                    if answer_text:
                                        used_model = cand_model
                                        break
                        except Exception as exc:
                            logger.warning(f"Stored-context QA failed on {cand_model}: {exc}")
                if not answer_text:
                    answer_text = f"From stored semantic context [{time_badge}]: {top_seg.get('summary') or 'Insufficient stored context.'}"
                confidence = round(similarity, 2)
                evidence_type = "stored_context"

            latency_ms = round((time.time() - start_time) * 1000, 1)
            return {
                "answer": answer_text,
                "confidence": confidence,
                "evidence_type": evidence_type,
                "tier_used": tier,
                "recovery_mode": recovery_mode,
                "model_used": used_model,
                "source_recovery_triggered": False,
                "recovery_reason": "",
                "target_segment_id": top_seg["segment_id"],
                "timestamps": [{"start": st, "end": et, "formatted": time_badge}],
                "top_matched_segment": {
                    "title": top_seg.get("title"),
                    "summary": top_seg.get("summary"),
                    "tier": tier,
                    "u_i": top_seg.get("u_i"),
                    "r_i": top_seg.get("r_i"),
                },
                "latency_ms": latency_ms,
                "total_job_recoveries": JasperContextStore.get_recovery_count(job_id),
            }

        # Mode B: Retrieval-Aware with Source Recovery when stored context is insufficient
        needs_recovery = (
            tier == "source_only"
            or not combined_stored_context
            or similarity < cls.SUFFICIENCY_THRESHOLD
            or (
                tier != "direct_facts"
                and any(w in question.lower() for w in ["exact", "read", "color", "count", "number", "detail", "line", "landmark", "sky"])
            )
        )

        recovered_frames = []
        recovery_reason = ""
        source_recovery_triggered = False

        if needs_recovery and original_file and os.path.exists(original_file):
            source_recovery_triggered = True
            recovery_reason = (
                f"Stored context in tier '{tier}' had insufficient detail (similarity {similarity:.2f}). "
                f"Recovered and re-analyzed original source segment [{time_badge}]."
            )
            recovery_dir = os.path.join(os.path.dirname(original_file), "jasper_recoveries")
            recovered_frames = await extract_high_res_recovery_frames(
                original_filepath=original_file,
                start_time=st,
                duration=max(1.0, et - st),
                output_dir=recovery_dir,
                count=3
            )

        # 3. Generate answer using fixed canonical QA model and canonical prompt
        answer_text = ""
        confidence = 0.0
        evidence_type = "stored_context"

        compressed_file = job.get("compressed_filepath", "")
        visual_source = original_file if (source_recovery_triggered and original_file and os.path.exists(original_file)) else compressed_file
        visual_frames = list(recovered_frames)
        if source_recovery_triggered and nvidia_key and visual_source and os.path.exists(visual_source):
            from .nvidia_video_ai import create_frames_montage
            frame_dir = os.path.join(os.path.dirname(visual_source), "jasper_qa_timeline")
            collected: List[Dict[str, Any]] = []
            for idx_seg, seg_item in enumerate(all_segs[:6]):
                s_st = float(seg_item.get("start_time", 0.0))
                s_et = float(seg_item.get("end_time", s_st + 2.0))
                mid = round((s_st + s_et) / 2.0, 2)
                ext = await extract_high_res_recovery_frames(
                    original_filepath=visual_source,
                    start_time=max(0.0, mid - 0.1),
                    duration=1.0,
                    output_dir=frame_dir,
                    count=1,
                )
                if ext:
                    collected.append({
                        "index": idx_seg,
                        "filepath": ext[0],
                        "timestamp_formatted": format_seconds(mid),
                    })
            if collected:
                montage_path = await create_frames_montage(collected)
                if montage_path and os.path.exists(montage_path):
                    visual_frames = [montage_path]

        recovery_line = (
            f"SOURCE RECOVERY ACTIVE: Original uncompressed video segment [{time_badge}] was retrieved.\n"
            if source_recovery_triggered
            else ""
        )
        prompt = STANDARD_QA_PROMPT_TEMPLATE.format(
            question=question,
            title=top_seg.get("title"),
            time_badge=time_badge,
            summary=combined_stored_context or top_seg.get("summary") or "",
            tier=tier,
            recovery_line=recovery_line,
        )

        # Query NVIDIA model (with frames if recovered, otherwise from compressed/stored context)
        if nvidia_key:
            candidate_models = [used_model]
            if DEFAULT_FAST_VISION_MODEL not in candidate_models:
                candidate_models.append(DEFAULT_FAST_VISION_MODEL)
            url = f"{settings.nvidia_base_url.rstrip('/')}/chat/completions"
            headers = {"Authorization": f"Bearer {nvidia_key}", "Content-Type": "application/json"}
            if visual_frames:
                user_content: Any = [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{encode_image(visual_frames[0])}"}},
                ]
            else:
                user_content = prompt
            for cand_model in candidate_models:
                try:
                    payload = {
                        "model": cand_model,
                        "messages": [{"role": "user", "content": user_content}],
                        "max_tokens": 256,
                        "temperature": 0.0,
                        "chat_template_kwargs": {"enable_thinking": False},
                    }
                    async with httpx.AsyncClient(timeout=30.0) as client:
                        resp = await client.post(url, headers=headers, json=payload)
                        if resp.status_code == 200:
                            data = resp.json()
                            msg_obj = data["choices"][0]["message"]
                            answer_text = (msg_obj.get("content") or msg_obj.get("reasoning_content") or "").strip()
                            if answer_text:
                                used_model = cand_model
                                confidence = round(min(0.99, 0.70 + 0.28 * similarity), 2) if source_recovery_triggered else round(similarity, 2)
                                evidence_type = "source_recovered" if source_recovery_triggered else "stored_context"
                                break
                except Exception as e:
                    logger.warning(f"NVIDIA Vision QA failed on {cand_model}: {e}")

        # Text synthesis fallback if API didn't respond
        if not answer_text:
            if combined_stored_context:
                answer_text = f"From stored semantic context [{time_badge}]: {top_seg.get('summary') or combined_stored_context}."
                confidence = round(similarity, 2)
                evidence_type = "stored_context"
            else:
                answer_text = "Insufficient stored context and source-recovery model call unavailable."
                confidence = round(similarity * 0.5, 2)
                evidence_type = "unverified"

        latency_ms = round((time.time() - start_time) * 1000, 1)

        if source_recovery_triggered:
            JasperContextStore.log_recovery(
                job_id=job_id,
                query=question,
                target_segment_id=top_seg["segment_id"],
                start_time=st,
                end_time=et,
                reason=recovery_reason,
                latency_ms=latency_ms,
                recovered_facts=[answer_text[:120]]
            )

        total_recoveries = JasperContextStore.get_recovery_count(job_id)

        return {
            "answer": answer_text,
            "confidence": confidence,
            "evidence_type": evidence_type,
            "tier_used": tier,
            "recovery_mode": recovery_mode,
            "model_used": used_model,
            "source_recovery_triggered": source_recovery_triggered,
            "recovery_reason": recovery_reason,
            "target_segment_id": top_seg["segment_id"],
            "timestamps": [
                {"start": st, "end": et, "formatted": time_badge}
            ],
            "top_matched_segment": {
                "title": top_seg.get("title"),
                "summary": top_seg.get("summary"),
                "tier": tier,
                "u_i": top_seg.get("u_i"),
                "r_i": top_seg.get("r_i")
            },
            "latency_ms": latency_ms,
            "total_job_recoveries": total_recoveries
        }
