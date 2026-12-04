import math
from typing import List, Dict, Any, Tuple, Optional
from dataclasses import dataclass, asdict
from ..config import settings


@dataclass
class SegmentCandidate:
    segment_id: int
    start_time: float
    end_time: float
    duration: float
    u_i: float  # Semantic importance [0.0, 1.0]
    r_i: float  # Redundancy score [0.0, 1.0]
    p_i: float  # Retrieval probability [0.0, 1.0]
    c_i: float  # Reprocessing/recovery cost [0.1, 1.0]
    base_size_bytes: int
    width: int = 1280
    height: int = 720
    fps: float = 30.0
    rd_ref_crf: int = 26
    rd_ref_size_log2: Optional[float] = None
    rd_slope_per_crf: Optional[float] = None
    probe_sizes: Optional[Dict[int, int]] = None


@dataclass
class SegmentAllocation:
    segment_id: int
    q_i: int  # Chosen CRF (e.g., 18 - 34)
    z_i: int  # Chosen context tokens (e.g., 0 - 450)
    s_i: int  # Calibrated estimated storage size in bytes
    u_i: float
    r_i: float
    p_i: float
    c_i: float
    R_i: float  # Retained info [0.0, 1.0]
    L_i: float  # Information loss [0.0, 1.0]
    net_utility: float
    tier: str  # 'direct_facts', 'summarized', 'source_only'
    uncalibrated_s_i: int = 0  # Uncalibrated formula estimate for comparison


class JasperOptimizer:
    """
    Mathematical Optimization Engine for JASPER:
    Joint Adaptive Semantic and Physical Encoding with Retrieval-Aware Preservation.

    Objective:
      Maximize: Sum_i [ u_i * (1 - r_i) * R_i(q_i, z_i) - lambda * p_i * c_i * L_i(q_i, z_i) ]
      Subject to:
        Sum_i s_i(q_i) <= B_v
        Sum_i z_i <= B_t
        q_i <= q_floor (CRF upper bound for perceptual quality floor)
    """

    CRF_CHOICES = [16, 18, 20, 22, 24, 26, 28, 30, 32, 34]
    TOKEN_CHOICES = [0, 50, 120, 250, 450]
    DEFAULT_CALIBRATION_CRFS = [18, 22, 28, 34]

    def __init__(
        self,
        q_min: int = 16,
        q_max: int = 36,
        q_floor: int = 34,
        lambda_tradeoff: float = 1.0,
        alpha: float = 0.50,
        beta: float = 0.40,
        gamma: float = 0.10,
        token_scale: float = 140.0
    ):
        self.q_min = q_min
        self.q_max = q_max
        self.q_floor = q_floor
        self.lambda_tradeoff = max(0.0, lambda_tradeoff)
        self.alpha = alpha
        self.beta = beta
        self.gamma = gamma
        self.token_scale = token_scale

    @staticmethod
    def compute_min_segment_bytes(
        duration: float,
        width: int = 1280,
        height: int = 720,
        fps: float = 30.0,
    ) -> int:
        """
        Computes minimum realistic segment size floor scaled by duration, resolution
        (relative to 1280x720), and frame rate (relative to 30 fps) using the named
        setting `segment_min_bytes_ref_720p_1s`.
        """
        ref_bytes = max(512, int(settings.segment_min_bytes_ref_720p_1s))
        dur_factor = max(0.1, float(duration or 1.0))
        res_factor = (max(16, int(width or 1280)) * max(16, int(height or 720))) / (1280.0 * 720.0)
        fps_factor = max(1.0, float(fps or 30.0)) / 30.0
        scaled = int(round(ref_bytes * dur_factor * res_factor * fps_factor))
        return max(128, scaled)

    def estimate_uncalibrated_storage(
        self,
        base_size: int,
        crf: int,
        candidate: Optional[SegmentCandidate] = None,
    ) -> int:
        """
        Uncalibrated baseline rate-distortion curve:
        base_size * 2^((26 - CRF) / 6), with geometry/duration-scaled floor.
        """
        ratio = math.pow(2.0, (26 - crf) / 6.0)
        if candidate is not None:
            geom_floor = self.compute_min_segment_bytes(
                candidate.duration, candidate.width, candidate.height, candidate.fps
            )
            scaled_floor = max(128, min(geom_floor, int(base_size * 0.05)))
        else:
            ref_floor = self.compute_min_segment_bytes(1.0)
            scaled_floor = max(128, min(ref_floor, int(base_size * 0.05)))
        return max(scaled_floor, int(base_size * ratio))

    def estimate_segment_storage(
        self,
        base_size: int,
        crf: int,
        candidate: Optional[SegmentCandidate] = None,
    ) -> int:
        """
        Predicts segment byte size at `crf`. Uses per-segment log-linear calibrated
        parameters `(rd_ref_size_log2, rd_slope_per_crf)` when fitted from probe
        encodes; otherwise falls back to the uncalibrated 2^((26-CRF)/6) curve.
        """
        if candidate is not None and candidate.rd_ref_size_log2 is not None and candidate.rd_slope_per_crf is not None:
            log2_est = candidate.rd_ref_size_log2 + candidate.rd_slope_per_crf * (candidate.rd_ref_crf - crf)
            est_bytes = int(round(math.pow(2.0, log2_est)))
            geom_floor = max(128, int(self.compute_min_segment_bytes(
                candidate.duration, candidate.width, candidate.height, candidate.fps
            ) * 0.25))
            return max(geom_floor, est_bytes)
        return self.estimate_uncalibrated_storage(base_size, crf, candidate=candidate)

    @staticmethod
    def fit_segment_rd_curve(probe_sizes: Dict[int, int], ref_crf: int = 26) -> Tuple[float, float]:
        """
        Fits log2(bytes(q)) = a + b * (ref_crf - q) via ordinary least squares on
        measured segment probe encodes at 2-3 CRF points.
        """
        pts = [(ref_crf - float(crf), math.log2(max(1, int(sz)))) for crf, sz in sorted(probe_sizes.items()) if sz > 0]
        if not pts:
            raise ValueError("Cannot fit R-D curve without positive probe sizes.")
        if len(pts) == 1:
            return pts[0][1], 1.0 / 6.0

        n = float(len(pts))
        mean_x = sum(x for x, _ in pts) / n
        mean_y = sum(y for _, y in pts) / n
        denom = sum((x - mean_x) ** 2 for x, _ in pts)
        if denom <= 1e-9:
            return mean_y, 1.0 / 6.0

        raw_slope = sum((x - mean_x) * (y - mean_y) for x, y in pts) / denom
        # Clamp per-CRF log2 slope to physically valid x264 bounds [0.04, 0.35]
        slope = max(0.04, min(0.35, raw_slope))
        intercept = mean_y - slope * mean_x
        return intercept, slope

    @classmethod
    def apply_calibration(
        cls,
        candidates: List[SegmentCandidate],
        probe_results: Dict[int, Dict[int, int]],
        ref_crf: int = 26,
    ) -> None:
        """Attaches fitted per-segment R-D parameters onto SegmentCandidate instances."""
        for cand in candidates:
            probes = probe_results.get(cand.segment_id)
            if probes and len(probes) >= 2:
                intercept, slope = cls.fit_segment_rd_curve(probes, ref_crf=ref_crf)
                cand.rd_ref_crf = ref_crf
                cand.rd_ref_size_log2 = round(intercept, 6)
                cand.rd_slope_per_crf = round(slope, 6)
                cand.probe_sizes = dict(sorted(probes.items()))

    @staticmethod
    def scale_budget_for_video(video_size_bytes: int, target_ratio: float = 0.55) -> int:
        """
        Scales video budget B_v proportionally to each video's byte size,
        respecting a proportional minimum above segment floors.
        """
        ratio = max(0.10, min(1.50, float(target_ratio)))
        min_budget = max(1024, min(100_000, int(video_size_bytes * 0.10)))
        return max(min_budget, int(video_size_bytes * ratio))

    def compute_R_i(self, crf: int, tokens: int) -> float:
        """
        Retained information function R_i(q_i, z_i) in [0.0, 1.0].
        Combines physical visual fidelity f(q_i) and semantic context depth g(z_i).
        """
        # f(q_i): visual fidelity (lower CRF = higher quality)
        f_q = max(0.0, min(1.0, (self.q_max - crf) / (self.q_max - self.q_min)))
        # g(z_i): semantic context depth with diminishing returns
        g_z = 1.0 - math.exp(-tokens / self.token_scale)
        # Joint synergy
        R = (self.alpha * f_q) + (self.beta * g_z) + (self.gamma * f_q * g_z)
        return round(max(0.0, min(1.0, R)), 4)

    def compute_L_i(self, R_i: float) -> float:
        """Information loss L_i(q_i, z_i) = 1 - R_i."""
        return round(max(0.0, min(1.0, 1.0 - R_i)), 4)

    def compute_utility(
        self,
        u_i: float,
        r_i: float,
        p_i: float,
        c_i: float,
        crf: int,
        tokens: int
    ) -> Tuple[float, float, float]:
        """
        Returns (net_utility, R_i, L_i).
        """
        R_i = self.compute_R_i(crf, tokens)
        L_i = self.compute_L_i(R_i)
        gain = u_i * (1.0 - r_i) * R_i
        risk_penalty = self.lambda_tradeoff * p_i * c_i * L_i
        net_utility = gain - risk_penalty
        return round(net_utility, 5), R_i, L_i

    def determine_tier(self, tokens: int, u_i: float) -> str:
        if tokens >= 200:
            return "direct_facts"  # Deep factual context preserved directly
        elif tokens >= 50:
            return "summarized"    # High-level topic abstract
        else:
            return "source_only"   # Metadata pointer; recover original on demand

    def optimize(
        self,
        segments: List[SegmentCandidate],
        B_v: int,  # Total video storage budget (bytes)
        B_t: int   # Total context token budget (tokens)
    ) -> Dict[str, Any]:
        """
        Jointly allocates q_i and z_i across all segments.
        Uses multi-choice greedy-marginal DP solver with exact fallback checks.
        """
        if not segments:
            return {
                "allocations": [],
                "total_video_bytes": 0,
                "total_context_tokens": 0,
                "net_utility_sum": 0.0,
                "budget_unachievable": False,
                "warnings": ["No segments provided."]
            }

        # Step 1: Precompute candidate options for each segment
        # Filter CRFs that do not violate quality floor
        allowed_crfs = [c for c in self.CRF_CHOICES if self.q_min <= c <= self.q_floor]
        if not allowed_crfs:
            allowed_crfs = [self.q_floor]

        # Check minimal possible storage (all segments at max allowable CRF)
        min_possible_storage = sum(
            self.estimate_segment_storage(s.base_size_bytes, max(allowed_crfs), candidate=s)
            for s in segments
        )

        budget_unachievable = False
        warnings = []
        if min_possible_storage > B_v:
            budget_unachievable = True
            shortfall_mb = (min_possible_storage - B_v) / 1_000_000
            warnings.append(
                f"Requested video budget {B_v / 1_000_000:.2f} MB is below perceptual floor limit. "
                f"Minimum acceptable storage is {min_possible_storage / 1_000_000:.2f} MB (shortfall: {shortfall_mb:.2f} MB). "
                f"Enforcing quality floor CRF {self.q_floor} to preserve playback fidelity."
            )

        # Step 2: Formulate dynamic / marginal knapsack search
        # Start each segment at baseline CRF and 0 tokens so B_t allocates strictly by utility
        current_alloc = []
        for s in segments:
            init_crf = min(28, self.q_floor)
            if init_crf not in allowed_crfs:
                init_crf = max(allowed_crfs)
            init_tokens = 0
            s_i = self.estimate_segment_storage(s.base_size_bytes, init_crf, candidate=s)
            u, R, L = self.compute_utility(s.u_i, s.r_i, s.p_i, s.c_i, init_crf, init_tokens)
            current_alloc.append({
                "segment": s,
                "q_i": init_crf,
                "z_i": init_tokens,
                "s_i": s_i,
                "net_utility": u,
                "R_i": R,
                "L_i": L
            })

        # Calculate current sums
        cur_bytes = sum(item["s_i"] for item in current_alloc)
        cur_tokens = sum(item["z_i"] for item in current_alloc)

        # If over video budget, step CRFs up (compress harder) on lower importance segments first
        if cur_bytes > B_v:
            # Sort by importance ascending to compress unimportant segments first
            sorted_indices = sorted(range(len(segments)), key=lambda i: (segments[i].u_i, -segments[i].r_i))
            for idx in sorted_indices:
                s = segments[idx]
                while current_alloc[idx]["q_i"] < self.q_floor and cur_bytes > B_v:
                    higher_crf = min(self.q_floor, current_alloc[idx]["q_i"] + 2)
                    new_s = self.estimate_segment_storage(s.base_size_bytes, higher_crf, candidate=s)
                    cur_bytes -= (current_alloc[idx]["s_i"] - new_s)
                    current_alloc[idx]["q_i"] = higher_crf
                    current_alloc[idx]["s_i"] = new_s
                    u, R, L = self.compute_utility(
                        s.u_i, s.r_i, s.p_i, s.c_i, higher_crf, current_alloc[idx]["z_i"]
                    )
                    current_alloc[idx]["net_utility"] = u
                    current_alloc[idx]["R_i"] = R
                    current_alloc[idx]["L_i"] = L

        # Step 3: Marginal improvement optimization (upgrade q_i and z_i where marginal gain is highest)
        improved = True
        step_budget_checks = 0
        while improved and step_budget_checks < 200:
            improved = False
            step_budget_checks += 1
            best_action = None
            best_gain_density = -1e9

            # Evaluate possible upgrades
            for idx, item in enumerate(current_alloc):
                s = item["segment"]

                # Candidate A: Quality upgrade (decrease CRF) if video budget allows
                crf_idx = allowed_crfs.index(item["q_i"]) if item["q_i"] in allowed_crfs else 0
                if crf_idx > 0:  # Can decrease CRF to higher quality
                    better_crf = allowed_crfs[crf_idx - 1]
                    new_s = self.estimate_segment_storage(s.base_size_bytes, better_crf, candidate=s)
                    delta_bytes = new_s - item["s_i"]
                    if (cur_bytes + delta_bytes) <= B_v:
                        u_cand, _, _ = self.compute_utility(
                            s.u_i, s.r_i, s.p_i, s.c_i, better_crf, item["z_i"]
                        )
                        gain = u_cand - item["net_utility"]
                        if gain > 0:
                            gain_density = gain / max(1000, delta_bytes)
                            if gain_density > best_gain_density:
                                best_gain_density = gain_density
                                best_action = ("crf", idx, better_crf, delta_bytes, gain)

                # Candidate B: Context token upgrade if token budget allows
                token_idx = self.TOKEN_CHOICES.index(item["z_i"]) if item["z_i"] in self.TOKEN_CHOICES else 0
                if token_idx < len(self.TOKEN_CHOICES) - 1:
                    better_tokens = self.TOKEN_CHOICES[token_idx + 1]
                    delta_tokens = better_tokens - item["z_i"]
                    if (cur_tokens + delta_tokens) <= B_t:
                        u_cand, _, _ = self.compute_utility(
                            s.u_i, s.r_i, s.p_i, s.c_i, item["q_i"], better_tokens
                        )
                        gain = u_cand - item["net_utility"]
                        if gain > 0:
                            gain_density = gain / max(1, delta_tokens)
                            if gain_density > best_gain_density:
                                best_gain_density = gain_density
                                best_action = ("tokens", idx, better_tokens, delta_tokens, gain)

            if best_action:
                act_type, idx, val, delta, _ = best_action
                s = current_alloc[idx]["segment"]
                if act_type == "crf":
                    cur_bytes += delta
                    current_alloc[idx]["q_i"] = val
                    current_alloc[idx]["s_i"] = self.estimate_segment_storage(s.base_size_bytes, val, candidate=s)
                elif act_type == "tokens":
                    cur_tokens += delta
                    current_alloc[idx]["z_i"] = val

                u, R, L = self.compute_utility(
                    s.u_i, s.r_i, s.p_i, s.c_i, current_alloc[idx]["q_i"], current_alloc[idx]["z_i"]
                )
                current_alloc[idx]["net_utility"] = u
                current_alloc[idx]["R_i"] = R
                current_alloc[idx]["L_i"] = L
                improved = True

        # Build final SegmentAllocation objects
        final_allocations = []
        for item in current_alloc:
            s = item["segment"]
            tier = self.determine_tier(item["z_i"], s.u_i)
            uncal_s = self.estimate_uncalibrated_storage(s.base_size_bytes, item["q_i"])
            final_allocations.append(
                SegmentAllocation(
                    segment_id=s.segment_id,
                    q_i=item["q_i"],
                    z_i=item["z_i"],
                    s_i=item["s_i"],
                    u_i=s.u_i,
                    r_i=s.r_i,
                    p_i=s.p_i,
                    c_i=s.c_i,
                    R_i=item["R_i"],
                    L_i=item["L_i"],
                    net_utility=item["net_utility"],
                    tier=tier,
                    uncalibrated_s_i=uncal_s,
                )
            )

        total_bytes = sum(a.s_i for a in final_allocations)
        total_uncalibrated_bytes = sum(a.uncalibrated_s_i for a in final_allocations)
        total_tokens = sum(a.z_i for a in final_allocations)
        net_utility_sum = round(sum(a.net_utility for a in final_allocations), 4)

        return {
            "allocations": [asdict(a) for a in final_allocations],
            "total_video_bytes": total_bytes,
            "total_video_mb": round(total_bytes / 1_000_000, 2),
            "total_uncalibrated_bytes": total_uncalibrated_bytes,
            "calibrated": any(s.rd_ref_size_log2 is not None for s in segments),
            "total_context_tokens": total_tokens,
            "net_utility_sum": net_utility_sum,
            "budget_v_bytes": B_v,
            "budget_v_mb": round(B_v / 1_000_000, 2),
            "budget_t_tokens": B_t,
            "lambda_tradeoff": self.lambda_tradeoff,
            "quality_floor_crf": self.q_floor,
            "budget_unachievable": budget_unachievable,
            "warnings": warnings
        }
