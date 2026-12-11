# -*- coding: utf-8 -*-
"""Transcripcion completa de videos con Faster-Whisper.

Uso desde ShortsAI:
    transcribir_video(ruta_video, carpeta_salida, callback_log)

Tambien puede ejecutarse directamente para probar la transcripcion:
    python transcribir.py "D:\\Videos\\gameplay.mp4"
"""

import os
import sys
import json
from pathlib import Path

_DLL_HANDLES = []


def _preparar_cuda(log, app_dir=None):
    base = Path(app_dir) if app_dir else (Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent)
    rutas = [
        base / "cuda-libs",
        Path(sys.prefix) / "Lib/site-packages/nvidia/cublas/bin",
        Path(sys.prefix) / "Lib/site-packages/nvidia/cudnn/bin",
        Path(sys.prefix) / "Lib/site-packages/nvidia/cuda_runtime/bin",
        Path(sys.prefix) / "Lib/site-packages/nvidia/cuda_nvrtc/bin",
        Path(sys.prefix) / "Lib/site-packages/ctranslate2",
    ]
    for ruta in rutas:
        if ruta.is_dir():
            os.environ["PATH"] = str(ruta) + os.pathsep + os.environ.get("PATH", "")
            if hasattr(os, "add_dll_directory"):
                try:
                    _DLL_HANDLES.append(os.add_dll_directory(str(ruta)))
                except OSError:
                    pass
    log("Bibliotecas CUDA preparadas.")


def _timestamp_srt(seconds):
    ms = round(float(seconds) * 1000)
    hours, ms = divmod(ms, 3_600_000)
    minutes, ms = divmod(ms, 60_000)
    secs, ms = divmod(ms, 1000)
    return f"{hours:02}:{minutes:02}:{secs:02},{ms:03}"


def transcribir_video(video, output_dir, log_callback=print, model_size="small", language=None):
    """Transcribe el vídeo entero. Devuelve (segmentos, info)."""
    video = Path(video)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    if not video.is_file():
        raise FileNotFoundError(f"No existe el vídeo: {video}")

    _preparar_cuda(log_callback)
    log_callback(f"Cargando Faster-Whisper {model_size} en CUDA...")

    try:
        from faster_whisper import WhisperModel
    except Exception as exc:
        raise RuntimeError(
            "No se pudo importar Faster-Whisper. Comprueba que estás usando "
            "el Python del entorno .venv de ShortsAI. Detalle: " + str(exc)
        ) from exc

    try:
        model = WhisperModel(model_size, device="cuda", compute_type="float16")
        log_callback("Faster-Whisper está utilizando la GPU NVIDIA (CUDA).")
    except Exception as gpu_exc:
        log_callback(
            "No se pudo iniciar CUDA; se usará la CPU (int8). "
            "Si tienes una GPU NVIDIA, revisa los controladores y las bibliotecas CUDA. "
            f"Detalle CUDA: {gpu_exc}"
        )
        try:
            model = WhisperModel(model_size, device="cpu", compute_type="int8")
        except Exception as cpu_exc:
            raise RuntimeError(
                "No se pudo iniciar Faster-Whisper ni en GPU ni en CPU. "
                f"CUDA: {gpu_exc} | CPU: {cpu_exc}"
            ) from cpu_exc

    def run(vad_filter):
        kwargs = dict(
            word_timestamps=True,
            vad_filter=vad_filter,
            beam_size=5,
            condition_on_previous_text=False,
        )
        if language:
            kwargs["language"] = language
        log_callback("Transcribiendo vídeo completo" + (" con VAD..." if vad_filter else " sin VAD..."))
        segments_iter, info = model.transcribe(str(video), **kwargs)
        # Importante: consumir el generador entero antes de cerrar el modelo.
        segments = list(segments_iter)
        return segments, info

    segments, info = run(True)
    word_count = sum(len(s.words or []) for s in segments)

    # Un solo segmento no implica necesariamente un error: pero cero palabras
    # o una cobertura anormalmente pequeña sí justifica el segundo intento.
    if not segments or word_count < 2:
        log_callback("La primera pasada produjo muy pocas palabras. Reintentando sin VAD...")
        segments, info = run(False)
        word_count = sum(len(s.words or []) for s in segments)

    if not segments or word_count == 0:
        raise RuntimeError(
            "Whisper no ha podido reconocer voz en el vídeo. "
            "Comprueba que tenga audio hablado y que el idioma sea correcto."
        )

    data, srt_lines, txt_lines = [], [], []
    for index, segment in enumerate(segments, 1):
        words = []
        for word in (segment.words or []):
            words.append({
                "word": str(word.word),
                "start": float(word.start),
                "end": float(word.end),
                "probability": float(word.probability),
            })
        data.append({
            "start": float(segment.start),
            "end": float(segment.end),
            "text": str(segment.text),
            "words": words,
        })
        srt_lines.append(
            f"{index}\n{_timestamp_srt(segment.start)} --> "
            f"{_timestamp_srt(segment.end)}\n{segment.text.strip()}\n"
        )
        txt_lines.append(f"[{segment.start:.2f}s] {segment.text.strip()}")
        if index % 25 == 0:
            log_callback(f"Segmentos transcritos: {index} | palabras: {word_count}")

    (output_dir / "transcripcion.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output_dir / "transcripcion.srt").write_text(
        "\n".join(srt_lines), encoding="utf-8-sig"
    )
    (output_dir / "transcripcion.txt").write_text(
        "\n".join(txt_lines), encoding="utf-8"
    )

    log_callback(
        f"Transcripción terminada: {len(data)} segmentos, {word_count} palabras. "
        f"Idioma detectado: {info.language}. Duración: {info.duration:.1f} s."
    )
    del model
    return data, info


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Transcribe un vídeo completo con Faster-Whisper")
    parser.add_argument("video", nargs="?", help="Ruta del vídeo de entrada")
    parser.add_argument("--salida", default=None, help="Carpeta donde guardar los archivos")
    parser.add_argument("--modelo", default="small", help="Modelo Whisper: tiny, base, small, medium, large-v3")
    parser.add_argument("--idioma", default=None, help="Código de idioma; por defecto detección automática")
    args = parser.parse_args()

    if not args.video:
        from tkinter import Tk, filedialog
        root = Tk()
        root.withdraw()
        selected = filedialog.askopenfilename(
            title="Seleccionar vídeo para transcribir",
            filetypes=[("Vídeos", "*.mp4 *.mkv *.mov *.avi *.webm"), ("Todos", "*.*")],
        )
        root.destroy()
        if not selected:
            print("No se seleccionó ningún vídeo.")
            return
        args.video = selected

    video = Path(args.video)
    output = Path(args.salida) if args.salida else video.parent / f"{video.stem}_transcripcion"
    transcribir_video(video, output, print, args.modelo, args.idioma)
    print(f"Archivos guardados en: {output}")


if __name__ == "__main__":
    main()