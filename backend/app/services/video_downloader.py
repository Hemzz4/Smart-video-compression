import os
import re
import asyncio
import time
import yt_dlp

from ..config import settings
from ..utils.validation import validate_url
from ..utils.logger import logger
from ..jobs import manager


async def download_video(url: str, output_dir: str, job_id: str) -> str:
    validate_url(url)
    os.makedirs(output_dir, exist_ok=True)

    def save_video_info(info: dict):
        if not info or not job_id:
            return
        try:
            job = manager.get_job(job_id)
            if job:
                meta = job.metadata.copy() if job.metadata else {}
                if info.get("title"):
                    meta["video_title"] = info.get("title")
                raw_chapters = info.get("chapters")
                desc = info.get("description", "") or ""
                meta["video_description"] = desc[:3000]

                parsed_chapters = []
                if raw_chapters and isinstance(raw_chapters, list):
                    for ch in raw_chapters:
                        st = float(ch.get("start_time", 0.0))
                        et = float(ch.get("end_time", 0.0))
                        if et > st:
                            parsed_chapters.append({
                                "title": ch.get("title", "Topic"),
                                "start_time": round(st, 1),
                                "end_time": round(et, 1)
                            })
                elif desc:
                    for line in desc.splitlines():
                        m = re.match(r'^\s*(?:(\d{1,2}):)?(\d{1,2}):(\d{2})\s+[-–—: ]*\s*(.+)$', line.strip())
                        if m:
                            h, mins, secs, title = m.groups()
                            h_val = int(h) if h else 0
                            st = float(h_val * 3600 + int(mins) * 60 + int(secs))
                            parsed_chapters.append({"start_time": st, "title": title.strip()})
                    if len(parsed_chapters) >= 2:
                        parsed_chapters.sort(key=lambda x: x["start_time"])
                        dur = float(info.get("duration", 0.0)) or 0.0
                        for idx_c in range(len(parsed_chapters)):
                            cur = parsed_chapters[idx_c]
                            nxt_st = parsed_chapters[idx_c + 1]["start_time"] if idx_c + 1 < len(parsed_chapters) else dur
                            cur["end_time"] = round(nxt_st if nxt_st > cur["start_time"] else cur["start_time"] + 60.0, 1)
                            cur["start_time"] = round(cur["start_time"], 1)
                    else:
                        parsed_chapters = []

                if parsed_chapters:
                    meta["youtube_chapters"] = parsed_chapters
                    logger.info(f"Extracted {len(parsed_chapters)} YouTube chapters for job {job_id}")

                manager.update_job(job_id, metadata=meta)
        except Exception as e:
            logger.warning(f"Could not save video extra metadata from yt-dlp: {e}")

    def find_downloaded_file(base_name: str = None) -> str:
        """Find the downloaded video file in output_dir."""
        valid_exts = tuple(settings.allowed_extensions_list)
        
        # 1. First check exact basename match
        if base_name:
            for file in os.listdir(output_dir):
                full_path = os.path.join(output_dir, file)
                if (
                    os.path.isfile(full_path)
                    and os.path.splitext(full_path)[0] == base_name
                    and full_path.lower().endswith(valid_exts)
                    and os.path.getsize(full_path) > 0
                ):
                    return full_path

        # 2. Check any non-empty video file in output_dir
        candidates = []
        for file in os.listdir(output_dir):
            full_path = os.path.join(output_dir, file)
            if (
                os.path.isfile(full_path)
                and full_path.lower().endswith(valid_exts)
                and os.path.getsize(full_path) > 0
            ):
                candidates.append((os.path.getmtime(full_path), full_path))

        if candidates:
            # Return most recently modified file
            candidates.sort(reverse=True)
            return candidates[0][1]

        return None

    def run_ytdlp():
        # Multi-tiered configuration strategies to bypass YouTube 403 and SABR issues
        strategies = [
            # Tier 1: Modern Deno challenge solver with web_embedded/tv/web/mweb player client & IPv4
            {
                "outtmpl": os.path.join(output_dir, "input.%(ext)s"),
                "format": (
                    f"bestvideo[height<={settings.youtube_max_height}][ext=mp4]+bestaudio[ext=m4a]/"
                    f"bestvideo[height<={settings.youtube_max_height}]+bestaudio/"
                    f"best[height<={settings.youtube_max_height}]"
                    f"/best"
                ),
                "noplaylist": True,
                "source_address": "0.0.0.0",  # Force IPv4 to prevent YouTube CDN 403
                "js_runtimes": {"deno": {}},
                "extractor_args": {
                    "youtube": {
                        "player_client": ["web_embedded", "web", "tv", "mweb", "android"],
                        "player_skip": ["webpage", "configs"],
                    }
                },
                "http_headers": {
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                    "Accept-Language": "en-US,en;q=0.9",
                },
                "socket_timeout": 60,
                "retries": 5,
                "fragment_retries": 5,
                "windowsfilenames": True,
                "quiet": True,
                "no_warnings": False,
            },
            # Tier 2: Android / Mobile client fallback with unified best format
            {
                "outtmpl": os.path.join(output_dir, "input.%(ext)s"),
                "format": f"best[height<={settings.youtube_max_height}]/best",
                "noplaylist": True,
                "source_address": "0.0.0.0",
                "js_runtimes": {"deno": {}},
                "extractor_args": {
                    "youtube": {
                        "player_client": ["android", "mweb"],
                    }
                },
                "socket_timeout": 60,
                "retries": 5,
                "windowsfilenames": True,
                "quiet": True,
                "no_warnings": False,
            },
        ]

        last_error = None

        for strategy_idx, ydl_opts in enumerate(strategies):
            logger.info(f"Attempting video download for job {job_id} using strategy {strategy_idx + 1}")
            try:
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    info = ydl.extract_info(url, download=True)
                    expected_filename = ydl.prepare_filename(info)
                    base_name = os.path.splitext(expected_filename)[0]

                    save_video_info(info)
                    # Give Windows a moment to flush file handles
                    time.sleep(1)

                    matched = find_downloaded_file(base_name)
                    if matched:
                        logger.info(f"Successfully downloaded video: {matched} ({os.path.getsize(matched)} bytes)")
                        return matched

            except Exception as e:
                last_error = e
                logger.warning(f"Download strategy {strategy_idx + 1} failed for {url}: {e}")
                time.sleep(1)
                continue

        # Final check if file exists despite any non-critical exceptions
        final_check = find_downloaded_file()
        if final_check:
            return final_check

        if last_error:
            raise last_error

        raise Exception("yt-dlp finished but the downloaded video file could not be found.")

    try:
        downloaded_file = await asyncio.to_thread(run_ytdlp)
        return downloaded_file

    except Exception as e:
        raise Exception(f"Download failed: {str(e)}")