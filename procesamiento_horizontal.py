# -*- coding: utf-8 -*-
"""Edición horizontal de grabaciones largas."""
import re
import subprocess
from pathlib import Path

def detectar_silencios(video, duracion, log=print, umbral_db=-38, minimo=1.0):
    cmd = ["ffmpeg", "-hide_banner", "-i", str(video), "-vn", "-af",
           f"silencedetect=noise={int(umbral_db)}dB:d={float(minimo):.2f}", "-f", "null", "-"]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, encoding="utf-8", errors="replace")
    output = proc.stderr or ""
    if proc.returncode not in (0, 1):
        raise RuntimeError("FFmpeg no pudo detectar silencios: " + output[-1200:])
    starts = [float(x) for x in re.findall(r"silence_start:\s*([0-9.]+)", output)]
    ends = [float(x) for x in re.findall(r"silence_end:\s*([0-9.]+)", output)]
    silences = []
    for i, start in enumerate(starts):
        end = ends[i] if i < len(ends) else float(duracion)
        if end > start:
            silences.append((max(0.0, start), min(float(duracion), end)))
    log(f"Silencios detectados: {len(silences)}")
    return silences

def intervalos_con_voz(duracion, silences, padding=0.35):
    cuts = []
    for start, end in silences:
        a, b = max(0.0, start + padding), min(float(duracion), end - padding)
        if b > a:
            cuts.append((a, b))
    merged = []
    for a, b in cuts:
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    keep, cursor = [], 0.0
    for a, b in merged:
        if a > cursor:
            keep.append((cursor, a))
        cursor = max(cursor, b)
    if cursor < duracion:
        keep.append((cursor, float(duracion)))
    keep = [(a, b) for a, b in keep if b-a > 0.12]
    return keep or [(0.0, float(duracion))]

def renderizar_intervalos(video, intervalos, destino, log=print):
    if not intervalos:
        raise ValueError("No hay intervalos que conservar.")
    parts = []
    for i, (start, end) in enumerate(intervalos):
        parts.append(f"[0:v]trim=start={start:.4f}:end={end:.4f},setpts=PTS-STARTPTS[v{i}]")
        parts.append(f"[0:a:0]atrim=start={start:.4f}:end={end:.4f},asetpts=PTS-STARTPTS[a{i}]")
    labels = "".join(f"[v{i}][a{i}]" for i in range(len(intervalos)))
    parts.append(f"{labels}concat=n={len(intervalos)}:v=1:a=1[outv][outa]")
    cmd = ["ffmpeg", "-y", "-hide_banner", "-i", str(video), "-filter_complex", ";".join(parts),
           "-map", "[outv]", "-map", "[outa]", "-c:v", "libx264", "-preset", "medium",
           "-crf", "19", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
           "-movflags", "+faststart", str(destino)]
    log(f"Montando vídeo horizontal con {len(intervalos)} tramos...")
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace")
    for line in proc.stdout:
        if line.strip():
            log(line.strip())
    if proc.wait():
        raise RuntimeError("FFmpeg falló al montar los intervalos.")
    return Path(destino)

def renderizar_compilacion(video, momentos, destino, log=print):
    return renderizar_intervalos(video, [(float(x["start"]), float(x["end"])) for x in momentos], destino, log)
