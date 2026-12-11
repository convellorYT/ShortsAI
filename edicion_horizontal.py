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


def _nvenc_video_args(fps, hardware_frames=False):
    """Parámetros equivalentes a la configuración NVENC de OBS del usuario."""
    args = [
        "-c:v", "h264_nvenc", "-rc", "constqp", "-qp", "18",
        "-preset", "p5", "-tune", "hq", "-multipass", "fullres",
        "-profile:v", "high", "-spatial-aq", "1", "-rc-lookahead", "0",
        "-bf", "2", "-g", str(max(1, round(float(fps) * 2)))
    ]
    # NVENC acepta frames CUDA directamente. No fijar yuv420p en esta ruta:
    # hacerlo puede forzar una descarga/conversión de frames en CPU.
    if not hardware_frames:
        args += ["-pix_fmt", "yuv420p"]
    return args


def exportar_srt(words, destino):
    """Exporta palabras transcritas como frases legibles en un fichero SRT."""
    groups, current = [], []
    for word in sorted(words, key=lambda item: float(item.get("start", 0))):
        if not word.get("word") or float(word.get("end", 0)) <= float(word.get("start", 0)):
            continue
        current.append(word)
        if len(current) >= 8 or str(word["word"]).rstrip().endswith((".", "!", "?", "…")):
            groups.append(current)
            current = []
    if current:
        groups.append(current)

    def stamp(seconds):
        millis = max(0, round(float(seconds) * 1000))
        hours, remainder = divmod(millis, 3_600_000)
        minutes, remainder = divmod(remainder, 60_000)
        secs, millis = divmod(remainder, 1000)
        return f"{hours:02}:{minutes:02}:{secs:02},{millis:03}"

    entries = []
    for index, group in enumerate(groups, 1):
        entries.extend((
            str(index),
            f"{stamp(group[0]['start'])} --> {stamp(group[-1]['end'])}",
            " ".join(str(item["word"]).strip() for item in group),
            ""
        ))
    Path(destino).write_text("\n".join(entries), encoding="utf-8-sig", newline="\n")
    return Path(destino)


def mux_subtitulo_ass(video, ass_path, destino, log=print):
    """Añade ASS como pista desactivable, sin recodificar vídeo ni audio."""
    ffmpeg = ffmpeg_executable()
    cmd = [ffmpeg, "-y", "-hide_banner", "-i", str(video), "-i", str(ass_path),
           "-map", "0:v:0", "-map", "0:a?", "-map", "1:s:0",
           "-c:v", "copy", "-c:a", "copy", "-c:s", "ass",
           "-metadata:s:s:0", "language=spa", "-metadata:s:s:0", "title=Español",
           str(destino)]
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode:
        raise RuntimeError("No se pudo añadir la pista ASS seleccionable: " + (result.stderr or "")[-1600:])
    log("Subtítulos ASS añadidos como pista seleccionable (se pueden activar/desactivar al reproducir).")
    return Path(destino)


def renderizar_intervalos(video, intervalos, destino, log=print):
    """Selecciona los mismos rangos temporales en vídeo y en todas las pistas de audio.

    A diferencia del concat demuxer, los filtros select/aselect trabajan sobre
    fotogramas y muestras decodificados. Así los cortes no dependen de los
    keyframes y cada pista conserva exactamente la misma línea temporal.
    """
    if not intervalos:
        raise ValueError("No hay momentos seleccionados.")
    import json
    import tempfile
    from fractions import Fraction

    probe = subprocess.run(
        [
            ffprobe_executable(), "-v", "error", "-show_entries",
            "stream=index,codec_type,avg_frame_rate,r_frame_rate",
            "-of", "json", str(video)
        ],
        capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    if probe.returncode != 0:
        raise RuntimeError("No se pudo analizar el vídeo antes del montaje: " + probe.stderr[-800:])
    try:
        streams = json.loads(probe.stdout).get("streams", [])
    except (ValueError, json.JSONDecodeError) as exc:
        raise RuntimeError("FFprobe devolvió información no válida del vídeo.") from exc

    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not video_stream:
        raise RuntimeError("El archivo no contiene una pista de vídeo.")
    audio_streams = [s for s in streams if s.get("codec_type") == "audio"]

    try:
        fps = float(Fraction(video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate") or "60/1"))
    except (ValueError, ZeroDivisionError):
        fps = 60.0
    if not (1.0 <= fps <= 240.0):
        fps = 60.0

    # Normaliza y une intervalos solapados. No se aplica ningún margen adicional:
    # se respetan los tiempos calculados por la detección de silencios.
    valid = []
    for item in intervalos:
        try:
            start, end = float(item[0]), float(item[1])
        except (TypeError, ValueError, IndexError):
            continue
        if start >= 0 and end > start:
            valid.append((start, end))
    valid.sort()
    merged = []
    for start, end in valid:
        if merged and start <= merged[-1][1] + 0.001:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    if not merged:
        raise ValueError("Los intervalos de montaje no son válidos.")

    # FFmpeg construye un árbol interno para cada término de select/aselect.
    # En grabaciones largas, la detección de silencios puede producir miles
    # de tramos y agotar la memoria al analizar una expresión gigantesca.
    # Si ocurre, se conservan también las pausas más cortas hasta limitar el
    # filtro a un tamaño manejable. Solo se reintroduce silencio; nunca se
    # descarta contenido hablado o de gameplay adicional.
    max_filter_segments = 500
    if len(merged) > max_filter_segments:
        gaps = sorted(
            merged[i + 1][0] - merged[i][1]
            for i in range(len(merged) - 1)
        )
        gap_threshold = gaps[len(gaps) - max_filter_segments]
        compacted = [merged[0]]
        for start, end in merged[1:]:
            previous_start, previous_end = compacted[-1]
            if start - previous_end <= gap_threshold + 1e-9:
                compacted[-1] = (previous_start, end)
            else:
                compacted.append((start, end))
        log(
            f"Optimización de montaje: {len(merged)} tramos reducidos a "
            f"{len(compacted)} para evitar agotar la memoria de FFmpeg. "
            f"Se mantienen las pausas más cortas (hasta {gap_threshold:.3f} s)."
        )
        merged = compacted

    # Una sola pasada de decodificación: select/aselect reciben una búsqueda
    # binaria equilibrada sobre los intervalos, no una cadena OR lineal. La
    # expresión lineal creaba un árbol profundamente anidado y FFmpeg agotaba
    # memoria al analizar cientos de cortes. El árbol equilibrado mantiene
    # profundidad O(log n) y evita cientos de filtros trim/atrim concurrentes.
    def _balanced_interval_expr(items):
        def build(lo, hi):
            if lo >= hi:
                return "0"
            if hi - lo == 1:
                start, end = items[lo]
                return f"gte(t\\,{start:.6f})*lt(t\\,{end:.6f})"
            mid = (lo + hi) // 2
            pivot = (items[mid][0] + items[mid - 1][1]) / 2.0
            left = build(lo, mid)
            right = build(mid, hi)
            return f"if(lt(t\\,{pivot:.6f})\\,{left}\\,{right})"
        return build(0, len(items))

    expression = _balanced_interval_expr(merged)
    graph = [
        f"[0:v:0]select='{expression}',setpts=N/({fps:.8f}*TB)[vout]"
    ]
    for audio_index in range(len(audio_streams)):
        graph.append(
            f"[0:a:{audio_index}]aselect='{expression}',asetpts=N/SR/TB[aout{audio_index}]"
        )
    audio_count = len(audio_streams)

    ffmpeg = ffmpeg_executable()
    usar_nvenc = _nvenc_disponible(ffmpeg)
    if usar_nvenc:
        log("Codificación NVIDIA NVENC: QP constante 18, P5, HQ, multipaso a resolución completa, perfil High, AQ espacial, lookahead desactivado, 2 B-frames y GOP de 2 s.")
        attempts = [
            ("NVDEC + NVENC", True, _nvenc_video_args(fps, hardware_frames=True)),
            ("decodificación CPU + NVENC", False, _nvenc_video_args(fps)),
            ("decodificación CPU + x264", False,
             ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "20", "-pix_fmt", "yuv420p"]),
        ]
    else:
        log("NVENC no está disponible; se usará x264 ultrafast.")
        attempts = [
            ("decodificación CPU + x264", False,
             ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "20", "-pix_fmt", "yuv420p"]),
        ]

    with tempfile.TemporaryDirectory(prefix="shortsai_select_") as temp_dir:
        graph_path = Path(temp_dir) / "montaje_filter.txt"
        graph_path.write_text(";\n".join(graph) + "\n", encoding="utf-8", newline="\n")

        def build_command(hwdecode, video_args):
            cmd = [ffmpeg, "-y", "-hide_banner"]
            if hwdecode:
                # Mantiene los frames decodificados en memoria CUDA; select y
                # setpts solo leen/cambian metadatos y NVENC recibe los frames GPU.
                cmd += ["-hwaccel", "cuda", "-hwaccel_output_format", "cuda"]
            cmd += ["-i", str(video), "-/filter_complex", str(graph_path), "-map", "[vout]"]
            for index in range(len(audio_streams)):
                cmd += ["-map", f"[aout{index}]"]
            cmd += video_args
            if audio_streams:
                cmd += ["-c:a", "aac", "-b:a", "192k"]
            cmd += ["-r", f"{fps:.8f}", "-fps_mode", "cfr", str(destino)]
            return cmd

        def run_attempt(cmd):
            try:
                process = subprocess.Popen(
                    cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, encoding="utf-8", errors="replace", bufsize=1
                )
            except OSError as exc:
                return 127, [f"No se pudo iniciar FFmpeg: {exc}"]
            diagnostics = []
            for line in process.stdout:
                if line.strip():
                    diagnostics.append(line.rstrip())
                    if len(diagnostics) > 100:
                        diagnostics.pop(0)
                    log(line.strip())
            return process.wait(), diagnostics

        total = sum(end - start for start, end in merged)
        log(
            f"Montaje preciso: {len(merged)} segmentos, {len(audio_streams)} pista(s) "
            f"de audio, {total:.1f} s seleccionados."
        )
        log("Vídeo, audio del juego y micrófono se recortan con los mismos tiempos.")
        code, diagnostics = 1, []
        prior_diagnostics = []
        successful_path = None
        for attempt_index, (path_name, hwdecode, video_args) in enumerate(attempts):
            if attempt_index:
                try:
                    if os.path.exists(destino):
                        os.remove(destino)
                except OSError:
                    pass
                previous = attempts[attempt_index - 1][0]
                if previous == "NVDEC + NVENC":
                    log("La ruta NVDEC no ha podido procesar este vídeo; se reintentará con decodificación por CPU y NVENC.")
                elif "NVENC" in previous:
                    log("NVENC no pudo completar el montaje; se reintentará con x264 en CPU.")
            log(f"Render horizontal: {path_name}.")
            code, diagnostics = run_attempt(build_command(hwdecode, video_args))
            if code == 0:
                successful_path = path_name
                break
            prior_diagnostics.extend(diagnostics[-15:])
        if successful_path == "NVDEC + NVENC":
            log("Ruta GPU activa: decodificación NVDEC y codificación NVENC.")
        elif successful_path == "decodificación CPU + NVENC":
            log("NVENC activo; el vídeo se decodificó en CPU porque NVDEC no estaba disponible para este archivo.")
        elif successful_path == "decodificación CPU + x264" and usar_nvenc:
            log("Se completó el montaje con x264 en CPU como último recurso.")
        if code:
            detail = "\n".join((prior_diagnostics + diagnostics)[-40:])
            raise RuntimeError(f"FFmpeg no pudo montar el vídeo horizontal (código {code}).\n{detail}")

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
