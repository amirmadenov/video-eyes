import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import video_eyes  # noqa: E402


class TestVideoEyes(unittest.TestCase):
    tmp_dir: tempfile.TemporaryDirectory[str]
    video_path: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp_dir = tempfile.TemporaryDirectory(prefix="video_eyes_test_")
        cls.video_path = Path(cls.tmp_dir.name) / "test.mp4"
        cmd = [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", "color=red:s=640x360:d=3",
            "-f", "lavfi", "-i", "testsrc=s=640x360:d=3",
            "-f", "lavfi", "-i", "color=blue:s=640x360:d=3",
            "-f", "lavfi", "-i", "sine=d=9",
            "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]",
            "-map", "[v]", "-map", "3:a",
            "-shortest", "-pix_fmt", "yuv420p",
            str(cls.video_path),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0 or not cls.video_path.is_file():
            raise RuntimeError(f"Failed to generate synthetic test video:\n{proc.stderr}")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp_dir.cleanup()

    def test_parse_timestamp(self) -> None:
        self.assertAlmostEqual(video_eyes.parse_timestamp("1:02.5"), 62.5)
        self.assertAlmostEqual(video_eyes.parse_timestamp("12.5"), 12.5)
        self.assertAlmostEqual(video_eyes.parse_timestamp("01:02:03"), 3723.0)
        with self.assertRaises(video_eyes.VideoEyesError):
            video_eyes.parse_timestamp("bad")

    def test_probe(self) -> None:
        _, ffprobe = video_eyes.require_ffmpeg()
        info = video_eyes.probe_video(self.video_path, ffprobe)
        self.assertAlmostEqual(info["duration"], 9.0, delta=0.5)
        self.assertTrue(info["has_audio"])
        self.assertEqual(info["width"], 640)
        self.assertEqual(info["height"], 360)

    def test_overview_detects_scenes_and_builds_sheet(self) -> None:
        out_dir = Path(self.tmp_dir.name) / "out_overview"
        rc = video_eyes.main(["overview", str(self.video_path), "--out", str(out_dir)])
        self.assertEqual(rc, 0)

        report_file = out_dir / "report.json"
        self.assertTrue(report_file.is_file())
        report = json.loads(report_file.read_text(encoding="utf-8"))

        timestamps = report["timestamps"]
        self.assertTrue(any(abs(t - 3.0) <= 0.5 for t in timestamps), f"Missing ~3s cut in {timestamps}")
        self.assertTrue(any(abs(t - 6.0) <= 0.5 for t in timestamps), f"Missing ~6s cut in {timestamps}")
        self.assertGreaterEqual(len(report["sheets"]), 1)
        for s in report["sheets"]:
            self.assertTrue(Path(s["sheet"]).is_file())

    def test_zoom(self) -> None:
        out_dir = Path(self.tmp_dir.name) / "out_zoom"
        rc = video_eyes.main([
            "zoom", str(self.video_path),
            "--start", "2", "--end", "4", "--fps", "2",
            "--out", str(out_dir),
        ])
        self.assertEqual(rc, 0)
        report = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(report["frames"]), 4)
        self.assertLessEqual(len(report["frames"]), 5)
        self.assertGreaterEqual(len(report["sheets"]), 1)
        self.assertTrue(Path(report["sheets"][0]["sheet"]).is_file())

    def test_frame(self) -> None:
        out_dir = Path(self.tmp_dir.name) / "out_frame"
        rc = video_eyes.main(["frame", str(self.video_path), "--at", "7", "--out", str(out_dir)])
        self.assertEqual(rc, 0)
        report = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))
        self.assertTrue(Path(report["frame"]).is_file())

    def test_subs_graceful_without_subtitles(self) -> None:
        out_dir = Path(self.tmp_dir.name) / "out_subs"
        rc = video_eyes.main(["subs", str(self.video_path), "--out", str(out_dir)])
        self.assertEqual(rc, 0)
        report = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))
        self.assertIn(report["status"], ("unavailable", "ok"))

    def test_cli_subprocess(self) -> None:
        out_dir = Path(self.tmp_dir.name) / "out_cli"
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "video_eyes.py"), "probe", str(self.video_path), "--out", str(out_dir)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Video Probe", proc.stdout)
        self.assertTrue((out_dir / "report.json").is_file())


if __name__ == "__main__":
    unittest.main()
