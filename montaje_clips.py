# -*- coding: utf-8 -*-
"""Local semantic ordering and GPU-aware assembly for multiple source clips."""
import json
import subprocess
import urllib.request
from fractions import Fraction
from pathlib import Path

from edicion_horizontal import (
    ffmpeg_executable,
    ffprobe_executable,
    _nvenc_disponible,
    _nvenc_video_args,
)


MODEL_NAME = "qwen2.5vl:7b"
MAX_SOURCE_CLIPS = 32


def parse_ai_order(response, item_count):
    """Validate an Ollama ordering response and return ordered IDs plus reasons."""
    if isinstance(response, str):
        try:
            response = json.loads(response)
        except (ValueError, json.JSONDecodeError) as exc:
            raise ValueError("La IA no devolvió un JSON válido para ordenar los clips.") from exc
    entries = response.get("order") if isinstance(response, dict) else None
    if not isinstance(entries, list):
        raise ValueError("La respuesta de la IA no contiene una lista «order».")
    normalized = []
    ids = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("La IA devolvió un elemento de orden no válido.")
        try:
            item_id = int(entry["id"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("La IA devolvió un id de clip no válido.") from exc
        ids.append(item_id)
        normalized.append({
            "id": item_id,
            "reason": str(entry.get("reason", "")).strip()[:300],
        })
    expected = set(range(1, item_count + 1))
    if len(ids) != item_count or len(set(ids)) != item_count or set(ids) != expected:
        raise ValueError(
            "La IA no ordenó cada clip exactamente una vez. No se montará un orden incompleto."
        )
    return normalized


def _probe(path):
    command = [
        ffprobe_executable(), "-v", "error", "-show_entries",
        "format=duration:stream=codec_type,width,height,avg_frame_rate,r_frame_rate",
        "-of", "json", str(path),
    ]
    result = subprocess.run(command, capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=60)
    if result.returncode:
        raise RuntimeError(f"No se pudo analizar {Path(path).name}: {result.stderr[-700:]}")
    try:
        data = json.loads(result.stdout)
        streams = data.get("streams", [])
        video = next(item for item in streams if item.get("codec_type") == "video")
        duration = float(data.get("format", {}).get("duration", 0))
        width, height = int(video.get("width", 0)), int(video.get("height", 0))
        rate = video.get("avg_frame_rate") or video.get("r_frame_rate") or "60/1"
        fps = float(Fraction(rate))
    except (ValueError, TypeError, StopIteration, KeyError, ZeroDivisionError) as exc:
        raise RuntimeError(f"FFprobe devolvió datos incompletos para {Path(path).name}.") from exc
    if duration <= 0 or width <= 0 or height <= 0:
        raise RuntimeError(f"El vídeo {Path(path).name} no tiene duración o resolución válida.")
    return {
        "path": str(Path(path).resolve()),
        "name": Path(path).name,
        "duration": duration,
        "width": width,
        "height": height,
        "fps": fps if 1 <= fps <= 240 else 60.0,
        "audio_count": sum(1 for item in streams if item.get("codec_type") == "audio"),
    }


def _frame(path, duration):
    command = [
        ffmpeg_executable(), "-hide_banner", "-loglevel", "error", "-ss",
        f"{max(0.0, duration * 0.55):.3f}", "-i", str(path), "-frames:v", "1",
        "-vf", "scale=384:216:force_original_aspect_ratio=decrease",
        "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1",
    ]
    try:
        result = subprocess.run(command, capture_output=True, timeout=30)
        if result.returncode == 0 and result.stdout:
            import base64
            return base64.b64encode(result.stdout).decode("ascii")
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def _check_model(model_name):
    request = urllib.request.Request("http://127.0.0.1:11434/api/tags")
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            data = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise RuntimeError(
            "No está disponible Ollama. Ábrelo y comprueba que qwen2.5vl:7b está instalado."
        ) from exc
    installed = {item.get("name", "") for item in data.get("models", [])}
    if model_name not in installed:
        raise RuntimeError(
            f"Falta el modelo local {model_name}. En Ollama ejecuta «ollama pull {model_name}»."
        )


def ordenar_clips(videos, workdir, log=print, use_ai=True, model_name=MODEL_NAME):
    """Prepare source summaries and optionally ask the local VLM for narrative order."""
    paths = [Path(item) for item in videos]
    if not 2 <= len(paths) <= MAX_SOURCE_CLIPS:
        raise ValueError(f"Selecciona entre 2 y {MAX_SOURCE_CLIPS} clips para un montaje múltiple.")
    if len({str(path.resolve()).casefold() for path in paths}) != len(paths):
        raise ValueError("La lista contiene el mismo archivo más de una vez.")

    if use_ai:
        _check_model(model_name)
    records = []
    for index, path in enumerate(paths, 1):
        info = _probe(path)
        record = {**info, "input_id": index, "transcript": "", "image": None, "reason": ""}
        if use_ai:
            log(f"Analizando clip {index}/{len(paths)}: {path.name}")
            try:
                from transcribir import transcribir_video
                transcript, _ = transcribir_video(
                    path, Path(workdir) / f"transcripcion_{index:02}",
                    log, model_size="small", language="es",
                    audio_stream_index=1, ffmpeg_executable=ffmpeg_executable(),
                )
                record["transcript"] = " ".join(
                    str(segment.get("text", "")).strip() for segment in transcript
                )[:1800]
            except Exception as exc:
                log(f"No se pudo transcribir {path.name}; se usará la imagen y el nombre. {exc}")
            record["image"] = _frame(path, info["duration"])

        records.append(record)

    if not use_ai:
        log("IA local desactivada: se conservará el orden en que añadiste los archivos.")
        return records

    messages = [{
        "role": "system",
        "content": (
            "Eres montador de vídeo. Ordena clips fuente en una secuencia que se entienda y tenga ritmo. "
            "Usa la transcripción, la imagen y los nombres como pistas, sin inventar una historia ni "
            "atribuir acciones que no aparecen. Si hay introducción, desarrollo y resultado, ordénalos "
            "con esa progresión. Si los clips son de momentos independientes, elige una secuencia que "
            "abra fuerte y mantenga variedad. Incluye todos los clips una sola vez."
        ),
    }]
    for record in records:
        message = {
            "role": "user",
            "content": (
                f"Clip {record['input_id']}: archivo «{record['name']}», "
                f"duración {record['duration']:.1f} segundos. "
                f"Voz reconocida: {record['transcript'] or '(sin transcripción disponible)'}"
            ),
        }
        if record["image"]:
            message["images"] = [record["image"]]
        messages.append(message)
    messages.append({
        "role": "user",
        "content": (
            "Devuelve solo JSON con la secuencia completa: "
            '{"order":[{"id":1,"reason":"motivo breve"}]}. '
            f"Usa exactamente una vez cada id del 1 al {len(records)}."
        ),
    })
    payload = json.dumps({
        "model": model_name, "messages": messages, "stream": False,
        "format": "json", "options": {"temperature": 0.1},
    }).encode("utf-8")
    request = urllib.request.Request(
        "http://127.0.0.1:11434/api/chat", data=payload,
        headers={"Content-Type": "application/json"}, method="POST",
    )
    log(f"IA local: ordenando {len(records)} clips por contexto y continuidad...")
    try:
        with urllib.request.urlopen(request, timeout=900) as response:
            result = json.loads(response.read().decode("utf-8"))
        order = parse_ai_order(result.get("message", {}).get("content", "{}"), len(records))
    except Exception as exc:
        raise RuntimeError(f"No se pudo ordenar el material con la IA local: {exc}") from exc

    by_id = {record["input_id"]: record for record in records}
    ordered = []
    for position, item in enumerate(order, 1):
        record = dict(by_id[item["id"]])
        record["position"] = position
        record["reason"] = item["reason"]
        ordered.append(record)
        log(f"{position}. {record['name']} — {item['reason'] or 'orden sugerido por contexto'}")
    return ordered


def montar_clips(videos, destination, log=print, fast_mode=False, horizontal_output=True):
    """Join varied source clips in a single MP4 using the first clip's canvas and FPS."""
    paths = [Path(item) for item in videos]
    if not 2 <= len(paths) <= MAX_SOURCE_CLIPS:
        raise ValueError(f"Selecciona entre 2 y {MAX_SOURCE_CLIPS} clips para montar.")
    info = [_probe(path) for path in paths]
    if horizontal_output:
        height = max(2, min(1440, info[0]["height"]) // 2 * 2)
        width = max(2, round(height * 16 / 9) // 2 * 2)
    else:
        width = max(2, info[0]["width"] - info[0]["width"] % 2)
        height = max(2, info[0]["height"] - info[0]["height"] % 2)
    fps = max(1, min(240, round(info[0]["fps"])))
    filters = []
    labels = []
    audio_count = max(1, max(item["audio_count"] for item in info))
    output_labels = ["[outv]"] + [f"[outa{track}]" for track in range(audio_count)]
    command = [ffmpeg_executable(), "-y", "-hide_banner", "-loglevel", "error"]
    for index, item in enumerate(info):
        command += ["-i", item["path"]]
        duration = f"{item['duration']:.6f}"
        filters.append(
            f"[{index}:v:0]fps={fps},scale={width}:{height}:"
            f"force_original_aspect_ratio=decrease:force_divisible_by=2,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,"
            f"setsar=1,format=yuv420p[v{index}]"
        )
        clip_labels = [f"[v{index}]"]
        for track in range(audio_count):
            label = f"a{index}_{track}"
            if track < item["audio_count"]:
                filters.append(
                    f"[{index}:a:{track}]aresample=48000:async=1:first_pts=0,"
                    f"aformat=sample_fmts=fltp:channel_layouts=stereo,apad,"
                    f"atrim=duration={duration},asetpts=PTS-STARTPTS[{label}]"
                )
            else:
                filters.append(
                    f"anullsrc=r=48000:cl=stereo,atrim=duration={duration},"
                    f"asetpts=PTS-STARTPTS[{label}]"
                )
            clip_labels.append(f"[{label}]")
        labels.extend(clip_labels)
    filters.append(
        "".join(labels) + f"concat=n={len(info)}:v=1:a={audio_count}"
        + "".join(output_labels)
    )
    command += ["-filter_complex", ";".join(filters), "-map", "[outv]"]
    for track in range(audio_count):
        command += ["-map", f"[outa{track}]"]
    command_base = list(command) + ["-progress", "pipe:1", "-nostats"]
    audio_args = ["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(destination)]

    def execute(args):
        process = subprocess.Popen(
            args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", bufsize=1
        )
        for line in process.stdout:
            line = line.strip()
            if line.startswith("out_time=") and line[9:] != "N/A":
                log("time=" + line[9:])
        error = process.stderr.read()
        return process.wait(), error

    nvenc_available = _nvenc_disponible(command[0])
    if nvenc_available:
        code, error = execute(command_base + _nvenc_video_args(
            fps, hardware_frames=False, fast_mode=fast_mode
        ) + audio_args)
        if code:
            log("NVENC falló en el montaje; reintentando con x264.")
            code, error = execute(
                command_base + ["-c:v", "libx264", "-preset", "medium", "-crf", "18",
                                "-pix_fmt", "yuv420p"] + audio_args
            )
    else:
        log("NVENC no está disponible; el montaje se codificará con x264 en CPU.")
        code, error = execute(
            command_base + ["-c:v", "libx264", "-preset", "medium", "-crf", "18",
                            "-pix_fmt", "yuv420p"] + audio_args
        )
    if code:
        raise RuntimeError("FFmpeg no pudo montar los clips: " + (error or "")[-1800:])
    destination = Path(destination)
    if not destination.is_file() or destination.stat().st_size == 0:
        raise RuntimeError("FFmpeg terminó sin crear el vídeo montado.")
    log(f"Montaje exportado: {destination}")
    return destination
