import os
import math
import json
import sqlite3
import hashlib
from typing import List, Dict, Any, Optional, Tuple
from ..utils.logger import logger

DB_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../storage/jasper_context.db"))


def _get_connection():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_context_db():
    """Initializes tables for JASPER semantic context and source-recovery records."""
    with _get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS jasper_jobs (
                job_id TEXT PRIMARY KEY,
                original_filepath TEXT,
                compressed_filepath TEXT,
                total_duration REAL,
                original_size_bytes INTEGER,
                compressed_size_bytes INTEGER,
                size_reduction_pct REAL,
                psnr_db REAL,
                ssim_score REAL,
                budget_v_bytes INTEGER,
                budget_t_tokens INTEGER,
                total_tokens_used INTEGER,
                lambda_tradeoff REAL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS jasper_segments (
                segment_id TEXT PRIMARY KEY,
                job_id TEXT,
                index_num INTEGER,
                start_time REAL,
                end_time REAL,
                duration REAL,
                title TEXT,
                summary TEXT,
                tier TEXT,
                q_i INTEGER,
                z_i INTEGER,
                s_i INTEGER,
                u_i REAL,
                redundancy_r REAL,
                p_i REAL,
                c_i REAL,
                retained_R REAL,
                loss_L REAL,
                keyframe_path TEXT,
                embedding_json TEXT,
                FOREIGN KEY(job_id) REFERENCES jasper_jobs(job_id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS jasper_facts (
                fact_id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id TEXT,
                segment_id TEXT,
                fact_text TEXT,
                confidence REAL,
                tier TEXT,
                timestamp_start REAL,
                timestamp_end REAL,
                FOREIGN KEY(job_id) REFERENCES jasper_jobs(job_id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS jasper_recovery_logs (
                recovery_id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id TEXT,
                query TEXT,
                target_segment_id TEXT,
                recovered_start REAL,
                recovered_end REAL,
                reason TEXT,
                latency_ms REAL,
                recovered_facts TEXT,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.commit()


# Initialize on module load
init_context_db()


def generate_embedding(text: str, dim: int = 128) -> List[float]:
    """
    Deterministic semantic feature vectorizer.
    Generates normalized 128-dimensional embeddings using word-level term hashing and character 3-grams.
    Ensures that semantically/lexically related texts produce high cosine similarity.
    """
    vec = [0.0] * dim
    clean = re_tokenize(text)
    if not clean:
        return vec

    for word in clean:
        # Whole word hashing
        h = int(hashlib.sha256(word.encode("utf-8")).hexdigest()[:8], 16)
        vec[h % dim] += 2.0
        # Character 3-grams for morphological/root similarity
        if len(word) >= 3:
            for i in range(len(word) - 2):
                ngram = word[i:i+3]
                nh = int(hashlib.md5(ngram.encode("utf-8")).hexdigest()[:8], 16)
                vec[nh % dim] += 0.5

    # L2 normalize
    norm = math.sqrt(sum(x * x for x in vec))
    if norm > 0:
        vec = [round(x / norm, 5) for x in vec]
    return vec


def re_tokenize(text: str) -> List[str]:
    import re
    return [w.lower() for w in re.findall(r"\b[a-zA-Z0-9_]{2,}\b", text)]


def cosine_similarity(v1: List[float], v2: List[float]) -> float:
    if not v1 or not v2 or len(v1) != len(v2):
        return 0.0
    dot = sum(a * b for a, b in zip(v1, v2))
    return max(0.0, min(1.0, dot))


class JasperContextStore:
    """
    Module 5: Semantic Context Storage & Vector Retrieval Engine.
    Distinguishes Direct Stored vs Summarized vs Source-Only context tiers.
    """

    @staticmethod
    def save_job_context(
        job_id: str,
        original_filepath: str,
        compressed_filepath: str,
        total_duration: float,
        original_size: int,
        compressed_size: int,
        psnr: float,
        ssim: float,
        budget_v: int,
        budget_t: int,
        total_tokens: int,
        lambda_tradeoff: float,
        segments: List[Dict[str, Any]]
    ):
        reduction = 0.0
        if original_size > 0:
            reduction = round(((original_size - compressed_size) / original_size) * 100.0, 2)

        with _get_connection() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO jasper_jobs (
                    job_id, original_filepath, compressed_filepath, total_duration,
                    original_size_bytes, compressed_size_bytes, size_reduction_pct,
                    psnr_db, ssim_score, budget_v_bytes, budget_t_tokens,
                    total_tokens_used, lambda_tradeoff
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                job_id, original_filepath, compressed_filepath, total_duration,
                original_size, compressed_size, reduction, psnr, ssim,
                budget_v, budget_t, total_tokens, lambda_tradeoff
            ))

            for seg in segments:
                seg_id = f"{job_id}_seg_{seg['segment_id']}"
                summary_text = seg.get("summary", "")
                title_text = seg.get("title", "")
                embed_text = f"{title_text} {summary_text} " + " ".join(seg.get("facts", []))
                embedding = generate_embedding(embed_text)

                st = float(seg.get("start_time", 0.0))
                dur = float(seg.get("duration", 2.0))
                et = float(seg.get("end_time", st + dur))

                conn.execute("""
                    INSERT OR REPLACE INTO jasper_segments (
                        segment_id, job_id, index_num, start_time, end_time, duration,
                        title, summary, tier, q_i, z_i, s_i, u_i, redundancy_r, p_i, c_i, retained_R, loss_L,
                        keyframe_path, embedding_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    seg_id, job_id, seg["segment_id"], st, et, dur,
                    title_text, summary_text, seg.get("tier", "summarized"),
                    seg.get("q_i", 26), seg.get("z_i", 50), seg.get("s_i", 0),
                    seg.get("u_i", 0.5), seg.get("r_i", 0.1), seg.get("p_i", 0.5), seg.get("c_i", 0.3),
                    seg.get("R_i", 0.7), seg.get("L_i", 0.3),
                    seg.get("keyframe_path", ""), json.dumps(embedding)
                ))

                # Save individual facts with confidence and provenance tier
                for fact in seg.get("facts", []):
                    conf = 0.95 if seg.get("tier") == "direct_facts" else (0.80 if seg.get("tier") == "summarized" else 0.55)
                    conn.execute("""
                        INSERT INTO jasper_facts (
                            job_id, segment_id, fact_text, confidence, tier, timestamp_start, timestamp_end
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """, (
                        job_id, seg_id, fact, conf, seg.get("tier", "summarized"),
                        seg["start_time"], seg["end_time"]
                    ))

            conn.commit()

    @staticmethod
    def get_job(job_id: str) -> Optional[Dict[str, Any]]:
        with _get_connection() as conn:
            row = conn.execute("SELECT * FROM jasper_jobs WHERE job_id = ?", (job_id,)).fetchone()
            if not row:
                return None
            return dict(row)

    @staticmethod
    def get_segments(job_id: str) -> List[Dict[str, Any]]:
        with _get_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM jasper_segments WHERE job_id = ? ORDER BY index_num ASC",
                (job_id,)
            ).fetchall()
            segments = []
            for r in rows:
                d = dict(r)
                d["r_i"] = d.get("redundancy_r", 0.1)
                d["R_i"] = d.get("retained_R", 0.7)
                d["L_i"] = d.get("loss_L", 0.3)
                if d.get("embedding_json"):
                    d["embedding"] = json.loads(d["embedding_json"])
                segments.append(d)
            return segments

    @staticmethod
    def search_semantic_index(job_id: str, query: str, top_k: int = 3) -> List[Dict[str, Any]]:
        """
        Retrieves top_k segments matching query via cosine similarity over embedding vectors.
        """
        segments = JasperContextStore.get_segments(job_id)
        if not segments:
            return []

        q_vec = generate_embedding(query)
        scored = []
        for seg in segments:
            emb = seg.get("embedding", [])
            sim = cosine_similarity(q_vec, emb)
            # Add lexical token match boost
            q_tokens = set(re_tokenize(query))
            seg_tokens = set(re_tokenize(seg.get("summary", "") + " " + seg.get("title", "")))
            overlap = len(q_tokens.intersection(seg_tokens)) / max(1, len(q_tokens))
            combined_score = round((sim * 0.70) + (overlap * 0.30), 4)

            scored.append({
                "segment": seg,
                "similarity_score": combined_score,
                "tier": seg["tier"],
                "start_time": seg["start_time"],
                "end_time": seg["end_time"]
            })

        scored.sort(key=lambda x: x["similarity_score"], reverse=True)
        return scored[:top_k]

    @staticmethod
    def log_recovery(
        job_id: str,
        query: str,
        target_segment_id: str,
        start_time: float,
        end_time: float,
        reason: str,
        latency_ms: float,
        recovered_facts: List[str]
    ):
        with _get_connection() as conn:
            conn.execute("""
                INSERT INTO jasper_recovery_logs (
                    job_id, query, target_segment_id, recovered_start, recovered_end,
                    reason, latency_ms, recovered_facts
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                job_id, query, target_segment_id, start_time, end_time,
                reason, latency_ms, json.dumps(recovered_facts)
            ))
            conn.commit()

    @staticmethod
    def get_recovery_count(job_id: str) -> int:
        with _get_connection() as conn:
            row = conn.execute(
                "SELECT COUNT(*) as cnt FROM jasper_recovery_logs WHERE job_id = ?",
                (job_id,)
            ).fetchone()
            return row["cnt"] if row else 0
