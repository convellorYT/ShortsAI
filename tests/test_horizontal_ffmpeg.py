import json
import subprocess
import tempfile
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from edicion_horizontal import (
    _nvenc_video_args, exportar_srt, ffmpeg_executable, ffprobe_executable,
    mux_subtitulo_ass, renderizar_intervalos,
)


def run(cmd):
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout)[-3000:])
    return result


def main():
    nvenc = _nvenc_video_args(25.0)
    for expected in (("-rc", "constqp"), ("-qp", "18"), ("-preset", "p5"), ("-tune", "hq"),
                     ("-multipass", "fullres"), ("-profile:v", "high"),
                     ("-spatial-aq", "1"), ("-rc-lookahead", "0"),
                     ("-bf", "2"), ("-g", "50")):
        pos = nvenc.index(expected[0])
        assert nvenc[pos + 1] == expected[1], f"Configuración NVENC incorrecta: {expected}"
    cuda_nvenc = _nvenc_video_args(25.0, hardware_frames=True)
    assert "-pix_fmt" not in cuda_nvenc, "La ruta CUDA no debe provocar una descarga/conversión a CPU"

    with tempfile.TemporaryDirectory(prefix="sai_ffmpeg_test_") as folder:
        root = Path(folder)
        source = root / "input_two_audio.mp4"
        output = root / "output_two_audio.mkv"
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
            "stream=codec_type,codec_name,width,height,avg_frame_rate:format=duration,format_name", "-of", "json", str(output)
        ])
        data = json.loads(probe.stdout)
        audio_tracks = [x for x in data.get("streams", []) if x.get("codec_type") == "audio"]
        duration = float(data.get("format", {}).get("duration", 0))
        assert "matroska" in data.get("format", {}).get("format_name", ""), "La salida horizontal debe ser MKV"
        assert len(audio_tracks) == 2, f"Se esperaban 2 pistas de audio y hay {len(audio_tracks)}"
        video_track = next(x for x in data["streams"] if x.get("codec_type") == "video")
        assert (video_track["width"], video_track["height"]) == (320, 180), "Se cambió la resolución original"
        assert video_track["avg_frame_rate"] == "25/1", f"FPS no preservados: {video_track['avg_frame_rate']}"
        packet_data = json.loads(run([
            ffprobe_executable(), "-v", "error", "-select_streams", "a",
            "-show_packets", "-show_entries", "packet=stream_index,pts_time,duration_time",
            "-of", "json", str(output)
        ]).stdout)
        audio_ends = {}
        for packet in packet_data.get("packets", []):
            if packet.get("pts_time") is not None and packet.get("duration_time") is not None:
                stream_index = packet["stream_index"]
                end = float(packet["pts_time"]) + float(packet["duration_time"])
                audio_ends[stream_index] = max(audio_ends.get(stream_index, end), end)
        assert len(audio_ends) == 2 and max(audio_ends.values()) - min(audio_ends.values()) < 0.1, "Las pistas de audio quedaron desincronizadas"
        assert 18.0 <= duration <= 22.0, f"Duración inesperada del montaje de 500 cortes: {duration}"

        # La pista ASS debe quedar seleccionable y el remux no debe recodificar
        # el vídeo ni eliminar ninguna pista de audio.
        ass = root / "subtitles.ass"
        ass.write_text(
            "[Script Info]\nScriptType: v4.00+\nPlayResX: 1920\nPlayResY: 1080\n"
            "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: Default,Arial,52,&H00FFFFFF,&H0000FFFF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,2,1,2,20,20,20,1\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            "Dialogue: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,Prueba\n",
            encoding="utf-8",
        )
        subtitled = root / "output_with_subtitles.mkv"
        mux_subtitulo_ass(output, ass, subtitled, log=lambda _: None)
        soft_probe = run([
            ffprobe_executable(), "-v", "error", "-show_entries",
            "stream=codec_type,codec_name,width,height,avg_frame_rate", "-of", "json", str(subtitled)
        ])
        soft_data = json.loads(soft_probe.stdout)
        assert len([x for x in soft_data["streams"] if x.get("codec_type") == "audio"]) == 2
        subtitle_tracks = [x for x in soft_data["streams"] if x.get("codec_type") == "subtitle"]
        assert len(subtitle_tracks) == 1 and subtitle_tracks[0]["codec_name"] == "ass"
        soft_video = next(x for x in soft_data["streams"] if x.get("codec_type") == "video")
        assert soft_video["codec_name"] == video_track["codec_name"], "El remux recodificó el vídeo"

        srt = root / "captions.srt"
        exportar_srt([{"word": "Hola", "start": 0.1, "end": 0.5}, {"word": "mundo.", "start": 0.5, "end": 0.9}], srt)
        srt_text = srt.read_text(encoding="utf-8-sig")
        assert "00:00:00,100 --> 00:00:00,900" in srt_text and "Hola mundo." in srt_text
        print(f"OK: montaje de 500 cortes {duration:.2f}s con {len(audio_tracks)} pistas de audio.")


if __name__ == "__main__":
    main()
