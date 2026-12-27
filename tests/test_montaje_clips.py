import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

# Running this file directly sets sys.path[0] to tests/, not the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


from edicion_horizontal import ffmpeg_executable, ffprobe_executable
from montaje_clips import montar_clips, parse_ai_order


class MultiClipOrderTests(unittest.TestCase):
    def test_accepts_complete_unique_order_and_keeps_reasons(self):
        order = parse_ai_order(
            {"order": [
                {"id": 3, "reason": "cierra la secuencia"},
                {"id": 1, "reason": "presenta el contexto"},
                {"id": 2, "reason": "desarrolla la acción"},
            ]},
            3,
        )
        self.assertEqual([item["id"] for item in order], [3, 1, 2])
        self.assertEqual(order[0]["reason"], "cierra la secuencia")

    def test_rejects_duplicate_ids(self):
        with self.assertRaisesRegex(ValueError, "exactamente una vez"):
            parse_ai_order({"order": [{"id": 1}, {"id": 1}, {"id": 3}]}, 3)

    def test_rejects_missing_ids(self):
        with self.assertRaisesRegex(ValueError, "exactamente una vez"):
            parse_ai_order({"order": [{"id": 1}, {"id": 3}]}, 3)

    def test_rejects_invalid_json(self):
        with self.assertRaisesRegex(ValueError, "JSON válido"):
            parse_ai_order("not json", 2)

    def test_rejects_out_of_range_ids(self):
        with self.assertRaisesRegex(ValueError, "exactamente una vez"):
            parse_ai_order({"order": [{"id": 1}, {"id": 4}]}, 2)


class MultiClipRenderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.ffmpeg = ffmpeg_executable()
        self.ffprobe = ffprobe_executable()
        self.first = self.root / "first.mp4"
        self.second = self.root / "second.mp4"
        self.output = self.root / "joined.mp4"
        self._create_clip(self.first, "64x64", "red", [440])
        self._create_clip(self.second, "96x64", "blue", [550, 660])

    def tearDown(self):
        self.temp.cleanup()

    def _create_clip(self, path, resolution, color, frequencies):
        command = [
            self.ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", f"color=c={color}:s={resolution}:r=12:d=0.4",
        ]
        for frequency in frequencies:
            command += [
                "-f", "lavfi", "-i",
                f"sine=frequency={frequency}:sample_rate=48000:duration=0.4",
            ]
        command += ["-map", "0:v:0"]
        for index in range(len(frequencies)):
            command += ["-map", f"{index + 1}:a:0"]
        command += [
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", str(path),
        ]
        result = subprocess.run(command, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_joins_varied_dimensions_and_preserves_audio_track_count(self):
        logs = []
        output = montar_clips([self.first, self.second], self.output, logs.append, fast_mode=True)
        self.assertTrue(output.is_file())
        self.assertGreater(output.stat().st_size, 0)

        probe = subprocess.run(
            [
                self.ffprobe, "-v", "error", "-show_entries",
                "stream=codec_type,width,height:format=duration",
                "-of", "json", str(output),
            ],
            capture_output=True, text=True, timeout=30
        )
        self.assertEqual(probe.returncode, 0, probe.stderr)
        info = json.loads(probe.stdout)
        video = next(item for item in info["streams"] if item["codec_type"] == "video")
        audio = [item for item in info["streams"] if item["codec_type"] == "audio"]
        self.assertEqual((video["width"], video["height"]), (114, 64))
        self.assertEqual(len(audio), 2)
        self.assertTrue(any(line.startswith("time=") for line in logs))


if __name__ == "__main__":
    unittest.main()
