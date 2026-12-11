import json
import subprocess
import tempfile
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from edicion_horizontal import ffmpeg_executable, ffprobe_executable, renderizar_intervalos


def run(cmd):
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout)[-3000:])
    return result


def main():
    with tempfile.TemporaryDirectory(prefix="sai_ffmpeg_test_") as folder:
        root = Path(folder)
        source = root / "input_two_audio.mp4"
        output = root / "output_two_audio.mp4"
        run([
            ffmpeg_executable(), "-y", "-hide_banner",
            "-f", "lavfi", "-i", "testsrc=size=320x180:rate=25:duration=50",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=50",
            "-f", "lavfi", "-i", "sine=frequency=880:sample_rate=48000:duration=50",
            "-map", "0:v:0", "-map", "1:a:0", "-map", "2:a:0",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(source)
        ])

        # Stress test: 500 cortes independientes en una grabación de 50 s.
        # Cada intervalo conserva un fotograma a 25 fps aproximadamente y
        # ambas pistas de audio deben mantener el mismo montaje temporal.
        intervals = [(i * 0.1, i * 0.1 + 0.04) for i in range(500)]
        renderizar_intervalos(source, intervals, output, log=print)
        probe = run([
            ffprobe_executable(), "-v", "error", "-show_entries",
            "stream=codec_type:format=duration", "-of", "json", str(output)
        ])
        data = json.loads(probe.stdout)
        audio_tracks = [x for x in data.get("streams", []) if x.get("codec_type") == "audio"]
        duration = float(data.get("format", {}).get("duration", 0))
        assert len(audio_tracks) == 2, f"Se esperaban 2 pistas de audio y hay {len(audio_tracks)}"
        assert 18.0 <= duration <= 22.0, f"Duración inesperada del montaje de 500 cortes: {duration}"
        print(f"OK: montaje de 500 cortes {duration:.2f}s con {len(audio_tracks)} pistas de audio.")


if __name__ == "__main__":
    main()
