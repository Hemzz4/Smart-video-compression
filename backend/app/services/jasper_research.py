from typing import List, Dict, Any

PRIOR_ART_DATA: List[Dict[str, Any]] = [
    {
        "reference_id": "ISO/IEC 15938 (MPEG-7 / MPEG-21)",
        "type": "Standard",
        "title": "Multimedia Content Description & Digital Item Adaptation",
        "mechanism": "XML-based semantic metadata descriptors (color layout, motion activity, audio features) embedded or linked to bitstreams.",
        "limitations": "Metadata is static and decoupled from rate-distortion physical bit allocation; does not formulate joint optimization between video storage budget and context token budgets.",
        "overlap_with_jasper": "Shared concept of associating semantic descriptors with video segments.",
        "distinct_in_jasper": "JASPER couples semantic context tokens directly into a unified Lagrangian dual-budget objective function with explicit future retrieval probability p_i."
    },
    {
        "reference_id": "ITU-T H.264 / H.265 (ROI Coding)",
        "type": "Standard / Literature",
        "title": "Region-of-Interest (ROI) & Saliency-Based Video Coding",
        "mechanism": "Spatial Delta-QP allocation biasing bit budget towards visually salient regions (faces, moving foreground objects).",
        "limitations": "Optimizes strictly human perceptual visual fidelity (PSNR/SSIM/VMAF) within pixel space; retains zero queryable semantic context or retrieval memory.",
        "overlap_with_jasper": "Adaptive non-uniform quality allocation across video elements.",
        "distinct_in_jasper": "JASPER's allocation is driven by semantic utility u_i and future retrieval probability p_i rather than pixel-level saliency alone, and trades off physical bits against external context tokens."
    },
    {
        "reference_id": "MPEG-VCM / ISO 23091-4",
        "type": "Emerging Standard",
        "title": "Video Coding for Machines (VCM)",
        "mechanism": "Compacts video features optimized specifically for downstream machine vision tasks (object detection, tracking) rather than human viewing.",
        "limitations": "Sacrifices human perceptual quality; features cannot easily be used for general conversational question answering; lacks source-recovery fallback.",
        "overlap_with_jasper": "Aiming to preserve machine-actionable information under tight bandwidth constraints.",
        "distinct_in_jasper": "JASPER preserves human watchability and standard video container playback while maintaining compact LLM context tokens and on-demand source recovery."
    },
    {
        "reference_id": "Video-RAG & Long-Context LLMs",
        "type": "Recent Academic Literature (2023-2025)",
        "title": "Retrieval-Augmented Generation for Long Video Understanding",
        "mechanism": "Pre-extracts dense frame embeddings and transcripts into a vector database for post-hoc LLM question answering.",
        "limitations": "Treats video compression as an independent, unrelated pre-processing step (assumes video is already compressed or stores uncompressed frames); ignores physical storage budgets.",
        "overlap_with_jasper": "Vector database indexing of segment timestamps and transcripts for question answering.",
        "distinct_in_jasper": "JASPER uniquely optimizes the video compression encoder and context reserve *jointly* under twin budgets (B_v and B_t)."
    },
    {
        "reference_id": "US Patent 9,183,857 B2",
        "type": "Patent",
        "title": "Semantic-Based Video Compression and Storage Management",
        "mechanism": "Extracts metadata keywords and keyframes; stores high-importance segments while aggressively compressing or dropping low-importance segments.",
        "limitations": "Discards low-importance segments irreversibly, causing duration alteration or playback stutter; no mathematical trade-off against retrieval recovery costs.",
        "overlap_with_jasper": "Segment importance classification for adaptive storage.",
        "distinct_in_jasper": "JASPER strictly preserves video duration, continuous playback compatibility, and models future recovery risk with penalty term lambda * p_i * c_i * L_i."
    },
    {
        "reference_id": "US Patent 10,893,278 B2",
        "type": "Patent",
        "title": "Adaptive Bit Allocation Based on Content Complexity in Video Streams",
        "mechanism": "Computes spatial and temporal complexity metrics (motion vectors, gradient variance) to adjust encoder bitrates across GOPs.",
        "limitations": "Restricted to physical pixel-level entropy; lacks natural language understanding, question-answering capabilities, or semantic reserves.",
        "overlap_with_jasper": "Dynamic rate allocation across video segments.",
        "distinct_in_jasper": "JASPER operates on semantic importance u_i and token reserve z_i alongside physical bit allocation."
    },
    {
        "reference_id": "US Patent App 2023/0232014 A1",
        "type": "Patent Application",
        "title": "Retrieval-Augmented Video Understanding and Query Answering System",
        "mechanism": "Stores transcript chunks and keyframe representations for multi-turn user queries over video repositories.",
        "limitations": "Does not modify or interact with the physical video compression codec or optimize video file storage.",
        "overlap_with_jasper": "Question answering using video-derived text and timestamped keyframes.",
        "distinct_in_jasper": "JASPER couples query retrieval confidence with an automatic Source Recovery trigger that accesses the archived original video when stored context is insufficient."
    }
]

NOVELTY_ASSESSMENT: Dict[str, Any] = {
    "status": "Candidate for Empirical Validation (Not Claimed As Novel Until Peer-Reviewed)",
    "known_aspects": [
        "Scene boundary detection via temporal difference or edge-histogram clustering.",
        "Per-segment CRF/bitrate adjustment in H.264/HEVC/AV1 encoding.",
        "Vector embeddings and cosine similarity search for timestamped video segments.",
        "Multimodal visual question answering using pretrained vision-language models."
    ],
    "warranted_investigation_mechanisms": [
        "The joint optimization model: Maximize sum [u_i * (1 - r_i) * R_i(q_i, z_i) - lambda * p_i * c_i * L_i(q_i, z_i)] subject to dual budgets B_v and B_t.",
        "The synergistic information retention function R_i(q_i, z_i) modeling the trade-off between physical fidelity f(q_i) and semantic context tokens g(z_i).",
        "The on-demand Source Recovery trigger: selectively re-examining pristine original video segments when query confidence in stored context falls below sufficiency threshold.",
        "Categorization of semantic tiers (Direct Stored Facts vs Summarized vs Source-Only) based on token allocation z_i."
    ],
    "experimental_recommendations": [
        "Evaluate across diverse domains: educational lectures, security surveillance, conference recordings, and sports footage.",
        "Formulate Pareto frontiers varying B_v from 5MB to 50MB and B_t from 200 to 2000 tokens.",
        "Measure human perceptual acceptance alongside automated QA accuracy."
    ]
}


def get_prior_art_matrix() -> Dict[str, Any]:
    return {
        "prior_art_comparison_table": PRIOR_ART_DATA,
        "novelty_assessment": NOVELTY_ASSESSMENT
    }
