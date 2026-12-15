# -*- coding: utf-8 -*-
"""Señales audiovisuales ligeras para priorizar momentos de ShortsAI.

No clasifica semánticamente objetos ni emociones: mide movimiento/cambios visuales
y energía/picos de audio. La voz y su contenido se analizan con Faster-Whisper.
Solo necesita FFmpeg y la biblioteca estándar de Python.
"""
import math
import subprocess
import wave
from array import array
from pathlib import Path


def _normalizar(valores):
    positivos = sorted(v for v in valores if v > 0)
    if not positivos:
        return [0.0] * len(valores)
    limite = positivos[min(len(positivos) - 1, int(len(positivos) * 0.90))]
    if limite <= 0:
        return [0.0] * len(valores)
    return [min(1.0, max(0.0, v / limite)) for v in valores]


def _leer_video(video, duracion, log):
    """Mide movimiento a 1 fps, usando NVDEC para no decodificar todo en la CPU."""
    cpu_cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(video),
        "-an", "-vf", "fps=1,scale=160:90:flags=fast_bilinear,format=gray",
        "-f", "rawvideo", "-pix_fmt", "gray", "pipe:1"
    ]
    # Escala los frames en la GPU antes de descargarlos para reducir tanto
    # la carga de CPU como el tráfico entre GPU y memoria del sistema.
    gpu_cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-hwaccel", "cuda",
        "-hwaccel_output_format", "cuda", "-i", str(video), "-an",
        "-vf", "scale_cuda=160:90,hwdownload,format=nv12,fps=1,format=gray",
        "-f", "rawvideo", "-pix_fmt", "gray", "pipe:1"
    ]
    frame_bytes = 160 * 90

    def leer(cmd):
        process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        cambios = []
        anterior = None
        try:
            while True:
                frame = process.stdout.read(frame_bytes)
                if len(frame) != frame_bytes:
                    break
                if anterior is None:
                    cambios.append(0.0)
                else:
                    diferencia = sum(abs(frame[i] - anterior[i]) for i in range(0, frame_bytes, 8))
                    cambios.append(diferencia / ((frame_bytes + 7) // 8 * 255))
                anterior = frame
                if len(cambios) % 600 == 0:
                    log(f"Análisis visual: {len(cambios)} fotogramas muestreados...")
            error = process.stderr.read().decode("utf-8", errors="replace")
            code = process.wait()
            return cambios, code, error
        finally:
            if process.poll() is None:
                process.kill()

    log("Decodificando imagen con NVDEC y muestreando a 1 fps...")
    cambios, code, error = leer(gpu_cmd)
    if code:
        log("NVDEC no está disponible para este archivo; se analizará la imagen con CPU. " + error[-300:])
        cambios, code, error = leer(cpu_cmd)
    if code:
        raise RuntimeError("FFmpeg no pudo analizar los fotogramas: " + error[-1200:])
    esperado = max(1, int(math.ceil(duracion)))
    cambios = (cambios + [0.0] * esperado)[:esperado]
    return _normalizar(cambios)

def _leer_audio(video, duracion, workdir, log, audio_stream_index=1):
    """Extrae la pista de voz de OBS (normalmente la segunda) y mide su energía."""
    wav_path = Path(workdir) / "audio_analisis_temporal.wav"
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(video),
        "-map", f"0:a:{int(audio_stream_index)}", "-vn", "-ac", "1", "-ar", "8000", "-c:a", "pcm_s16le", str(wav_path)
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode:
        if int(audio_stream_index) != 0:
            log("No se encontró la pista de micrófono para medir la voz; se probará la primera pista de audio.")
            cmd[cmd.index("-map") + 1] = "0:a:0"
            result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if result.returncode:
            log("No se pudo extraer audio para análisis de intensidad; se continuará con imagen y transcripción.")
            return [0.0] * max(1, int(math.ceil(duracion)))
    energias = []
    try:
        with wave.open(str(wav_path), "rb") as wav:
            if wav.getnchannels() != 1 or wav.getsampwidth() != 2:
                return [0.0] * max(1, int(math.ceil(duracion)))
            while True:
                raw = wav.readframes(4000)  # 0,5 segundos
                if not raw:
                    break
                muestras = array("h")
                muestras.frombytes(raw)
                if not muestras:
                    energias.append(0.0)
                    continue
                suma = sum(int(x) * int(x) for x in muestras)
                rms = math.sqrt(suma / len(muestras)) / 32768.0
                pico = max(abs(int(x)) for x in muestras) / 32768.0
                energias.append(min(1.0, rms * 1.7 + pico * 0.25))
    finally:
        try:
            wav_path.unlink()
        except OSError:
            pass
    por_segundo = []
    for index in range(0, len(energias), 2):
        bloque = energias[index:index + 2]
        por_segundo.append(max(bloque) if bloque else 0.0)
    esperado = max(1, int(math.ceil(duracion)))
    por_segundo = (por_segundo + [0.0] * esperado)[:esperado]
    return _normalizar(por_segundo)


def analizar_senales(video, duracion, workdir, log=print, audio_stream_index=1):
    """Devuelve listas por segundo: movimiento visual y energía de audio."""
    log("Analizando imagen: movimiento y cambios entre fotogramas...")
    visual = _leer_video(video, duracion, log)
    log("Analizando audio: intensidad y picos...")
    audio = _leer_audio(video, duracion, workdir, log, audio_stream_index=audio_stream_index)
    log("Análisis audiovisual terminado.")
    return {"visual": visual, "audio": audio}


def puntuacion_ventana(senales, inicio, fin, perfil):
    """Resume la actividad más alta de una ventana en escala 0..1."""
    if not senales:
        return 0.0, 0.0
    a = max(0, int(inicio))
    b = min(len(senales.get("visual", [])), max(a + 1, int(math.ceil(fin))))
    if b <= a:
        return 0.0, 0.0

    def actividad_sostenida(values):
        fragmento = values[a:b]
        if not fragmento:
            return 0.0
        top = sorted(fragmento, reverse=True)[:max(1, len(fragmento) // 5)]
        media = sum(fragmento) / len(fragmento)
        # Reduce el peso de un pico aislado de juego o de imagen.
        return 0.7 * media + 0.3 * (sum(top) / len(top))

    visual = actividad_sostenida(senales.get("visual", []))
    audio = actividad_sostenida(senales.get("audio", []))
    # Ambos perfiles usan ambas modalidades, pero gameplay pondera algo más
    # la actividad visual y vlog la dinámica de audio.
    return visual, audio
