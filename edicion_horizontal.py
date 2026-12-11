# -*- coding: utf-8 -*-
"""Herramientas de edición horizontal para ShortsAI."""
import re
import subprocess
import shutil
import sys
import os
from pathlib import Path


def ffmpeg_executable():
    base = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
    executable = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    for candidate in (base / "ffmpeg" / executable, base / executable):
        if candidate.is_file():
            return str(candidate)
    found = shutil.which("ffmpeg")
    if found:
        return found
    raise RuntimeError("No encuentro FFmpeg. Instala FFmpeg o usa la distribución completa de ShortsAI.")

def ffprobe_executable():
    base = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
    executable = "ffprobe.exe" if os.name == "nt" else "ffprobe"
    for candidate in (base / "ffmpeg" / executable, base / executable):
        if candidate.is_file():
            return str(candidate)
    found = shutil.which("ffprobe")
    if found:
        return found
    raise RuntimeError("No encuentro FFprobe para identificar las pistas de audio.")

def detectar_silencios(video, duracion, log=print, umbral_db=-38, minimo=1.2, audio_stream_index=1):
    ffmpeg = ffmpeg_executable()
    filtro = f"silencedetect=noise={float(umbral_db):.1f}dB:d={float(minimo):.2f}"
    cmd = [ffmpeg, "-hide_banner", "-i", str(video), "-map", f"0:a:{int(audio_stream_index)}",
           "-vn", "-af", filtro, "-f", "null", "-"]
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode != 0 and int(audio_stream_index) != 0:
        log("No se encontró la pista de micrófono esperada; se analizará la pista de audio 1.")
        cmd[cmd.index("-map") + 1] = "0:a:0"
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode not in (0, 1):
        raise RuntimeError("Falló la detección de silencios: " + p.stderr[-1000:])
    starts = [float(x) for x in re.findall(r"silence_start:\s*([0-9.]+)", p.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end:\s*([0-9.]+)", p.stderr)]
    result = []
    for i, start in enumerate(starts):
        end = ends[i] if i < len(ends) else float(duracion)
        if end > start:
            result.append((max(0.0, start), min(float(duracion), end)))
    log(f"Silencios largos detectados: {len(result)}")
    return result

def intervalos_conservados(duracion, silencios, margen=0.35):
    cortes = []
    for inicio, fin in silencios:
        a, b = max(0.0, inicio + margen), min(float(duracion), fin - margen)
        if b > a:
            cortes.append((a, b))
    cortes.sort()
    unidos = []
    for a, b in cortes:
        if unidos and a <= unidos[-1][1]:
            unidos[-1] = (unidos[-1][0], max(unidos[-1][1], b))
        else:
            unidos.append((a, b))
    conservar, cursor = [], 0.0
    for a, b in unidos:
        if a > cursor:
            conservar.append((cursor, a))
        cursor = max(cursor, b)
    if cursor < duracion:
        conservar.append((cursor, float(duracion)))
    conservar = [(a, b) for a, b in conservar if b-a >= 0.15]
    return conservar or [(0.0, float(duracion))]

def _nvenc_disponible(ffmpeg):
    """Comprueba que NVENC funciona realmente en este PC, no solo que exista en FFmpeg."""
    cmd = [
        ffmpeg, "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.1",
        "-frames:v", "1", "-an", "-c:v", "h264_nvenc",
        "-preset", "p1", "-f", "null", "-"
    ]
    try:
        prueba = subprocess.run(
            cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=15
        )
        return prueba.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def renderizar_intervalos(video, intervalos, destino, log=print):
    """Renderiza intervalos en bloques pequeños y concatena los resultados.

    Evita expresiones select/aselect gigantes y grafos con cientos de ramas,
    que pueden agotar memoria o superar los límites del parser de FFmpeg.
    """
    if not intervalos:
        raise ValueError("No hay momentos seleccionados.")
    import json
    import tempfile

    probe = subprocess.run(
        [ffprobe_executable(), "-v", "error", "-select_streams", "a",
         "-show_entries", "stream=index", "-of", "json", str(video)],
        capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    try:
        audio_count = len(json.loads(probe.stdout).get("streams", [])) if probe.returncode == 0 else 0
    except (ValueError, json.JSONDecodeError):
        audio_count = 0
    audio_count = min(audio_count, 2)

    intervalos = sorted(
        (max(0.0, float(a)), max(0.0, float(b)))
        for a, b in intervalos if float(b) > float(a)
    )
    if not intervalos:
        raise ValueError("Los intervalos de montaje no son válidos.")

    ffmpeg = ffmpeg_executable()
    usar_nvenc = _nvenc_disponible(ffmpeg)
    if usar_nvenc:
        video_args = [
            "-c:v", "h264_nvenc", "-preset", "p1", "-tune", "hq",
            "-rc", "vbr", "-cq", "22", "-b:v", "0", "-pix_fmt", "yuv420p"
        ]
        log("Codificación de vídeo: NVIDIA NVENC (RTX, preset p1 - máxima rapidez).")
    else:
        video_args = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "20", "-pix_fmt", "yuv420p"]
        log("NVENC no está disponible en este equipo/FFmpeg; se usará x264 ultrafast como alternativa.")

    def ejecutar(cmd):
        p = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace"
        )
        diagnostico = []
        for line in p.stdout:
            if line.strip():
                diagnostico.append(line.rstrip())
                if len(diagnostico) > 80:
                    diagnostico.pop(0)
                log(line.strip())
        return p.wait(), diagnostico

    chunk_size = 24
    chunks = [intervalos[i:i + chunk_size] for i in range(0, len(intervalos), chunk_size)]
    log(
        f"Montaje horizontal optimizado: {len(intervalos)} segmentos en "
        f"{len(chunks)} bloques de hasta {chunk_size}; {audio_count} pista(s) de audio."
    )

    with tempfile.TemporaryDirectory(prefix="shortsai_horizontal_") as temp_dir:
        temp_path = Path(temp_dir)
        rendered = []
        for chunk_index, chunk in enumerate(chunks, start=1):
            rangos = "+".join(
                f"between(t,{start:.6f},{end:.6f})" for start, end in chunk
            )
            filters = [f"[0:v:0]select='{rangos}',setpts=N/(FRAME_RATE*TB)[outv]"]
            for track in range(audio_count):
                filters.append(
                    f"[0:a:{track}]aselect='{rangos}',asetpts=N/SR/TB[outa{track}]"
                )

            graph_path = temp_path / f"bloque_{chunk_index:03d}.txt"
            graph_path.write_text(";".join(filters), encoding="utf-8", newline="\n")
            part_path = temp_path / f"bloque_{chunk_index:03d}.mkv"
            cmd = [
                ffmpeg, "-y", "-hide_banner", "-i", str(video),
                "-/filter_complex", str(graph_path), "-map", "[outv]"
            ]
            for track in range(audio_count):
                cmd += ["-map", f"[outa{track}]"]
            cmd += video_args
            if audio_count:
                cmd += ["-c:a", "aac", "-b:a", "192k"]
            cmd += ["-avoid_negative_ts", "make_zero", str(part_path)]

            log(f"Procesando bloque {chunk_index}/{len(chunks)} ({len(chunk)} segmentos)...")
            code, diagnostics = ejecutar(cmd)
            if code and usar_nvenc:
                log("NVENC ha fallado en un bloque. Reintentando ese bloque con x264 ultrafast...")
                if part_path.exists():
                    part_path.unlink()
                fallback = [
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20", "-pix_fmt", "yuv420p"
                ]
                cmd = cmd[:cmd.index("-c:v")] + fallback + cmd[cmd.index("-c:a"):]
                code, diagnostics = ejecutar(cmd)
            if code:
                detail = "\\n".join(diagnostics[-30:])
                raise RuntimeError(
                    f"FFmpeg no pudo procesar el bloque {chunk_index} (código {code}).\\n{detail}"
                )
            if not part_path.is_file() or part_path.stat().st_size == 0:
                raise RuntimeError(f"FFmpeg no generó el bloque {chunk_index}.")
            rendered.append(part_path)

        concat_file = temp_path / "lista_concat.txt"
        concat_file.write_text(
            "".join(f"file '{p.name}'\\n" for p in rendered),
            encoding="utf-8", newline="\n"
        )
        final_cmd = [
            ffmpeg, "-y", "-hide_banner", "-f", "concat", "-safe", "0",
            "-i", str(concat_file), "-map", "0:v:0"
        ]
        for track in range(audio_count):
            final_cmd += ["-map", f"0:a:{track}"]
        final_cmd += ["-c", "copy", "-movflags", "+faststart", str(destino)]
        log("Uniendo los bloques sin volver a codificar...")
        code, diagnostics = ejecutar(final_cmd)
        if code:
            detail = "\\n".join(diagnostics[-30:])
            raise RuntimeError(f"FFmpeg no pudo unir los bloques (código {code}).\\n{detail}")

    return Path(destino)

def recortar_a_duracion(momentos, objetivo_segundos):
    """Elige momentos por puntuación hasta aproximarse al objetivo, sin solapamientos."""
    seleccion = []
    total = 0.0
    for item in sorted(momentos, key=lambda x: float(x.get("score", 0)), reverse=True):
        dur = float(item["end"]) - float(item["start"])
        if total + dur > objetivo_segundos * 1.15:
            continue
        if any(float(item["start"]) < float(x["end"]) and float(item["end"]) > float(x["start"]) for x in seleccion):
            continue
        seleccion.append(item)
        total += dur
        if total >= objetivo_segundos:
            break
    return sorted(seleccion, key=lambda x: float(x["start"]))

def formatear_tiempo(segundos):
    segundos = int(max(0, segundos))
    return f"{segundos//3600:02}:{(segundos%3600)//60:02}:{segundos%60:02}"
