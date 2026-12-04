import os
import unittest
try:
    import pytest
except ImportError:
    pytest = None
from app.services.jasper_optimizer import JasperOptimizer, SegmentCandidate
from app.services.jasper_context_store import (
    JasperContextStore, generate_embedding, cosine_similarity
)
from app.services.jasper_research import get_prior_art_matrix


def test_jasper_optimizer_allocation():
    optimizer = JasperOptimizer(q_floor=34, lambda_tradeoff=1.0)
    candidates = [
        SegmentCandidate(
            segment_id=1,
            start_time=0.0,
            end_time=5.0,
            duration=5.0,
            u_i=0.85,
            r_i=0.10,
            p_i=0.80,
            c_i=0.30,
            base_size_bytes=5000000  # 5 MB
        ),
        SegmentCandidate(
            segment_id=2,
            start_time=5.0,
            end_time=10.0,
            duration=5.0,
            u_i=0.30,
            r_i=0.75,
            p_i=0.20,
            c_i=0.30,
            base_size_bytes=5000000  # 5 MB
        )
    ]

    # Video budget 4 MB (approx 4.2 million bytes), token budget 500
    res = optimizer.optimize(candidates, B_v=4200000, B_t=500)
    assert "allocations" in res
    assert len(res["allocations"]) == 2

    # High importance segment (u_i=0.85) should be allocated higher or equal quality (lower or equal CRF)
    # and higher context tokens than redundant low importance segment
    alloc_high = res["allocations"][0]
    alloc_low = res["allocations"][1]

    assert alloc_high["q_i"] <= alloc_low["q_i"]
    assert alloc_high["z_i"] >= alloc_low["z_i"]
    assert alloc_high["R_i"] >= alloc_low["R_i"]
    assert alloc_high["L_i"] <= alloc_low["L_i"]
    assert res["total_context_tokens"] <= 500
    assert alloc_high["q_i"] <= 34
    assert alloc_low["q_i"] <= 34


def test_quality_floor_and_infeasibility_warning():
    optimizer = JasperOptimizer(q_floor=32, lambda_tradeoff=1.0)
    candidates = [
        SegmentCandidate(
            segment_id=1,
            start_time=0.0,
            end_time=10.0,
            duration=10.0,
            u_i=0.5,
            r_i=0.1,
            p_i=0.5,
            c_i=0.5,
            base_size_bytes=20000000  # 20 MB
        )
    ]

    # Extremely tiny budget that cannot be met without exceeding quality floor
    res = optimizer.optimize(candidates, B_v=50000, B_t=200)
    assert res["budget_unachievable"] is True
    assert len(res["warnings"]) > 0
    # Clamped to quality floor
    assert res["allocations"][0]["q_i"] <= 32


def test_vector_embedding_and_similarity():
    v1 = generate_embedding("video compression codec bitrate crf")
    v2 = generate_embedding("video compression encoding rate distortion")
    v3 = generate_embedding("cooking recipe pizza dough tomato")

    sim_similar = cosine_similarity(v1, v2)
    sim_different = cosine_similarity(v1, v3)

    assert sim_similar > sim_different
    assert sim_similar > 0.3


def test_context_store_and_provenance_tiers():
    job_id = "test_jasper_unit_001"
    segments = [
        {
            "segment_id": 1,
            "start_time": 0.0,
            "end_time": 10.0,
            "duration": 10.0,
            "title": "Quantum Computing Introduction",
            "summary": "Introduces qubits, superposition, and quantum gates.",
            "facts": ["Qubits use Bloch sphere", "Hadamard gate creates superposition"],
            "tier": "direct_facts",
            "q_i": 22,
            "z_i": 250,
            "s_i": 1200000,
            "u_i": 0.9,
            "r_i": 0.05,
            "p_i": 0.85,
            "c_i": 0.4,
            "R_i": 0.88,
            "L_i": 0.12
        },
        {
            "segment_id": 2,
            "start_time": 10.0,
            "end_time": 20.0,
            "duration": 10.0,
            "title": "Background Noise",
            "summary": "Audience applause and transitions.",
            "facts": ["Transition between topics"],
            "tier": "source_only",
            "q_i": 32,
            "z_i": 0,
            "s_i": 300000,
            "u_i": 0.2,
            "r_i": 0.8,
            "p_i": 0.1,
            "c_i": 0.2,
            "R_i": 0.35,
            "L_i": 0.65
        }
    ]

    JasperContextStore.save_job_context(
        job_id=job_id,
        original_filepath="dummy_orig.mp4",
        compressed_filepath="dummy_comp.mp4",
        total_duration=20.0,
        original_size=5000000,
        compressed_size=1500000,
        psnr=39.2,
        ssim=0.965,
        budget_v=2000000,
        budget_t=600,
        total_tokens=250,
        lambda_tradeoff=1.0,
        segments=segments
    )

    loaded_job = JasperContextStore.get_job(job_id)
    assert loaded_job is not None
    assert loaded_job["size_reduction_pct"] == 70.0
    assert loaded_job["psnr_db"] == 39.2

    # Test semantic search
    matches = JasperContextStore.search_semantic_index(job_id, "qubit superposition Hadamard")
    assert len(matches) > 0
    assert matches[0]["segment"]["title"] == "Quantum Computing Introduction"
    assert matches[0]["tier"] == "direct_facts"


def test_prior_art_matrix():
    data = get_prior_art_matrix()
    assert "prior_art_comparison_table" in data
    assert "novelty_assessment" in data
    assert len(data["prior_art_comparison_table"]) >= 5
    # Confirm it does not claim unconditional patentability
    assert "Candidate for Empirical Validation" in data["novelty_assessment"]["status"]


class JasperUnittestWrapper(unittest.TestCase):
    def test_jasper_optimizer_allocation_u(self):
        test_jasper_optimizer_allocation()

    def test_quality_floor_and_infeasibility_warning_u(self):
        test_quality_floor_and_infeasibility_warning()

    def test_vector_embedding_and_similarity_u(self):
        test_vector_embedding_and_similarity()

    def test_context_store_and_provenance_tiers_u(self):
        test_context_store_and_provenance_tiers()

    def test_prior_art_matrix_u(self):
        test_prior_art_matrix()
