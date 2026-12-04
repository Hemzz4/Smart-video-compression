import os
import re
import asyncio
import base64
import json
import google.generativeai as genai
from ..jobs import manager
from ..config import settings
from ..utils.logger import logger
from .nvidia_video_ai import create_frames_montage


def encode_image(image_path: str) -> str:
    with open(image_path, "rb") as image_file:
        return base64.b64encode(image_file.read()).decode('utf-8')


def format_seconds(seconds: float) -> str:
    """Format seconds into MM:SS or HH:MM:SS."""
    seconds = max(0.0, float(seconds))
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def format_human_duration(seconds: float) -> str:
    """Format duration into readable string like '2m 15s' or '45s'."""
    seconds = max(0.0, float(seconds))
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    if h > 0:
        return f"{h}h {m}m"
    if m > 0:
        return f"{m}m {s}s"
    return f"{s}s"


def compute_context_strategy(
    category: str = "",
    context_text: str = "",
    priority: str = "",
    width: int = 1920,
    height: int = 1080,
    fps: float = 30.0
) -> dict:
    """
    Computes deterministic compression parameters based on video semantic context.
    """
    cat_lower = (category or "").lower()
    ctx_lower = (context_text or "").lower()
    prio_lower = (priority or "").lower()

    crf = "26"
    preset = "faster"
    tune = ""
    target_audio_bitrate = "128k"
    global_reason = "Adaptive context-guided encoding applied."

    if "code" in cat_lower or "screencast" in cat_lower or "code" in ctx_lower or prio_lower == "crisp_text":
        crf = "24"
        preset = "medium"
        tune = "stillimage"
        global_reason = "High crispness retained for sharp text, IDE syntax, and code fonts."

    if "gaming" in cat_lower or "action" in cat_lower or prio_lower == "smooth_motion":
        crf = "23"
        preset = "fast"
        tune = "film"
        global_reason = "Optimized for high-tempo fluid motion and camera dynamics."

    if "lecture" in cat_lower or "slide" in cat_lower:
        crf = "25"
        preset = "medium"
        tune = "stillimage"
        target_audio_bitrate = "96k"
        global_reason = "Optimized for lecture slide preservation and intelligible spoken dialogue."

    return {
        "context_applied": True,
        "crf": crf,
        "preset": preset,
        "tune": tune,
        "target_audio_bitrate": target_audio_bitrate,
        "global_reason": global_reason
    }


async def process_ai_optimization(job_id: str, filepath: str):
    """
    Phase 3: AI Optimization & Topic Segmentation
    - Evaluates visual semantics and content progression.
    - Determines optimal FFmpeg compression profile.
    - Segments lecture/video into timestamped topics with exact start-to-end seconds for clipping.
    """
    try:
        manager.update_job(
            job_id,
            stage_number=4,
            progress=10,
            message="Starting AI Semantic & Topic Analysis..."
        )

        job = manager.get_job(job_id)
        if not job or not job.metadata:
            raise Exception("Job metadata not found.")

        metadata = job.metadata
        scene_analysis = metadata.get("scene_analysis", {})
        frames = scene_analysis.get("representative_frames", [])
        
        width = int(metadata.get("width", 1920) or 1920)
        height = int(metadata.get("height", 1080) or 1080)
        fps = float(metadata.get("fps", 30.0) or 30.0)
        duration = float(metadata.get("duration", 0.0) or 0.0)
        if duration <= 0:
            duration = 60.0

        yt_chapters = metadata.get("youtube_chapters", [])
        video_title = metadata.get("video_title", "")

        # Target resolution scaling (max 1080p for efficiency)
        target_width, target_height = width, height
        if height > 1080:
            target_height = 1080
            target_width = int((width / height) * 1080)
            target_width = target_width - (target_width % 2)

        global_strategy = {
            "target_resolution": f"{target_width}x{target_height}",
            "target_video_codec": "libx264",
            "target_audio_codec": "aac",
            "target_audio_bitrate": "128k",
            "global_reason": "Adaptive semantic encoding applied.",
            "crf": "26",
            "preset": "faster",
            "tune": "",
            "chapters": []
        }

        # Build prompt instructing the model to both optimize encoding and detect topic segments
        prompt = (
            f"You are an expert video compression and educational lecture intelligence AI.\n"
            f"Video Information:\n"
            f"- Title: {video_title or 'Educational Video / Lecture'}\n"
            f"- Resolution: {width}x{height} at {fps} fps\n"
            f"- Total Duration: {duration:.1f} seconds ({format_seconds(duration)})\n\n"
            f"Representative keyframes and scene boundaries across the entire timeline are provided.\n\n"
            f"The user wants topic-based segmentation so they know: 'from this second to that second is this content', "
            f"enabling them to download specific lecture topics or sub-sections individually.\n\n"
            f"Your tasks:\n"
            f"1. Compression Strategy: Determine optimal FFmpeg parameters: 'crf' ('22'-'28'), 'preset' ('faster' or 'medium'), "
            f"'tune' ('stillimage' for slides/code, 'film' for camera/motion, 'animation', or ''), and 'global_reason'.\n"
            f"2. Lecture Topic Segmentation: Break down the video into 2 to 5 distinct, sequential topic modules covering "
            f"from 0.0s to {duration:.1f}s without gaps. If the lecture contains multiple concepts, identify each topic.\n"
            f"For each topic include:\n"
            f"  - 'topic_id': integer (1, 2, 3...)\n"
            f"  - 'title': concise topic title (e.g. 'LZ77 Sliding Window & Lookahead Buffer')\n"
            f"  - 'start_time': start timestamp in seconds (float)\n"
            f"  - 'end_time': end timestamp in seconds (float)\n"
            f"  - 'summary': 1-2 sentences clearly describing what is taught or shown in this time window\n"
            f"  - 'key_concepts': list of key terms/formulas (e.g. ['Search Buffer', 'Offset', 'Match Length'])\n\n"
            f"Respond strictly in valid JSON without markdown formatting:\n"
            f"{{\n"
            f"  \"crf\": \"26\",\n"
            f"  \"preset\": \"faster\",\n"
            f"  \"tune\": \"stillimage\",\n"
            f"  \"global_reason\": \"Explanation of encoding choices.\",\n"
            f"  \"chapters\": [\"Topic 1\", \"Topic 2\"],\n"
            f"  \"topics\": [\n"
            f"    {{\n"
            f"      \"topic_id\": 1,\n"
            f"      \"title\": \"Introduction & Overview\",\n"
            f"      \"start_time\": 0.0,\n"
            f"      \"end_time\": {min(60.0, duration):.1f},\n"
            f"      \"summary\": \"Introduces core ideas and background theory.\",\n"
            f"      \"key_concepts\": [\"Overview\", \"Foundations\"]\n"
            f"    }}\n"
            f"  ]\n"
            f"}}"
        )

        keys = settings.gemini_keys_list
        nvidia_key = (settings.nvidia_api_key or os.environ.get("NVIDIA_API_KEY", "")).strip()

        response_text = None

        # 1. Try NVIDIA Vision with composite frames montage (enforces 1 image per request)
        if nvidia_key and frames:
            manager.update_job(job_id, progress=35, message="NVIDIA Vision is analyzing semantic topics...")
            try:
                import httpx
                montage_image = await create_frames_montage(frames)
                chosen_image = montage_image if (montage_image and os.path.exists(montage_image)) else (frames[0] if os.path.exists(frames[0]) else None)

                if chosen_image:
                    from .nvidia_video_ai import resolve_vision_model
                    resolved_model = resolve_vision_model(settings.nvidia_model)
                    url = f"{settings.nvidia_base_url.rstrip('/')}/chat/completions"
                    headers = {
                        "Authorization": f"Bearer {nvidia_key}",
                        "Content-Type": "application/json"
                    }
                    user_content = [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/jpeg;base64,{encode_image(chosen_image)}"}
                        }
                    ]
                    payload = {
                        "model": resolved_model,
                        "messages": [{"role": "user", "content": user_content}],
                        "max_tokens": 1024,
                        "temperature": 0.2,
                        "chat_template_kwargs": {"enable_thinking": False},
                    }
                    async with httpx.AsyncClient(timeout=45.0) as client:
                        resp = await client.post(url, headers=headers, json=payload)
                        if resp.status_code == 200:
                            msg_obj = resp.json()["choices"][0]["message"]
                            response_text = msg_obj.get("content") or msg_obj.get("reasoning_content") or ""
                            logger.info("Successfully analyzed video topics with NVIDIA Vision!")
                        else:
                            logger.warning(f"NVIDIA Vision HTTP {resp.status_code}: {resp.text}")
            except Exception as nv_err:
                logger.warning(f"NVIDIA Vision optimization attempted but failed: {nv_err}")

        # 2. Try Gemini Vision fallback if NVIDIA didn't produce a response
        if not response_text and keys and frames:
            manager.update_job(job_id, progress=45, message="Gemini Vision is analyzing semantic topics...")
            current_key_idx = 0
            genai.configure(api_key=keys[current_key_idx])
            model = genai.GenerativeModel('gemini-3.6-flash')
            content = [prompt]
            for frame in frames[:4]:
                if os.path.exists(frame):
                    content.append({
                        "mime_type": "image/jpeg",
                        "data": encode_image(frame)
                    })

            max_retries = 2
            for attempt in range(max_retries):
                try:
                    res = await asyncio.to_thread(model.generate_content, content)
                    response_text = res.text
                    break
                except Exception as api_err:
                    error_str = str(api_err)
                    error_type = type(api_err).__name__
                    if "429" in error_str or "ResourceExhausted" in error_type:
                        if current_key_idx < len(keys) - 1:
                            current_key_idx += 1
                            logger.warning(f"Rate limit hit. Rotating to Gemini key {current_key_idx+1}/{len(keys)}...")
                            manager.update_job(job_id, progress=50, message="Rate limit hit. Swapping to backup API key...")
                            genai.configure(api_key=keys[current_key_idx])
                            model = genai.GenerativeModel('gemini-3.6-flash')
                        else:
                            logger.warning("Gemini rate limit exhausted on all keys.")
                            break
                    else:
                        logger.warning(f"Gemini error: {api_err}")
                        break

        # Parse AI JSON response if available
        parsed_topics = []
        if response_text:
            ai_result = response_text.replace('```json', '').replace('```', '').strip()
            try:
                json_match = re.search(r'\{.*\}', ai_result, re.DOTALL)
                json_str = json_match.group(0) if json_match else ai_result
                parsed_result = json.loads(json_str)

                if parsed_result.get("crf"):
                    global_strategy["crf"] = str(parsed_result.get("crf"))
                if parsed_result.get("preset"):
                    global_strategy["preset"] = parsed_result.get("preset")
                if "tune" in parsed_result:
                    global_strategy["tune"] = parsed_result.get("tune")
                if parsed_result.get("global_reason"):
                    global_strategy["global_reason"] = parsed_result.get("global_reason")

                raw_topics = parsed_result.get("topics", [])
                if isinstance(raw_topics, list):
                    parsed_topics = raw_topics
            except Exception as e:
                logger.error(f"Failed to parse AI response: {e}")

        # Normalization of Topics
        normalized_topics = []

        if parsed_topics:
            for idx, t in enumerate(parsed_topics):
                try:
                    st = float(t.get("start_time", 0.0))
                    et = float(t.get("end_time", duration))
                    st = max(0.0, min(st, duration))
                    et = max(st + 1.0, min(et, duration))
                    title = str(t.get("title", f"Topic {idx + 1}")).strip() or f"Topic {idx + 1}"
                    summary = str(t.get("summary", "")).strip() or f"Lecture content from {format_seconds(st)} to {format_seconds(et)}"
                    kc = t.get("key_concepts", [])
                    if not isinstance(kc, list):
                        kc = []
                    
                    normalized_topics.append({
                        "topic_id": idx + 1,
                        "title": title,
                        "start_time": round(st, 1),
                        "end_time": round(et, 1),
                        "duration": round(et - st, 1),
                        "start_formatted": format_seconds(st),
                        "end_formatted": format_seconds(et),
                        "duration_formatted": format_human_duration(et - st),
                        "summary": summary,
                        "key_concepts": [str(c) for c in kc[:5]]
                    })
                except Exception:
                    continue

        # If YouTube native chapters or description chapters were extracted, prioritize or merge
        if not normalized_topics and yt_chapters:
            for idx, ch in enumerate(yt_chapters):
                st = float(ch.get("start_time", 0.0))
                et = float(ch.get("end_time", duration))
                st = max(0.0, min(st, duration))
                et = max(st + 1.0, min(et, duration))
                title = ch.get("title", f"Topic {idx + 1}")
                normalized_topics.append({
                    "topic_id": idx + 1,
                    "title": title,
                    "start_time": round(st, 1),
                    "end_time": round(et, 1),
                    "duration": round(et - st, 1),
                    "start_formatted": format_seconds(st),
                    "end_formatted": format_seconds(et),
                    "duration_formatted": format_human_duration(et - st),
                    "summary": f"Lecture segment: {title}. Covers content between {format_seconds(st)} and {format_seconds(et)}.",
                    "key_concepts": []
                })

        # Deterministic fallback topic segmentation ONLY when video appears to be lecture/educational content
        has_audio_track = bool(metadata.get("audio_codec") and metadata.get("audio_codec") != "none")
        ctx_cfg = metadata.get("context_compression") or {}
        ctx_cat = str(ctx_cfg.get("category") or "").lower()
        speech_detected = bool((scene_analysis.get("workflow_steps", {}).get("step_3_ocr_transcription") or {}).get("speech_detected"))
        is_lecture_content = bool(
            parsed_topics
            or yt_chapters
            or has_audio_track
            or speech_detected
            or any(k in ctx_cat for k in ("lecture", "slide", "code", "tutorial", "education"))
        )

        if not normalized_topics and is_lecture_content:
            if duration <= 60.0:
                splits = [(0.0, duration, "Complete Topic / Lecture Walkthrough", "Full educational presentation and concepts.")]
            elif duration <= 180.0:
                p1 = round(duration * 0.45, 1)
                splits = [
                    (0.0, p1, "Part 1: Introduction & Fundamentals", "Introduces core definitions, motivation, and theoretical basics."),
                    (p1, duration, "Part 2: Core Analysis & Applications", "Detailed explanation, practical formulas, and summary.")
                ]
            else:
                p1 = round(duration * 0.30, 1)
                p2 = round(duration * 0.70, 1)
                splits = [
                    (0.0, p1, "Topic 1: Introduction & Setup", "Foundational principles and initial overview of the topic."),
                    (p1, p2, "Topic 2: Core Concept Deep Dive", "In-depth breakdown of algorithms, proofs, and mechanisms."),
                    (p2, duration, "Topic 3: Examples, Implementation & Takeaways", "Real-world examples, implementation details, and wrap-up.")
                ]

            for idx, (st, et, title, desc) in enumerate(splits):
                normalized_topics.append({
                    "topic_id": idx + 1,
                    "title": title,
                    "start_time": round(st, 1),
                    "end_time": round(et, 1),
                    "duration": round(et - st, 1),
                    "start_formatted": format_seconds(st),
                    "end_formatted": format_seconds(et),
                    "duration_formatted": format_human_duration(et - st),
                    "summary": desc,
                    "key_concepts": [],
                    "is_fallback": True,
                })

        # Apply expert settings overrides if specified
        expert = metadata.get("expert_settings", {})
        if expert and isinstance(expert, dict):
            codec_choice = expert.get("codec")
            if codec_choice and codec_choice != "auto":
                global_strategy["target_video_codec"] = codec_choice
            res_choice = expert.get("resolution")
            if res_choice == "original":
                global_strategy["target_resolution"] = f"{width}x{height}"
            elif res_choice == "1080p":
                th = min(1080, height)
                tw = int((width / height) * th)
                tw -= tw % 2
                global_strategy["target_resolution"] = f"{tw}x{th}"
            elif res_choice == "720p":
                th = min(720, height)
                tw = int((width / height) * th)
                tw -= tw % 2
                global_strategy["target_resolution"] = f"{tw}x{th}"

        global_strategy["chapters"] = [t["title"] for t in normalized_topics]

        manager.update_job(job_id, progress=85, message="Finalizing lecture topic segments and compression plan...")

        new_metadata = metadata.copy()
        new_metadata["topics"] = normalized_topics
        new_metadata["is_lecture_content"] = is_lecture_content
        new_metadata["optimization_plan"] = global_strategy

        topic_word = "topic" if len(normalized_topics) == 1 else "topics"
        done_msg = (
            f"Detected {len(normalized_topics)} lecture {topic_word}. Ready for compression."
            if normalized_topics
            else "Compression optimization plan ready."
        )
        manager.update_job(
            job_id,
            stage_number=4,
            progress=100,
            message=done_msg,
            metadata=new_metadata
        )

        from .compression import process_compression
        asyncio.create_task(process_compression(job_id, filepath))

    except Exception as e:
        logger.error(f"AI OPTIMIZATION ERROR for job {job_id}: {type(e).__name__}: {e}", exc_info=True)

        manager.update_job(
            job_id,
            stage_number=4,
            progress=0,
            error=f"{type(e).__name__}: {e}",
            message="Failed to generate AI optimization strategy."
        )
