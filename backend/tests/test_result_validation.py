import os
import tempfile
import unittest
from unittest.mock import patch

from app.config import settings
from app.services.result_validation import validate_video_result


class ResultValidationTests(unittest.TestCase):
    def test_size_reduction_and_metrics_are_consistent(self):
        with tempfile.TemporaryDirectory() as tmp:
            original = os.path.join(tmp, "original.mp4")
            compressed = os.path.join(tmp, "compressed.mp4")
            with open(original, "wb") as f:
                f.write(b"0" * 1000)
            with open(compressed, "wb") as f:
                f.write(b"0" * 500)

            report = validate_video_result(
                original,
                compressed,
                original_size_bytes=1000,
                output_size_bytes=500,
                reported_size_reduction_pct=50.0,
                psnr_db=38.2,
                ssim=0.97,
                vmaf=88.5,
                vmaf_subsample=1,
            )

            self.assertEqual(report["status"], "passed")
            self.assertTrue(any(c["name"] == "size_reduction_consistent" and c["status"] == "passed"
                                for c in report["checks"]))
            calc = report["calculated_metrics"]
            self.assertEqual(calc["size_reduction_pct"], 50.0)
            self.assertEqual(calc["compression_ratio"], 2.0)
            self.assertEqual(calc["bytes_saved"], 500)
            self.assertEqual(calc["vmaf_subsample"], 1)
            self.assertIn("vmaf_model", calc)
            self.assertIn("ffmpeg_version", calc)
            self.assertIn("x264_version", calc)
            self.assertFalse(calc["psnr_capped"])

    def test_independent_stat_detects_tampered_reported_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            original = os.path.join(tmp, "original.mp4")
            compressed = os.path.join(tmp, "compressed.mp4")
            with open(original, "wb") as f:
                f.write(b"0" * 2000)
            with open(compressed, "wb") as f:
                f.write(b"0" * 1000)

            report = validate_video_result(
                original,
                compressed,
                original_size_bytes=2000,
                output_size_bytes=1200,
                reported_size_reduction_pct=40.0,
                psnr_db=35.0,
                ssim=0.95,
            )
            self.assertEqual(report["status"], "failed")
            names_failed = {c["name"] for c in report["checks"] if c["status"] == "failed"}
            self.assertIn("output_size_matches_disk", names_failed)
            self.assertIn("size_reduction_consistent", names_failed)

    def test_path_verified_tight_drift_and_frame_mismatch_fails(self):
        report = validate_video_result(
            original_size_bytes=1_000_000,
            output_size_bytes=500_000,
            reported_size_reduction_pct=50.0,
            output_metadata={"fps": 30.0, "video_codec": "h264", "width": 1280, "height": 720, "duration": 10.0},
            execution_path="ADAPTIVE_CONCAT",
            path_verified=True,
            fallback_used=False,
            path_metrics={
                "probed": True,
                "original_frames": 300,
                "output_frames": 299,
                "frame_count_match": False,
                "pts_offset_s": 0.0,
                "pts_drift_s": 0.12,
            },
            psnr_db=35.2,
            ssim=0.95,
        )
        self.assertEqual(report["status"], "failed")
        path_chk = next(c for c in report["checks"] if c["name"] == "path_verified")
        self.assertEqual(path_chk["status"], "failed")
        self.assertIn("Frames 299/300", path_chk["calculated"])
        self.assertIn("Offset +0.000s", path_chk["calculated"])
        self.assertIn("Drift 0.120s", path_chk["calculated"])

    def test_independent_duration_check_tolerance(self):
        with tempfile.TemporaryDirectory() as tmp:
            original = os.path.join(tmp, "original.mp4")
            compressed = os.path.join(tmp, "compressed.mp4")
            with open(original, "wb") as f:
                f.write(b"0" * 1000)
            with open(compressed, "wb") as f:
                f.write(b"0" * 500)

            with patch("app.services.result_validation.probe_format_info", return_value={"size_bytes": 500, "duration": 10.25}):
                report = validate_video_result(
                    original,
                    compressed,
                    original_size_bytes=1000,
                    output_size_bytes=500,
                    original_metadata={"duration": 10.0, "fps": 30.0},
                    output_metadata={"video_codec": "h264", "width": 640, "height": 480, "duration": 10.0, "fps": 30.0},
                    reported_size_reduction_pct=50.0,
                    psnr_db=35.0,
                    ssim=0.95,
                )
            dur_chk = next(c for c in report["checks"] if c["name"] == "independent_duration_check")
            self.assertEqual(dur_chk["status"], "failed")
            self.assertEqual(report["status"], "failed")

    def test_quality_threshold_below_fails_and_psnr_capped(self):
        report = validate_video_result(
            original_size_bytes=1_000_000,
            output_size_bytes=500_000,
            reported_size_reduction_pct=50.0,
            budget_bytes=600_000,
            reported_budget_met=True,
            execution_path="FIXED_CRF",
            path_verified=True,
            fallback_used=False,
            psnr_db=99.0,
            psnr_capped=True,
            ssim=0.80,
            vmaf=65.0,
        )
        self.assertEqual(report["status"], "failed")
        self.assertTrue(report["calculated_metrics"]["psnr_capped"])
        self.assertFalse(report["calculated_metrics"]["quality_threshold_passed"])
        ssim_chk = next(c for c in report["checks"] if c["name"] == "ssim_valid")
        vmaf_chk = next(c for c in report["checks"] if c["name"] == "vmaf_valid")
        self.assertEqual(ssim_chk["status"], "failed")
        self.assertEqual(vmaf_chk["status"], "failed")

    def test_threshold_reads_settings_and_no_na_checks(self):
        orig_thresh = settings.psnr_pass_threshold_db
        try:
            settings.psnr_pass_threshold_db = 35.0
            report = validate_video_result(
                original_size_bytes=1000,
                output_size_bytes=500,
                reported_size_reduction_pct=50.0,
                budget_bytes=600,
                reported_budget_met=True,
                psnr_db=32.0,
                ssim=0.95,
            )
            self.assertEqual(report["status"], "failed")
            self.assertEqual(report["calculated_metrics"]["quality_thresholds"]["psnr_min_db"], 35.0)
            for chk in report["checks"]:
                self.assertNotIn("N/A", str(chk.get("calculated", "")))
                self.assertNotIn("N/A", str(chk.get("message", "")))
        finally:
            settings.psnr_pass_threshold_db = orig_thresh


if __name__ == "__main__":
    unittest.main()
