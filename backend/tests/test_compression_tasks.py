import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import settings
from app.services import jasper_compression
from app.services.jasper_optimizer import JasperOptimizer, SegmentCandidate


class CompressionPipelineTasksTests(unittest.TestCase):
    def test_scaled_segment_min_bytes_replaces_fixed_4096(self):
        ref = JasperOptimizer.compute_min_segment_bytes(duration=1.0, width=1280, height=720, fps=30.0)
        small = JasperOptimizer.compute_min_segment_bytes(duration=0.5, width=640, height=360, fps=15.0)
        self.assertEqual(ref, settings.segment_min_bytes_ref_720p_1s)
        self.assertLess(small, ref)
        self.assertEqual(small, max(128, int(round(ref * 0.5 * 0.25 * 0.5))))

        opt = JasperOptimizer()
        cand = SegmentCandidate(
            segment_id=1,
            start_time=0.0,
            end_time=0.5,
            duration=0.5,
            u_i=0.5,
            r_i=0.2,
            p_i=0.5,
            c_i=0.3,
            base_size_bytes=2000,
            width=640,
            height=360,
            fps=15.0,
        )
        est = opt.estimate_segment_storage(cand.base_size_bytes, crf=34, candidate=cand)
        self.assertLess(est, 4096)

    def test_encode_segment_and_concat_raise_on_nonzero_returncode(self):
        async def _run():
            with tempfile.TemporaryDirectory() as tmpdir:
                fake_res = SimpleNamespace(returncode=1, stdout="", stderr="mock ffmpeg failure")
                with patch("app.services.jasper_compression.subprocess.run", return_value=fake_res):
                    with self.assertRaises(RuntimeError):
                        await jasper_compression.encode_segment(
                            input_file="in.mp4",
                            output_file=os.path.join(tmpdir, "seg.mp4"),
                            start_time=0.0,
                            duration=1.0,
                            crf=26,
                        )
                    with self.assertRaises(RuntimeError):
                        await jasper_compression.concatenate_segments(
                            segment_files=[os.path.join(tmpdir, "seg.mp4")],
                            output_file=os.path.join(tmpdir, "out.mp4"),
                            temp_dir=tmpdir,
                        )

        asyncio.run(_run())

    def test_compute_psnr_ssim_and_vmaf_structured_and_subsample_1(self):
        seen_cmds = []

        def fake_run(cmd, **kwargs):
            seen_cmds.append(cmd)
            joined = " ".join(cmd)
            if "libvmaf" in joined:
                return SimpleNamespace(returncode=0, stdout="", stderr="VMAF score: 92.3456\n")
            return SimpleNamespace(
                returncode=0,
                stdout="",
                stderr="[Parsed_psnr_4] PSNR y:inf u:inf v:inf average:inf min:inf max:inf\n"
                       "[Parsed_ssim_5] SSIM Y:1.000000 All:1.000000 (inf)\n",
            )

        async def _fake_meta(_path):
            return {"width": 1280, "height": 720}

        async def _run():
            with patch("app.services.jasper_compression.extract_metadata", side_effect=_fake_meta), \
                 patch("app.services.jasper_compression.subprocess.run", side_effect=fake_run):
                psnr_res = await jasper_compression.compute_psnr_ssim("orig.mp4", "comp.mp4")
                vmaf_res = await jasper_compression.compute_vmaf("orig.mp4", "comp.mp4")
                return psnr_res, vmaf_res

        psnr_res, vmaf_res = asyncio.run(_run())
        self.assertTrue(psnr_res["psnr_capped"])
        self.assertEqual(psnr_res["psnr_db"], 99.0)
        self.assertEqual(psnr_res["ssim"], 1.0)
        self.assertEqual(vmaf_res["vmaf"], 92.35)
        self.assertEqual(vmaf_res["vmaf_subsample"], 1)
        self.assertEqual(vmaf_res["vmaf_model"], settings.vmaf_model)
        # Compressed input precedes original input in ffmpeg invocation
        for cmd in seen_cmds:
            i_indices = [idx for idx, tok in enumerate(cmd) if tok == "-i"]
            self.assertEqual(cmd[i_indices[0] + 1], "comp.mp4")
            self.assertEqual(cmd[i_indices[1] + 1], "orig.mp4")
        vmaf_cmd_str = " ".join(seen_cmds[1])
        self.assertIn("n_subsample=1", vmaf_cmd_str)
        self.assertNotIn("n_subsample=5", vmaf_cmd_str)


if __name__ == "__main__":
    unittest.main()
