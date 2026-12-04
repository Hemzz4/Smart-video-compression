import os
import json
import base64
import asyncio
import subprocess
from typing import List, Dict, Any, Optional
import httpx
from ..config import settings
from ..utils.logger import logger
from ..utils.ffmpeg import extract_metadata


def format_seconds(seconds: float) -> str:
    """Format seconds into HH:MM:SS or MM:SS format."""
    seconds = max(0.0, float(seconds))
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def encode_image_base64(image_path: str) -> str:
    """Encode an image file into base64 string."""
    with open(image_path, "rb") as image_file:
        return base64.b64encode(image_file.read()).decode("utf-8")


async def extract_qa_frames(
    filepath: str,
    output_dir: str,
    target_frame_count: int = 6
) -> Dict[str, Any]:
    """
    Fast extraction of representative keyframes across the video duration for AI visual reasoning.
    Scales frames down to max 1280x720 for optimal API performance and low latency.
    """
    os.makedirs(output_dir, exist_ok=True)
    metadata = await extract_metadata(filepath)
    duration = float(metadata.get("duration", 10.0))

    if duration <= 0:
        duration = 10.0

    # Determine frame timestamps distributed across video
    count = max(3, min(target_frame_count, 12))
    if duration <= 3.0:
        # Very short clip: sample near beginning, middle, and end
        timestamps = [round(duration * r, 2) for r in [0.2, 0.5, 0.8]]
    else:
        # Evenly distribute sample points, avoiding extreme edges (e.g. 5% to 95%)
        step = (duration * 0.90) / (count - 1) if count > 1 else duration / 2
        start_offset = duration * 0.05
        timestamps = [round(start_offset + (i * step), 2) for i in range(count)]

    frames = []

    def extract_single_frame(idx: int, ts: float) -> Optional[Dict[str, Any]]:
        frame_filename = f"qa_frame_{idx}_{int(ts)}s.jpg"
        frame_path = os.path.join(output_dir, frame_filename)

        # Scale down to max 1280x720 preserving aspect ratio to save payload bandwidth
        command = [
            settings.ffmpeg_path,
            "-y",
            "-ss", str(ts),
            "-i", filepath,
            "-vframes", "1",
            "-vf", "scale='min(1280,iw)':'min(720,ih)':force_original_aspect_ratio=decrease",
            "-q:v", "3",
            frame_path
        ]

        try:
            res = subprocess.run(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                check=False
            )
            if os.path.exists(frame_path) and os.path.getsize(frame_path) > 0:
                return {
                    "index": idx,
                    "filename": frame_filename,
                    "filepath": frame_path,
                    "timestamp": ts,
                    "timestamp_formatted": format_seconds(ts),
                    "size_bytes": os.path.getsize(frame_path)
                }
        except Exception as err:
            logger.warning(f"Failed to extract frame at {ts}s: {err}")
        return None

    # Run extractions concurrently in thread pool
    tasks = [asyncio.to_thread(extract_single_frame, i, ts) for i, ts in enumerate(timestamps)]
    results = await asyncio.gather(*tasks)

    for r in results:
        if r is not None:
            frames.append(r)

    # Fallback if no frames were extracted: try grabbing frame at 0.0s
    if not frames:
        fallback_path = os.path.join(output_dir, "qa_frame_fallback.jpg")
        fallback_cmd = [
            settings.ffmpeg_path,
            "-y",
            "-i", filepath,
            "-vframes", "1",
            fallback_path
        ]
        await asyncio.to_thread(subprocess.run, fallback_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if os.path.exists(fallback_path):
            frames.append({
                "index": 0,
                "filename": "qa_frame_fallback.jpg",
                "filepath": fallback_path,
                "timestamp": 0.0,
                "timestamp_formatted": "00:00",
                "size_bytes": os.path.getsize(fallback_path)
            })

    return {
        "metadata": metadata,
        "frames": frames,
        "duration_formatted": format_seconds(duration)
    }


async def create_frames_montage(frames: Any) -> Optional[str]:
    """
    Create a composite image grid from multiple keyframes so NVIDIA NIM (which enforces 1 image per prompt)
    can visually inspect multiple timestamps across the video simultaneously.
    """
    valid_fps = []
    for f in frames:
        p = f if isinstance(f, str) else (f.get("filepath") if isinstance(f, dict) else None)
        if p and os.path.exists(p):
            valid_fps.append(p)

    if not valid_fps:
        return None
    if len(valid_fps) == 1:
        return valid_fps[0]

    # Select up to 4 evenly distributed frames for a clean 2x2 grid
    if len(valid_fps) <= 4:
        selected = valid_fps
    else:
        indices = [0, len(valid_fps)//3, (2*len(valid_fps))//3, len(valid_fps)-1]
        selected = [valid_fps[i] for i in indices]

    first_dir = os.path.dirname(selected[0])
    output_path = os.path.join(first_dir, "qa_montage_grid.jpg")

    n = len(selected)
    if n == 2:
        filter_str = "[0:v][1:v]hstack=inputs=2,scale='min(1280,iw)':'min(720,ih)':force_original_aspect_ratio=decrease[v]"
    elif n == 3:
        filter_str = "[0:v][1:v][2:v]hstack=inputs=3,scale='min(1280,iw)':'min(720,ih)':force_original_aspect_ratio=decrease[v]"
    else:
        filter_str = "[0:v][1:v][2:v][3:v]xstack=inputs=4:layout=0_0|w0_0|0_h0|w0_h0,scale='min(1280,iw)':'min(720,ih)':force_original_aspect_ratio=decrease[v]"

    cmd = [settings.ffmpeg_path, "-y"]
    for fp in selected:
        cmd.extend(["-i", fp])
    cmd.extend(["-filter_complex", filter_str, "-map", "[v]", "-q:v", "4", output_path])

    try:
        res = await asyncio.to_thread(
            subprocess.run, cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False
        )
        if os.path.exists(output_path) and os.path.getsize(output_path) > 0:
            return output_path
    except Exception as e:
        logger.warning(f"Failed to create frame montage: {e}")

    # Fallback to the largest frame (most content detail)
    return max(valid_fps, key=lambda p: os.path.getsize(p) if os.path.exists(p) else 0)


DEFAULT_FAST_VISION_MODEL = "nvidia/nemotron-3.5-bolt-e4b"
DEFAULT_FLAGSHIP_VISION_MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"
DEFAULT_OMNI_VISION_MODEL = "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning"

FALLBACK_VISION_MODELS = [
    DEFAULT_FLAGSHIP_VISION_MODEL,
    DEFAULT_FAST_VISION_MODEL,
    DEFAULT_OMNI_VISION_MODEL,
]

DEPRECATED_VISION_MODEL_MAP = {
    "meta/llama-3.2-11b-vision-instruct": DEFAULT_FAST_VISION_MODEL,
    "meta/llama-3.2-90b-vision-instruct": DEFAULT_FLAGSHIP_VISION_MODEL,
}


def resolve_vision_model(model: Optional[str]) -> str:
    """Resolve user/config model name and map deprecated EOL NVIDIA NIM IDs to active models."""
    raw = (model or "").strip() or settings.nvidia_model or DEFAULT_FLAGSHIP_VISION_MODEL
    mapped = DEPRECATED_VISION_MODEL_MAP.get(raw.lower())
    if mapped:
        logger.warning(f"Remapping deprecated NVIDIA model '{raw}' -> '{mapped}'")
        return mapped
    return raw


async def ask_nvidia_vision(
    frames: List[Dict[str, Any]],
    message: str,
    video_metadata: Optional[Dict[str, Any]] = None,
    conversation_history: Optional[List[Dict[str, str]]] = None,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    base_url: Optional[str] = None
) -> Dict[str, Any]:
    """
    Send multimodal visual Q&A request to NVIDIA API Catalog (NVIDIA NIM).
    Utilizes active vision-language models such as `nvidia/nemotron-3.5-super-vl-120b-a12b`
    and `nvidia/nemotron-3.5-bolt-e4b`.
    """
    effective_key = (api_key or "").strip() or settings.nvidia_api_key.strip() or os.environ.get("NVIDIA_API_KEY", "").strip()

    if not effective_key:
        raise ValueError(
            "NVIDIA API Key is missing. Please provide your NVIDIA API key in the UI "
            "or set NVIDIA_API_KEY in the .env file. "
            "You can generate a free API key at https://build.nvidia.com"
        )

    effective_model = resolve_vision_model(model)
    effective_base_url = (base_url or "").strip() or settings.nvidia_base_url or "https://integrate.api.nvidia.com/v1"

    # Prepare video details for system prompt
    meta = video_metadata or {}
    duration = meta.get("duration", 0)
    duration_str = format_seconds(duration) if duration else "Unknown"
    resolution = meta.get("resolution", "Unknown")
    filename = meta.get("filename", "Video file")
    fps = meta.get("fps", "Unknown")

    timestamps_summary = ", ".join([f"{f.get('timestamp_formatted', '00:00')} (Frame {f.get('index', 0)+1})" for f in frames])

    system_prompt = (
        "You are an expert Educational and Conceptual Video Intelligence AI powered by NVIDIA Vision NIM.\n"
        "Your mission is to analyze, explain, and teach the concepts, theories, algorithms, equations, code, and topics shown or discussed in videos.\n\n"
        f"Video Context:\n"
        f"- Video Title / File: {filename}\n"
        f"- Total Duration: {duration_str}\n"
        f"- Resolution: {resolution} at {fps} fps\n"
        f"- Keyframe Samples Extracted at: {timestamps_summary}\n\n"
        "Core Capabilities & Instructions:\n"
        "1. DEEP CONCEPTUAL EXPLANATION & EDUCATIONAL BREAKDOWN (TOP PRIORITY):\n"
        "   - Read, transcribe, and analyze visible text, formulas, whiteboard equations, and diagrams.\n"
        "   - Identify and explain the core concept, algorithm, or theory being taught.\n"
        "2. UNPACK EQUATIONS, FORMULAS & ALGORITHMS:\n"
        "   - Transcribe visible mathematical equations or algorithms and explain each variable/step.\n"
        "3. REFERENCE VIDEO TIMESTAMPS & TIMELINE:\n"
        "   - Correlate concepts to timestamps where relevant.\n"
        "4. FAST, HIGH-DENSITY, STRUCTURED FORMAT:\n"
        "   - Use clean bold headings and bullet points. Deliver high-density, direct educational content without conversational filler or repetitive preamble so the user gets their answer quickly.\n"
    )

    messages = [
        {"role": "system", "content": system_prompt}
    ]

    # Append prior conversation history if provided (up to last 8 turns)
    if conversation_history:
        recent_history = conversation_history[-8:]
        for h in recent_history:
            role = h.get("role")
            content = h.get("content")
            if role in ["user", "assistant"] and content:
                messages.append({"role": role, "content": content})

    # Build current user message payload with text and encoded frame images
    user_content: List[Dict[str, Any]] = [
        {
            "type": "text",
            "text": (
                f"User Request: {message}\n\n"
                f"Analyze the visual frame(s) and explain the educational/technical concepts concisely and thoroughly in structured markdown:"
            )
        }
    ]

    # NVIDIA NIM restricts Llama 3.2 Vision to exactly 1 image per prompt.
    # We combine multi-timestamp frames into a single high-resolution timeline grid (or use the primary frame)
    target_image_path = await create_frames_montage(frames)

    if target_image_path and os.path.exists(target_image_path):
        try:
            b64_data = await asyncio.to_thread(encode_image_base64, target_image_path)
            user_content.append({
                "type": "image_url",
                "image_url": {
                    "url": f"data:image/jpeg;base64,{b64_data}"
                }
            })
        except Exception as read_err:
            logger.warning(f"Could not encode montage image {target_image_path}: {read_err}")

    messages.append({
        "role": "user",
        "content": user_content
    })

    endpoint = f"{effective_base_url.rstrip('/')}/chat/completions"
    headers = {
        "Authorization": f"Bearer {effective_key}",
        "Content-Type": "application/json",
        "Accept": "application/json"
    }

    # Build deduplicated ordered candidate chain so deprecated, unavailable, or overloaded models fall back seamlessly
    candidate_models: List[str] = []
    for m in [effective_model] + FALLBACK_VISION_MODELS:
        if m and m not in candidate_models:
            candidate_models.append(m)

    last_error: Optional[Exception] = None

    for idx, model_name in enumerate(candidate_models):
        is_fallback = idx > 0
        has_next = idx < len(candidate_models) - 1
        timeout_val = 45.0 if ("120b" in model_name.lower() and has_next) else 120.0

        if is_fallback:
            logger.warning(f"Attempting fallback to vision model: {model_name}")

        payload: Dict[str, Any] = {
            "model": model_name,
            "messages": messages,
            "max_tokens": 768,
            "temperature": 0.2,
            "top_p": 0.95
        }
        if any(tag in model_name.lower() for tag in ("nemotron", "mistral", "kimi", "glm")):
            payload["chat_template_kwargs"] = {"enable_thinking": False}

        try:
            async with httpx.AsyncClient(timeout=timeout_val) as client:
                resp = await client.post(endpoint, headers=headers, json=payload)

            if resp.status_code == 200:
                data = resp.json()
                choices = data.get("choices", [])
                if choices and "message" in choices[0]:
                    msg_obj = choices[0]["message"]
                    content = (msg_obj.get("content") or msg_obj.get("reasoning_content") or "").strip()
                    if not content:
                        if has_next:
                            logger.warning(f"Model {model_name} returned empty content. Trying fallback...")
                            continue
                        raise RuntimeError(f"NVIDIA model '{model_name}' returned an empty response.")
                    if is_fallback:
                        content += f"\n\n*(Note: Generated via fallback vision model `{model_name}`.)*"
                    return {
                        "response": content,
                        "model": model_name,
                        "fallback_used": is_fallback,
                        "frames_count": len(frames),
                        "usage": data.get("usage", {})
                    }
                raise RuntimeError("NVIDIA API returned 200 OK but response structure was unexpected.")

            err_text = resp.text
            try:
                err_json = resp.json()
                if "error" in err_json:
                    err_text = err_json["error"].get("message", err_text)
                elif "detail" in err_json:
                    err_text = str(err_json["detail"])
            except Exception:
                pass

            if resp.status_code == 401:
                raise ValueError(
                    f"Invalid NVIDIA API Key (HTTP 401). "
                    f"Please verify your key from build.nvidia.com. Detail: {err_text}"
                )
            elif resp.status_code == 429:
                if not has_next:
                    raise RuntimeError(
                        f"NVIDIA API Rate Limit or Credit Limit reached (HTTP 429). "
                        f"Please wait a few moments or check your credits on build.nvidia.com. Detail: {err_text}"
                    )
                logger.warning(f"Rate limit on {model_name}, trying next candidate...")
                continue
            elif resp.status_code in (502, 503, 504):
                if has_next:
                    logger.warning(f"NVIDIA API returned HTTP {resp.status_code} for {model_name}. Trying next fallback model...")
                    continue
                raise RuntimeError(f"NVIDIA API Service Temporarily Unavailable (HTTP {resp.status_code}): {err_text}")
            elif resp.status_code in (404, 410):
                if has_next:
                    logger.warning(f"Model {model_name} unavailable (HTTP {resp.status_code}). Trying next fallback model...")
                    continue
                raise ValueError(
                    f"NVIDIA Model '{model_name}' unavailable (HTTP {resp.status_code}). "
                    f"Detail: {err_text}"
                )
            else:
                if has_next:
                    logger.warning(f"NVIDIA API HTTP {resp.status_code} for {model_name}: {err_text}. Trying fallback...")
                    continue
                raise RuntimeError(f"NVIDIA API Error (HTTP {resp.status_code}): {err_text}")

        except (httpx.ReadTimeout, httpx.ConnectTimeout) as to_err:
            last_error = to_err
            if has_next:
                logger.warning(f"NVIDIA API request to {model_name} timed out after {timeout_val}s. Switching to {candidate_models[idx + 1]}...")
                continue
            raise RuntimeError(
                f"NVIDIA API took too long to generate a response. "
                f"The model may be experiencing high load on build.nvidia.com. "
                f"Try selecting '{DEFAULT_FAST_VISION_MODEL}' for lower latency."
            )
        except Exception as ex:
            last_error = ex
            if has_next and not isinstance(ex, ValueError):
                logger.warning(f"Error on {model_name}: {ex}. Trying next fallback...")
                continue
            raise ex

    if last_error:
        raise last_error
    raise RuntimeError("Failed to obtain a response from NVIDIA API.")
