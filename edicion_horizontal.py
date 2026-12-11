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

def renderizar_intervalos(video, intervalos, destino, log=print):
    if not intervalos:
        raise ValueError("No hay momentos seleccionados.")
    # Conserva las dos pistas independientes de OBS: juego (1) y micrófono (2).
    import json
    probe = subprocess.run(
        [ffprobe_executable(), "-v", "error", "-select_streams", "a",
         "-show_entries", "stream=index", "-of", "json", str(video)],
        capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    try:
        audio_count = len(json.loads(probe.stdout).get("streams", [])) if probe.returncode == 0 else 1
    except (ValueError, json.JSONDecodeError):
        audio_count = 1
    audio_count = 2 if audio_count >= 2 else 1
    filtros = []
    for i, (a, b) in enumerate(intervalos):
        filtros.append(f"[0:v:0]trim=start={a:.4f}:end={b:.4f},setpts=PTS-STARTPTS[v{i}]")
        for track in range(audio_count):
            filtros.append(f"[0:a:{track}]atrim=start={a:.4f}:end={b:.4f},asetpts=PTS-STARTPTS[a{track}_{i}]")
    entradas = "".join(
        f"[v{i}]" + "".join(f"[a{track}_{i}]" for track in range(audio_count))
        for i in range(len(intervalos))
    )
    outputs = "".join(f"[outa{track}]" for track in range(audio_count))
    filtros.append(f"{entradas}concat=n={len(intervalos)}:v=1:a={audio_count}[outv]{outputs}")
    # No pasar el grafo completo como argumento de Windows: con muchos cortes
    # supera el límite de CreateProcess (WinError 206). Se escribe en un archivo temporal.
    import tempfile
    graph_path = None
    try:
        fd, graph_path = tempfile.mkstemp(prefix="sai_", suffix=".txt")
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as graph_file:
            graph_file.write(";".join(filtros))
        cmd = [ffmpeg_executable(), "-y", "-hide_banner", "-i", str(video),
               "-filter_complex_script", graph_path, "-map", "[outv]"]
        for track in range(audio_count):
            cmd += ["-map", f"[outa{track}]"]
        cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(destino)]
        log(f"Montando vídeo horizontal con {len(intervalos)} segmentos y {audio_count} pista(s) de audio...")
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, encoding="utf-8", errors="replace")
        diagnostico = []
        for line in p.stdout:
            if line.strip():
                diagnostico.append(line.rstrip())
                if len(diagnostico) > 80:
                    diagnostico.pop(0)
                log(line.strip())
        codigo = p.wait()
        if codigo:
            detalle = "\\n".join(diagnostico[-35:])
            raise RuntimeError(f"FFmpeg no pudo montar el vídeo horizontal (código {codigo}).\\n{detalle}")
    finally:
        if graph_path and os.path.exists(graph_path):
            try:
                os.remove(graph_path)
            except OSError:
                pass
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
