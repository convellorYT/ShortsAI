# -*- coding: utf-8 -*-
"""ShortsAI Desktop: clips automáticos para gameplays, vlogs y vídeo general."""

import os
import json
import base64
import hashlib
import math
import tempfile
import traceback
import zipfile
import queue
import shutil
import subprocess
import threading
import time
import re
import unicodedata
import sys
import urllib.request
import webbrowser
from pathlib import Path
from datetime import datetime
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from shortsai_icon import create_tk_icon
from montaje_clips import ordenar_clips, montar_clips

from transcribir import transcribir_video
from analisis_multimodal import analizar_senales, puntuacion_ventana
from subtitle_editor import open_editor, load_settings
from edicion_horizontal import detectar_silencios, intervalos_conservados, renderizar_intervalos, recortar_a_duracion, formatear_tiempo, exportar_srt
from windows_updater import cleanup_update_backups

APP_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
# Los resultados de la versión portable se guardan en una ruta corta y escribible.
if os.name == "nt" and getattr(sys, "frozen", False):
    USER_DATA_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "ShortsAI"
else:
    USER_DATA_DIR = APP_DIR
RESULTS_DIR = USER_DATA_DIR / "resultados"
OUTPUT_DIR_CONFIG = USER_DATA_DIR / "config_salida.json"


def load_output_directory(config_path=None):
    """Devuelve la carpeta configurada o la carpeta de resultados predeterminada."""
    config_path = Path(config_path) if config_path else OUTPUT_DIR_CONFIG
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
        value = data.get("output_dir") if isinstance(data, dict) else None
        return Path(value).expanduser() if value else RESULTS_DIR
    except (OSError, ValueError, TypeError, AttributeError):
        return RESULTS_DIR


def save_output_directory(directory, config_path=None):
    """Guarda de forma atómica una carpeta de salida y la crea si hace falta."""
    selected = Path(directory).expanduser().resolve()
    selected.mkdir(parents=True, exist_ok=True)
    config_path = Path(config_path) if config_path else OUTPUT_DIR_CONFIG
    config_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = config_path.with_name(config_path.name + ".tmp")
    try:
        temporary.write_text(json.dumps({"output_dir": str(selected)}, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, config_path)
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
    return selected


FPS = 60
OUTPUT_W, OUTPUT_H = 1080, 1920

# Recorte de la grabación de gameplay 2560x1440 usada anteriormente.
# La cámara está en la parte superior izquierda y el gameplay a su derecha.
CAM_X, CAM_Y, CAM_W, CAM_H = 0, 560, 640, 370
GAME_X, GAME_Y, GAME_W, GAME_H = 680, 0, 1200, 1440

PROFILE_KEYWORDS = {
    "Automático": [
        "increíble", "brutal", "madre mía", "no puede ser", "joder",
        "hostia", "ostia", "espera", "cuidado", "mira", "imposible",
        "por fin", "qué locura", "no me lo creo", "jajaja", "risas",
        "sorpresa", "épico", "fallo", "error", "susto"
    ],
    "Gameplay": [
        "enemigo", "matar", "muerto", "ganar", "perder", "partida",
        "jefe", "boss", "arma", "disparo", "coche", "carrera", "derrape",
        "minecraft", "diamante", "nether", "creeper", "gta", "policía",
        "forza", "fortnite", "victoria", "top", "construir", "craftear",
        "jajaja", "hostia", "joder", "no puede ser", "madre mía"
    ],
    "Vlog": [
        "mirad", "mira", "estamos", "hoy", "ayer", "increíble", "sitio",
        "lugar", "experiencia", "viaje", "comida", "probando", "vamos",
        "recomiendo", "jajaja", "madre mía", "no me lo creo", "brutal"
    ],
    "General": [
        "increíble", "brutal", "madre mía", "no puede ser", "joder",
        "hostia", "espera", "cuidado", "mira", "imposible", "por fin",
        "jajaja", "risas", "sorpresa", "épico", "fallo", "error", "susto"
    ],
}


def log_safe(callback, text):
    callback(str(text))


def bundled_tool(name):
    executable = name + (".exe" if os.name == "nt" else "")
    bundled_dir = APP_DIR / "ffmpeg"
    if bundled_dir.is_dir():
        # También permite que módulos auxiliares que llaman a "ffmpeg" por PATH
        # encuentren el binario portable incluido en el paquete.
        os.environ["PATH"] = str(bundled_dir) + os.pathsep + os.environ.get("PATH", "")
    candidates = [bundled_dir / executable, APP_DIR / executable]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    found = shutil.which(name)
    if found:
        return found
    raise RuntimeError(
        f"No encuentro {executable}. La distribución de ShortsAI debería incluir FFmpeg "
        "o debes instalar FFmpeg y añadirlo al PATH de Windows."
    )


def ffmpeg_path():
    return bundled_tool("ffmpeg")


def ffprobe_path():
    return bundled_tool("ffprobe")


def probe_video(video):
    ffprobe = ffprobe_path()
    cmd = [ffprobe, "-hide_banner", "-v", "error", "-show_entries",
           "format=duration:stream=codec_type,width,height", "-of", "json", str(video)]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=60, cwd=str(APP_DIR))
    except Exception as exc:
        raise RuntimeError(f"No se pudo ejecutar FFprobe ({ffprobe}): {type(exc).__name__}: {exc}") from exc
    try:
        if result.returncode == 0 and result.stdout.strip():
            data = json.loads(result.stdout)
            duration = float(data.get("format", {}).get("duration", 0))
            video_stream = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
            width, height = int(video_stream.get("width", 0)), int(video_stream.get("height", 0))
            if duration > 0 and width > 0 and height > 0:
                return duration, width, height
    except (ValueError, TypeError, json.JSONDecodeError, AttributeError):
        pass

    # Respaldo: algunas compilaciones de FFprobe pueden fallar silenciosamente
    # con ciertos MP4 multipista. FFmpeg también informa duración y resolución.
    ffmpeg = ffmpeg_path()
    fallback = subprocess.run(
        [ffmpeg, "-hide_banner", "-i", str(video)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
        cwd=str(APP_DIR)
    )
    import re
    details = fallback.stderr or fallback.stdout or "(FFmpeg tampoco devolvió detalles)"
    duration_match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", details)
    video_match = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", details)
    if duration_match and video_match:
        hours, minutes, seconds = duration_match.groups()
        duration = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
        width, height = int(video_match.group(1)), int(video_match.group(2))
        if duration > 0 and width > 0 and height > 0:
            return duration, width, height
    raise RuntimeError(
        f"FFprobe falló (código {result.returncode}) y FFmpeg no pudo identificar el vídeo. "
        f"FFprobe: {(result.stderr or result.stdout or 'sin detalles')[-700:]} "
        f"FFmpeg: {details[-1000:]}"
    )


def run_command(command, log_callback):
    process = subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1
    )
    for line in process.stdout:
        line = line.strip()
        if line:
            log_callback(line)
    code = process.wait()
    if code != 0:
        raise RuntimeError(f"El proceso terminó con código {code}. Revisa el registro para ver el detalle.")


def flatten_words(transcript):
    words = []
    for segment in transcript:
        for item in segment.get("words", []) or []:
            text = str(item.get("word", "")).strip()
            try:
                start, end = float(item["start"]), float(item["end"])
            except (KeyError, TypeError, ValueError):
                continue
            if text and end >= start:
                words.append({"word": text, "start": start, "end": end,
                              "probability": float(item.get("probability", 1.0) or 0.0)})
    words.sort(key=lambda x: (x["start"], x["end"]))
    return words


def score_window(words, start, end, profile):
    selected = [w for w in words if w["end"] > start and w["start"] < end]
    if len(selected) < 8:
        return None
    text = " ".join(w["word"] for w in selected)
    duration = max(0.1, end - start)
    count = len(selected)
    density = count / duration

    def normalizar(token):
        token = unicodedata.normalize("NFKD", token.casefold())
        return "".join(ch for ch in token if not unicodedata.combining(ch)).strip(".,!?¿¡:;\"'()[]{}…")

    tokens = [normalizar(w["word"]) for w in selected]
    stopwords = {
        "a", "al", "de", "del", "el", "la", "las", "lo", "los", "un", "una", "unos", "unas",
        "y", "o", "pero", "que", "como", "por", "para", "con", "sin", "en",
        "es", "son", "ser", "estar", "estoy", "esta", "estan", "era", "fue", "me", "te", "se",
        "mi", "tu", "su", "yo", "ella", "nos", "no", "si", "ya", "muy", "mas",
        "pues", "eh", "este", "esto", "vale", "bueno", "mmm", "ah"
    }
    content = [token for token in tokens if len(token) > 2 and token not in stopwords]
    if len(content) < 4:
        return None
    # Exige voz repartida en varios segundos: unos pocos términos dentro de una
    # ventana larga no justifican presentar el tramo como un momento interesante.
    active_seconds = {int(w["start"]) for w in selected}
    if len(active_seconds) < max(3, int(math.ceil(duration * 0.18))):
        return None
    unique_ratio = len(set(content)) / max(1, len(content))
    # Da más peso a lo que se dice que al mero hecho de hablar deprisa.
    score = min(len(content) * 0.72, 14.0)
    score += min(density * 1.0, 3.0)
    score += unique_ratio * 5.0
    keywords = PROFILE_KEYWORDS.get(profile, PROFILE_KEYWORDS["General"])
    padded = " " + " ".join(tokens) + " "
    matched_cues = sum(1 for keyword in keywords if " " + normalizar(keyword) + " " in padded)
    score += min(matched_cues * 1.8, 5.4)
    score += min(sum(w["word"].count("!") for w in selected) * 1.0, 3.0)
    score += min(sum(w["word"].count("?") for w in selected) * 0.7, 2.1)
    score += min(sum(1 for w in selected if w["word"].isupper() and len(w["word"]) > 2) * 0.5, 2.0)
    if any(token in ("jajaja", "jeje", "risas") for token in tokens):
        score += 3.0
    # Premia el cierre de una frase y penaliza la repetición excesiva.
    if selected[-1]["word"].rstrip().endswith((".", "!", "?", "…")):
        score += 1.8
    score -= max(0.0, 0.55 - unique_ratio) * 8.0
    if density < 0.12:
        score -= 5.0
    return {"start": round(start, 3), "end": round(end, 3),
            "duration": round(duration, 3), "score": round(score, 3),
            "text": text, "word_count": count, "content_word_count": len(content)}


def select_clips(transcript, video_duration, profile, duration_mode, clip_count, log_callback, senales=None):
    words = flatten_words(transcript)
    if len(words) < 3:
        raise RuntimeError(
            "Whisper no reconoció voz suficiente para encontrar momentos. "
            "ShortsAI no generará clips basándose solo en ruido o movimiento. "
            "Comprueba la pista de micrófono y el idioma del vídeo."
        )
    if duration_mode == "15–30 s":
        min_len, max_len, preferred = 15.0, 30.0, 24.0
    elif duration_mode == "30–60 s":
        min_len, max_len, preferred = 30.0, 60.0, 40.0
    else:
        min_len, max_len, preferred = 20.0, 45.0, 32.0
    if video_duration < min_len:
        raise RuntimeError(f"El vídeo dura {video_duration:.1f} s y es más corto que el mínimo elegido ({min_len:.0f} s).")

    # Ventanas deslizantes independientes de los límites de segmentos Whisper.
    window_len = min(preferred, max_len, video_duration)
    step = 5.0 if video_duration > 180 else 2.5
    last_start = max(0.0, video_duration - window_len)
    starts = []
    cursor = 0.0
    while cursor <= last_start:
        starts.append(cursor)
        cursor += step
    if not starts or starts[-1] < last_start:
        starts.append(last_start)

    log_callback(f"Analizando {len(starts)} ventanas sobre {video_duration / 60:.1f} minutos de vídeo...")
    candidates = []
    for index, start in enumerate(starts, 1):
        end = min(video_duration, start + window_len)
        candidate = score_window(words, start, end, profile)
        if candidate:
            # Leve preferencia por duración cercana a la duración objetivo.
            candidate["score"] = round(candidate["score"] - abs((end-start)-preferred) * 0.08, 3)
            visual_score, audio_score = puntuacion_ventana(senales, start, end, profile)
            if profile == "Gameplay":
                candidate["score"] += visual_score * 5.0 + audio_score * 3.0
            elif profile == "Vlog":
                candidate["score"] += visual_score * 3.0 + audio_score * 5.0
            else:
                candidate["score"] += visual_score * 4.0 + audio_score * 4.0
            candidate["visual_activity"] = round(visual_score, 3)
            candidate["audio_activity"] = round(audio_score, 3)
            # La actividad solo confirma texto con contenido; no inventa clips por un pico suelto.
            if candidate["word_count"] >= 3 and candidate.get("content_word_count", 0) < 2:
                candidate["score"] -= 8.0
            candidates.append(candidate)
        if index % 100 == 0:
            log_callback(f"Ventanas analizadas: {index}/{len(starts)}")

    candidates.sort(key=lambda c: c["score"], reverse=True)
    chosen = []
    for candidate in candidates:
        # Evita clips repetidos o muy solapados.
        if any(candidate["start"] < old["end"] + 5 and candidate["end"] > old["start"] - 5 for old in chosen):
            continue
        current_words = {word for word in re.findall(r"[\wáéíóúñ]+", candidate.get("text", "").casefold()) if len(word) > 3}
        duplicate_topic = False
        for old in chosen:
            old_words = {word for word in re.findall(r"[\wáéíóúñ]+", old.get("text", "").casefold()) if len(word) > 3}
            if current_words and old_words and len(current_words & old_words) / len(current_words | old_words) >= 0.62:
                duplicate_topic = True
                break
        if duplicate_topic:
            continue
        chosen.append(candidate)
        if clip_count != "Todos los buenos" and len(chosen) >= int(clip_count):
            break
    chosen.sort(key=lambda c: c["start"])
    if not chosen:
        raise RuntimeError("No he encontrado momentos con suficiente voz y contenido. Revisa la pista de micrófono o prueba otro vídeo.")
    if clip_count != "Todos los buenos" and len(chosen) < int(clip_count):
        log_callback(f"Solo he encontrado {len(chosen)} momentos con suficiente voz; se omiten ventanas silenciosas.")
    log_callback(f"Momentos seleccionados: {len(chosen)}")
    return chosen


def check_local_ai(model_name="qwen2.5vl:7b"):
    """Comprueba que Ollama está activo y que el modelo local está instalado."""
    request = urllib.request.Request("http://127.0.0.1:11434/api/tags")
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            data = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise RuntimeError(
            "No está disponible Ollama. Instala Ollama para Windows, ábrelo y descarga "
            "el modelo con «ollama pull qwen2.5vl:7b». ShortsAI usa el modelo local "
            "en la RTX; no envía el vídeo a Internet."
        ) from exc
    installed = {item.get("name", "") for item in data.get("models", [])}
    if model_name not in installed:
        raise RuntimeError(
            f"Falta el modelo local {model_name}. Abre Ollama y ejecuta "
            f"«ollama pull {model_name}» (descarga aproximada de 6 GB)."
        )


def _candidate_frame(video, second):
    """Extrae un fotograma pequeño para dar contexto visual al modelo local."""
    command = [
        ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, second):.3f}",
        "-i", str(video), "-frames:v", "1", "-vf",
        "scale=512:288:force_original_aspect_ratio=decrease",
        "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1"
    ]
    try:
        result = subprocess.run(command, capture_output=True, timeout=30)
        if result.returncode == 0 and result.stdout:
            return base64.b64encode(result.stdout).decode("ascii")
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def rank_candidates_with_local_ai(candidates, video, output_count, log_callback, model_name="qwen2.5vl:7b"):
    """Pide a Ollama que evalúe contexto narrativo y visual de candidatos."""
    check_local_ai(model_name)
    ranked = []
    batch_size = 2
    for offset in range(0, len(candidates), batch_size):
        batch = candidates[offset:offset + batch_size]
        messages = [{
            "role": "system",
            "content": (
                "Eres editor de vídeo y debes detectar momentos que merezcan un clip. "
                "Puntúa cada candidato de 0 a 10 por interés real y contexto completo. "
                "Premia una reacción, giro, logro, error llamativo, broma o explicación "
                "útil que se entienda por sí sola. Penaliza charla rutinaria, relleno, "
                "inventario, desplazamientos, pantallas quietas y frases sin desenlace. "
                "No confundas hablar mucho, moverse o una palabra llamativa con un buen momento. "
                "Usa el texto y los fotogramas; no inventes sucesos que no aparezcan."
            )
        }]
        for local_index, item in enumerate(batch, 1):
            global_index = offset + local_index
            midpoint = (float(item["start"]) + float(item["end"])) / 2
            image_data = _candidate_frame(video, midpoint)
            message = {
                "role": "user",
                "content": (
                    f"Candidato {global_index}. Tiempo {item['start']:.1f} a {item['end']:.1f} s. "
                    f"Transcripción: {item.get('text', '')[:1200]}"
                )
            }
            if image_data:
                message["images"] = [image_data]
            messages.append(message)
        ids = list(range(offset + 1, offset + len(batch) + 1))
        messages.append({
            "role": "user",
            "content": (
                "Evalúa los candidatos numerados " + ", ".join(map(str, ids)) +
                ". Devuelve únicamente JSON con esta forma: "
                '{"items":[{"id":1,"score":0,"reason":"motivo breve"}]}. '
                "Incluye cada id una sola vez y usa score entero de 0 a 10."
            )
        })
        payload = json.dumps({
            "model": model_name, "messages": messages, "stream": False,
            "format": "json", "options": {"temperature": 0.1}
        }).encode("utf-8")
        request = urllib.request.Request(
            "http://127.0.0.1:11434/api/chat", data=payload,
            headers={"Content-Type": "application/json"}, method="POST"
        )
        log_callback(f"IA local: evaluando candidatos {offset + 1}–{offset + len(batch)} de {len(candidates)}...")
        try:
            with urllib.request.urlopen(request, timeout=900) as response:
                result = json.loads(response.read().decode("utf-8"))
            answer = json.loads(result.get("message", {}).get("content", "{}"))
        except urllib.error.HTTPError as exc:
            try:
                detail = exc.read().decode("utf-8", errors="replace").strip()
            except Exception:
                detail = ""
            message = f"Ollama respondió HTTP {exc.code} ({exc.reason})."
            if detail:
                message += f" Detalle: {detail[:2000]}"
            raise RuntimeError(f"Ollama no pudo evaluar los candidatos: {message}") from exc
        except Exception as exc:
            raise RuntimeError(f"Ollama no pudo evaluar los candidatos ({type(exc).__name__}): {exc}") from exc
        for item in answer.get("items", []):
            try:
                index = int(item["id"]) - 1
                score = max(0, min(10, int(item["score"])))
                if offset <= index < offset + len(batch):
                    candidate = dict(candidates[index])
                    candidate["heuristic_score"] = candidate.get("score", 0)
                    candidate["ai_score"] = score
                    candidate["score"] = score
                    candidate["ai_reason"] = str(item.get("reason", ""))[:300]
                    ranked.append(candidate)
            except (KeyError, TypeError, ValueError):
                continue
    ranked.sort(key=lambda item: item.get("ai_score", 0), reverse=True)
    threshold = 7
    ranked = [item for item in ranked if item.get("ai_score", 0) >= threshold]
    if output_count != "Todos los buenos":
        ranked = ranked[:int(output_count)]
    for item in ranked:
        log_callback(
            f"IA local puntuación {item['ai_score']}/10: "
            f"{item.get('ai_reason', '')} | {item.get('text', '')[:180]}"
        )
    if not ranked:
        raise RuntimeError(
            "La IA local no encontró momentos suficientemente interesantes "
            "(puntuación mínima 7/10). No se crearán clips de relleno."
        )
    log_callback(f"IA local seleccionó {len(ranked)} momentos con puntuación mínima 7/10.")
    return ranked


def ass_time(seconds):
    seconds = max(0.0, float(seconds))
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    return f"{hours}:{minutes:02}:{seconds % 60:05.2f}"


def ass_escape(text):
    return str(text).replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}")


def ass_color(hex_color):
    value = str(hex_color).lstrip("#")
    if len(value) != 6:
        return "&H00FFFFFF&"
    red, green, blue = value[0:2], value[2:4], value[4:6]
    return f"&H00{blue}{green}{red}".upper()


def make_ass(words, ass_path, vertical_layout=True, style=None):
    style = {**load_settings(), **(style or {})}
    # Grupos cortos de hasta 8 palabras; cada evento resalta la palabra activa.
    groups, current = [], []
    for word in words:
        current.append(word)
        if len(current) >= 8 or word["word"].endswith((".", "!", "?", "…")):
            groups.append(current)
            current = []
    if current:
        groups.append(current)

    play_x, play_y = (1080, 1920) if vertical_layout else (1920, 1080)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {play_x}
PlayResY: {play_y}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{style.get("font", "Arial")},{int(style.get("size", 68))},{ass_color(style.get("text_color", "#FFFFFF"))},{ass_color(style.get("highlight_color", "#FFFF00"))},{ass_color(style.get("outline_color", "#000000"))},&H80000000,{-1 if style.get("bold", True) else 0},0,0,0,100,100,0,0,{3 if style.get("background") == "Caja translúcida" else 1},{int(style.get("outline", 5))},{int(style.get("shadow", 2))},5,55,55,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    animation = style.get("animation", "Palabra por palabra")
    positions = ({"Superior": 300, "Centro": 960, "Centro inferior": 1510, "Inferior": 1740} if vertical_layout else {"Superior": 140, "Centro": 540, "Centro inferior": 820, "Inferior": 970})
    y = positions.get(style.get("position", "Centro inferior"), 1510 if vertical_layout else 820)
    x = 540 if vertical_layout else 960
    text_color = ass_color(style.get("text_color", "#FFFFFF"))
    highlight_color = ass_color(style.get("highlight_color", "#FFFF00"))

    for group in groups:
        midpoint = (len(group) + 1) // 2
        line1 = [ass_escape(item["word"]) for item in group[:midpoint]]
        line2 = [ass_escape(item["word"]) for item in group[midpoint:]]
        phrase = " ".join(line1) + (r"\N" + " ".join(line2) if line2 else "")
        phrase = r"{\an5\pos(" + str(x) + "," + str(y) + r")}" + phrase

        if animation in ("Sin animación", "Frase completa"):
            start_time = group[0]["start"]
            end_time = max(group[-1]["end"], start_time + 0.1)
            events.append(f"Dialogue: 0,{ass_time(start_time)},{ass_time(end_time)},Default,,0,0,0,,{phrase}")
            continue

        for idx, active in enumerate(group):
            start_time = active["start"]
            end_time = group[idx + 1]["start"] if idx + 1 < len(group) else active["end"]
            end_time = max(end_time, start_time + 0.08)
            line1_tokens, line2_tokens = [], []
            for j, item in enumerate(group):
                token = ass_escape(item["word"])
                if j == idx:
                    token = (
                        r"{\c" + highlight_color + "&" + r"\fscx118\fscy118\t(0,90,\fscx100\fscy100)}"
                        + token + r"{\c" + text_color + "&" + r"\fscx100\fscy100}"
                    )
                (line1_tokens if j < midpoint else line2_tokens).append(token)
            caption = " ".join(line1_tokens)
            if line2_tokens:
                caption += r"\N" + " ".join(line2_tokens)
            caption = r"{\an5\pos(" + str(x) + "," + str(y) + r")}" + caption
            events.append(f"Dialogue: 0,{ass_time(start_time)},{ass_time(end_time)},Default,,0,0,0,,{caption}")

    ass_path.write_text(header + "\n".join(events), encoding="utf-8-sig")


def finalizar_video_horizontal(base_video, output_video, words, style, include_track, export_srt, ass_path, log):
    """Finaliza un MP4 compatible y guarda subtítulos en archivos laterales."""
    words = flatten_words(words)
    if words:
        if include_track:
            make_ass(words, ass_path, vertical_layout=False, style=style)
            log(f"Subtítulos ASS guardados junto al vídeo: {ass_path}")
        if export_srt:
            exportar_srt(words, output_video.with_suffix(".srt"))
            log(f"Subtítulos SRT exportados: {output_video.with_suffix('.srt')}")
        if include_track:
            # MP4 + H.264/AAC abre de forma más fiable en Premiere. ASS no es
            # una pista de subtítulos compatible con MP4; se entrega como sidecar.
            os.replace(base_video, output_video)
        return output_video
    if Path(base_video) != Path(output_video):
        os.replace(base_video, output_video)
    if export_srt:
        log("No hay palabras reconocidas; no se ha creado el SRT.")
    return output_video


def append_vertical_outro(output_path, outro_image, log_callback):
    """Añade fundido a negro y una imagen elegida por el usuario al final del Short."""
    outro_image = Path(outro_image).expanduser()
    if not outro_image.is_file():
        raise RuntimeError(f"No se encuentra la imagen de pantalla final: {outro_image}")
    duration, _, _ = probe_video(output_path)
    temporary = output_path.with_name(output_path.stem + "_outro_tmp.mp4")
    fade_start = max(0.0, duration - 0.7)
    command = [
        ffmpeg_path(), "-y", "-i", str(output_path),
        "-loop", "1", "-framerate", str(FPS), "-t", "3", "-i", str(outro_image),
        "-filter_complex",
        f"[0:v]fade=t=out:st={fade_start:.3f}:d=0.7,setsar=1,format=yuv420p[v0];"
        "[1:v]scale=1080:1920:force_original_aspect_ratio=decrease,"
        "pad=1080:1920:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p,"
        "trim=duration=3,setpts=PTS-STARTPTS[v1];"
        "[v0][v1]concat=n=2:v=1:a=0[v]",
        "-map", "[v]", "-map", "0:a?", "-af", "apad=pad_dur=3",
        "-t", f"{duration + 3.0:.3f}", "-r", str(FPS),
        "-c:v", "libx264", "-preset", "medium", "-crf", "19",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart", str(temporary)
    ]
    try:
        log_callback("Añadiendo fundido y pantalla final de YouTube...")
        run_command(command, log_callback)
        os.replace(temporary, output_path)
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def render_video(video, candidate, number, output_path, layout, subtitles, transcript, log_callback, subtitle_style=None, youtube_outro_image=None):
    start, end = candidate["start"], candidate["end"]
    duration = end - start
    ffmpeg = ffmpeg_path()

    if layout in ("Webcam arriba", "Webcam abajo"):
        # Este diseño usa el recorte de webcam/gameplay de la grabación habitual 2560x1440.
        camera = f"[0:v]split=2[camSrc][gameSrc];[camSrc]crop={CAM_W}:{CAM_H}:{CAM_X}:{CAM_Y},scale=1080:624[cam];[gameSrc]crop={GAME_W}:{GAME_H}:{GAME_X}:{GAME_Y},scale=1080:1296[game];"
        stack = "[cam][game]vstack=inputs=2[outv]" if layout == "Webcam arriba" else "[game][cam]vstack=inputs=2[outv]"
        vf = camera + stack
        command = [ffmpeg, "-y", "-ss", str(start), "-i", str(video), "-t", str(duration),
                   "-filter_complex", vf, "-map", "[outv]", "-map", "0:a?",
                   "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-r", str(FPS),
                   "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"]
    else:
        # Vlog/solo vídeo: adapta cualquier resolución a 9:16 rellenando el encuadre.
        vf = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,format=yuv420p"
        command = [ffmpeg, "-y", "-ss", str(start), "-i", str(video), "-t", str(duration),
                   "-vf", vf, "-map", "0:v:0", "-map", "0:a?",
                   "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-r", str(FPS),
                   "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"]

    if subtitles:
        words = [w for w in flatten_words(transcript) if w["end"] > start and w["start"] < end]
        if words:
            adjusted = [{**w, "start": max(w["start"], start)-start, "end": min(w["end"], end)-start} for w in words]
            ass_path = output_path.with_suffix(".ass")
            make_ass(adjusted, ass_path, style=subtitle_style)
            escaped = str(ass_path.resolve()).replace("\\", "/").replace(":", r"\:").replace("'", r"\'")
            if layout in ("Webcam arriba", "Webcam abajo"):
                # El filtro de subtítulos se aplica después del montaje vertical.
                if "-filter_complex" in command:
                    pos = command.index("-filter_complex") + 1
                    command[pos] += f";[outv]subtitles=filename='{escaped}'[finalv]"
                    command[command.index("-map") + 1] = "[finalv]"
            else:
                pos = command.index("-vf") + 1
                command[pos] += f",subtitles=filename='{escaped}'"

    command.append(str(output_path))
    log_callback(f"Renderizando Short {number}: {start:.1f}s–{end:.1f}s")
    run_command(command, log_callback)
    if youtube_outro_image:
        append_vertical_outro(output_path, youtube_outro_image, log_callback)


class ShortsAIApp:
    def __init__(self, root):
        self.root = root
        self.root.title("ShortsAI · Estudio de edición")
        self.root.geometry("1260x940")
        self.root.minsize(980, 700)
        self._configure_theme()
        self._app_icon = create_tk_icon(self.root)
        self.root.iconphoto(True, self._app_icon)
        self.events = queue.Queue()
        self.video_var = tk.StringVar()
        self.input_files = []
        self.multi_output_var = tk.StringVar(value="montage")
        self.input_files = []
        self.multi_output_var = tk.StringVar(value="montage")
        self.output_dir_var = tk.StringVar(value=str(load_output_directory()))
        self.local_ai_var = tk.BooleanVar(value=True)
        self.profile_var = tk.StringVar(value="Automático")
        self.layout_var = tk.StringVar(value="Webcam arriba")
        self.subtitle_var = tk.BooleanVar(value=True)
        self.youtube_outro_var = tk.BooleanVar(value=False)
        self.youtube_outro_image_var = tk.StringVar(value="")
        self.horizontal_srt_var = tk.BooleanVar(value=False)
        self.horizontal_fast_var = tk.BooleanVar(value=False)
        self.subtitle_style = load_settings()
        self.duration_var = tk.StringVar(value="20–45 s")
        self.count_var = tk.StringVar(value="5")
        self.mode_var = tk.StringVar(value="Shorts verticales")
        self.workflow_var = tk.StringVar(value="Shorts verticales")
        self.horizontal_mode_var = tk.StringVar(value="Mejores momentos horizontales")
        self.horizontal_choice_var = tk.StringVar(value="Automático")
        self.target_minutes_var = tk.StringVar(value="15")
        self.silence_db_var = tk.StringVar(value="-38")
        self.silence_min_var = tk.StringVar(value="1.2")
        self.silence_padding_var = tk.StringVar(value="0.35")
        self.status_var = tk.StringVar(value="Selecciona un vídeo para empezar.")
        self.last_results = None
        self.log_file = None
        self.log_lock = threading.Lock()
        self.progress_total = 0.0
        self.progress_started = None
        self._build_ui()
        self.root.after(100, self._poll)

    def log(self, message):
        line = str(message)
        # Extrae el timestamp de FFmpeg para estimar porcentaje y tiempo restante.
        match = re.search(r"\btime=(\d+):(\d+):(\d+(?:\.\d+)?)", line)
        if match and self.progress_total > 0 and self.progress_started is not None:
            hours, minutes, seconds = match.groups()
            current = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
            fraction = min(1.0, max(0.0, current / self.progress_total))
            elapsed = max(0.1, time.monotonic() - self.progress_started)
            remaining = elapsed * (1.0 - fraction) / max(fraction, 0.001)
            self.events.put(("progress", (fraction, remaining)))
        # Persistimos cada línea para que el progreso de FFmpeg no haga perder datos.
        log_path = self.log_file
        if log_path:
            try:
                with self.log_lock:
                    with Path(log_path).open("a", encoding="utf-8") as stream:
                        stream.write(line + "\n")
            except OSError:
                pass
        self.events.put(("log", line))

    def _configure_theme(self):
        """Tema del espacio de edición ShortsAI."""
        self.colors = {
            "canvas": "#0b1020",
            "sidebar": "#10172a",
            "surface": "#141d31",
            "surface_alt": "#1a2540",
            "field": "#0b1325",
            "text": "#f3f5ff",
            "muted": "#9ba8c4",
            "accent": "#8b74ff",
            "mint": "#4ee1b3",
            "border": "#28344f",
        }
        self.root.configure(background=self.colors["canvas"])
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        c = self.colors
        style.configure(".", font=("Segoe UI", 10))
        style.configure("TFrame", background=c["canvas"])
        style.configure("App.TFrame", background=c["canvas"])
        style.configure("TLabel", background=c["canvas"], foreground=c["text"])
        style.configure("Title.TLabel", background=c["canvas"], foreground=c["text"],
                        font=("Segoe UI Semibold", 25))
        style.configure("Subtitle.TLabel", background=c["canvas"], foreground=c["muted"],
                        font=("Segoe UI", 10))
        style.configure("Section.TLabel", background=c["canvas"], foreground=c["text"],
                        font=("Segoe UI Semibold", 11))
        style.configure("Eyebrow.TLabel", background=c["canvas"], foreground=c["mint"],
                        font=("Segoe UI Semibold", 9))
        style.configure("TLabelframe", background=c["surface"], foreground=c["text"],
                        bordercolor=c["border"], lightcolor=c["border"],
                        darkcolor=c["border"], padding=10)
        style.configure("TLabelframe.Label", background=c["surface"],
                        foreground=c["muted"], font=("Segoe UI Semibold", 9))
        style.configure("TButton", background=c["surface_alt"], foreground=c["text"],
                        bordercolor=c["border"], lightcolor=c["border"],
                        darkcolor=c["border"], padding=(12, 8),
                        font=("Segoe UI Semibold", 9))
        style.map("TButton", background=[("pressed", "#313d60"), ("active", "#263352")],
                  foreground=[("disabled", "#65718c")])
        style.configure("Accent.TButton", background=c["accent"], foreground="#ffffff",
                        bordercolor=c["accent"], lightcolor=c["accent"],
                        darkcolor=c["accent"], padding=(16, 11),
                        font=("Segoe UI Semibold", 10))
        style.map("Accent.TButton",
                  background=[("pressed", "#6f5be0"), ("active", "#9d8aff")])
        style.configure("Nav.TButton", background=c["sidebar"], foreground=c["muted"],
                        bordercolor=c["sidebar"], lightcolor=c["sidebar"],
                        darkcolor=c["sidebar"], padding=(14, 11),
                        anchor="w", font=("Segoe UI Semibold", 10))
        style.map("Nav.TButton",
                  background=[("active", "#1a2440"), ("pressed", "#232e4a")],
                  foreground=[("active", c["text"])])
        style.configure("NavSelected.TButton", background="#26234a", foreground="#ffffff",
                        bordercolor="#26234a", lightcolor="#26234a",
                        darkcolor="#26234a", padding=(14, 11),
                        anchor="w", font=("Segoe UI Semibold", 10))
        style.configure("TEntry", fieldbackground=c["field"], foreground=c["text"],
                        insertcolor=c["text"], bordercolor=c["border"],
                        lightcolor=c["border"], darkcolor=c["border"], padding=8)
        style.map("TEntry", fieldbackground=[("readonly", "#10192c")],
                  foreground=[("readonly", c["muted"])])
        for widget_style in ("TCheckbutton", "TRadiobutton"):
            style.configure(widget_style, background=c["surface"], foreground=c["text"],
                            focuscolor=c["surface"], padding=(3, 4))
            style.map(widget_style, background=[("active", c["surface"])],
                      foreground=[("disabled", "#65718c")])
        style.configure("Horizontal.TProgressbar", background=c["mint"],
                        troughcolor=c["field"], bordercolor=c["border"],
                        lightcolor=c["mint"], darkcolor=c["mint"], thickness=10)

    def _build_ui(self):
        shell = tk.Frame(self.root, bg=self.colors["canvas"])
        shell.pack(fill="both", expand=True)

        # Navegación fija, como en una estación de edición.
        self.sidebar = tk.Frame(shell, bg=self.colors["sidebar"], width=230)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)

        brand = tk.Frame(self.sidebar, bg=self.colors["sidebar"])
        brand.pack(fill="x", padx=18, pady=(22, 30))
        tk.Label(brand, image=self._app_icon, bg=self.colors["sidebar"],
                 borderwidth=0).pack(side="left")
        wordmark = tk.Frame(brand, bg=self.colors["sidebar"])
        wordmark.pack(side="left", padx=(10, 0))
        tk.Label(wordmark, text="SHORTSAI", bg=self.colors["sidebar"],
                 fg="#f4f6ff", font=("Segoe UI Semibold", 14), anchor="w").pack(anchor="w")
        tk.Label(wordmark, text="VIDEO EDITOR", bg=self.colors["sidebar"],
                 fg="#8f9bb8", font=("Segoe UI Semibold", 8), anchor="w").pack(anchor="w", pady=(2, 0))

        tk.Label(self.sidebar, text="ESPACIO DE TRABAJO", bg=self.colors["sidebar"],
                 fg="#72809e", font=("Segoe UI Semibold", 8), anchor="w").pack(fill="x", padx=20, pady=(0, 7))
        self.nav_shorts = ttk.Button(
            self.sidebar, text="▣   Shorts verticales", style="NavSelected.TButton",
            command=lambda: self._select_workflow("Shorts verticales")
        )
        self.nav_shorts.pack(fill="x", padx=10, pady=2)
        self.nav_horizontal = ttk.Button(
            self.sidebar, text="▤   Vídeo horizontal", style="Nav.TButton",
            command=lambda: self._select_workflow("horizontal")
        )
        self.nav_horizontal.pack(fill="x", padx=10, pady=2)

        tk.Frame(self.sidebar, bg="#26314a", height=1).pack(fill="x", padx=16, pady=18)
        tk.Label(self.sidebar, text="PROYECTO", bg=self.colors["sidebar"],
                 fg="#72809e", font=("Segoe UI Semibold", 8), anchor="w").pack(fill="x", padx=20, pady=(0, 7))
        ttk.Button(self.sidebar, text="◷   Resultados recientes", style="Nav.TButton",
                   command=self.open_results).pack(fill="x", padx=10, pady=2)
        ttk.Button(self.sidebar, text="⚙   Carpeta de salida", style="Nav.TButton",
                   command=self.choose_output_dir).pack(fill="x", padx=10, pady=2)

        sidebar_bottom = tk.Frame(self.sidebar, bg=self.colors["sidebar"])
        sidebar_bottom.pack(side="bottom", fill="x", padx=18, pady=18)
        tk.Label(sidebar_bottom, text="LOCAL  ·  PRIVADO", bg=self.colors["sidebar"],
                 fg=self.colors["mint"], font=("Segoe UI Semibold", 8), anchor="w").pack(anchor="w")
        tk.Label(sidebar_bottom, text="El material se procesa en tu equipo.",
                 bg=self.colors["sidebar"], fg="#8995b0", font=("Segoe UI", 8),
                 anchor="w", wraplength=185, justify="left").pack(anchor="w", pady=(5, 0))

        workspace = ttk.Frame(shell, style="App.TFrame", padding=(22, 18, 22, 14))
        workspace.pack(side="left", fill="both", expand=True)

        toolbar = ttk.Frame(workspace, style="App.TFrame")
        toolbar.pack(fill="x", pady=(0, 14))
        toolbar_left = ttk.Frame(toolbar, style="App.TFrame")
        toolbar_left.pack(side="left", fill="x", expand=True)
        ttk.Label(toolbar_left, text="SHORTSAI  /  NUEVO PROYECTO",
                  style="Eyebrow.TLabel").pack(anchor="w")
        ttk.Label(toolbar_left, text="Estudio de edición",
                  style="Title.TLabel").pack(anchor="w", pady=(2, 0))
        toolbar_right = ttk.Frame(toolbar, style="App.TFrame")
        toolbar_right.pack(side="right", anchor="n")
        ttk.Button(toolbar_right, text="Abrir resultados",
                   command=self.open_results).pack(side="left", padx=(0, 8))
        self.update_button = ttk.Button(toolbar_right, text="Actualizar",
                                        command=self.check_updates)
        self.update_button.pack(side="left")

        # Zona principal dividida en biblioteca de medios y controles de montaje.
        editor = ttk.Frame(workspace, style="App.TFrame")
        editor.pack(fill="both", expand=True)

        media = ttk.LabelFrame(editor, text="BIBLIOTECA DE MEDIOS", padding=12)
        media.pack(side="left", fill="y", padx=(0, 10))
        media.configure(width=320)
        media.pack_propagate(False)
        ttk.Label(media, text="FUENTE", style="Eyebrow.TLabel").pack(anchor="w", pady=(2, 8))
        source_card = tk.Frame(media, bg="#0b1325", highlightthickness=1,
                               highlightbackground=self.colors["border"])
        source_card.pack(fill="x")
        source_icon = tk.Canvas(source_card, width=48, height=48, bg="#0b1325",
                                highlightthickness=0, bd=0)
        source_icon.pack(pady=(10, 3))
        source_icon.create_rectangle(9, 10, 39, 36, outline="#8b74ff", width=2)
        source_icon.create_polygon(20, 16, 20, 30, 31, 23, fill="#f3f5ff", outline="")
        ttk.Label(source_card, text="Material de entrada").pack(pady=(0, 2))
        ttk.Label(source_card, text="Añade uno o varios clips para analizarlos y montarlos.",
                  style="Subtitle.TLabel", wraplength=260,
                  justify="center").pack(padx=10, pady=(0, 9))
        ttk.Button(source_card, text="Añadir vídeos…",
                   command=self.choose_video, style="Accent.TButton").pack(fill="x", padx=12, pady=(0, 11))

        ttk.Label(media, text="CLIPS DEL PROYECTO", style="Eyebrow.TLabel").pack(anchor="w", pady=(13, 5))
        self.input_listbox = tk.Listbox(
            media, height=5, selectmode=tk.EXTENDED, activestyle="none",
            bg=self.colors["field"], fg=self.colors["text"],
            selectbackground="#3b376b", selectforeground="#ffffff",
            relief="flat", borderwidth=0, highlightthickness=1,
            highlightbackground=self.colors["border"],
            font=("Segoe UI", 9), exportselection=False
        )
        self.input_listbox.pack(fill="x")
        input_buttons = ttk.Frame(media)
        input_buttons.pack(fill="x", pady=(5, 0))
        ttk.Button(input_buttons, text="Quitar", command=self.remove_selected_inputs).pack(side="left")
        ttk.Button(input_buttons, text="Vaciar lista", command=self.clear_inputs).pack(side="right")
        ttk.Label(media, text="Con IA local activa, ShortsAI propondrá el orden.",
                  style="Subtitle.TLabel", wraplength=270).pack(anchor="w", pady=(6, 0))

        ttk.Label(media, text="DESTINO", style="Eyebrow.TLabel").pack(anchor="w", pady=(13, 6))
        ttk.Entry(media, textvariable=self.output_dir_var,
                  state="readonly").pack(fill="x")
        ttk.Button(media, text="Elegir carpeta…", command=self.choose_output_dir).pack(fill="x", pady=(6, 0))

        ai_panel = ttk.LabelFrame(media, text="ASISTENCIA LOCAL", padding=9)
        ai_panel.pack(fill="x", pady=(16, 0))
        ttk.Checkbutton(ai_panel, text="Selección con IA local",
                        variable=self.local_ai_var).pack(anchor="w")
        ttk.Label(ai_panel, text="Ollama + Qwen2.5-VL 7B",
                  style="Subtitle.TLabel").pack(anchor="w", padx=(22, 0), pady=(2, 5))
        ttk.Button(ai_panel, text="Instalar Ollama…",
                   command=lambda: webbrowser.open("https://ollama.com/download/windows")).pack(fill="x")

        edit = ttk.Frame(editor, style="App.TFrame")
        edit.pack(side="left", fill="both", expand=True)

        edit_header = ttk.Frame(edit, style="App.TFrame")
        edit_header.pack(fill="x", pady=(0, 8))
        ttk.Label(edit_header, text="FORMATO DE SALIDA", style="Eyebrow.TLabel").pack(side="left")
        ttk.Label(edit_header, text="Selecciona una estación de trabajo",
                  style="Subtitle.TLabel").pack(side="right")

        self.format_row = ttk.Frame(edit, style="App.TFrame")
        self.format_row.pack(fill="x", pady=(0, 10))
        vertical_card = ttk.LabelFrame(self.format_row, text="VERTICAL  ·  9:16", padding=10)
        vertical_card.pack(side="left", fill="both", expand=True, padx=(0, 5))
        ttk.Label(vertical_card, text="Shorts", font=("Segoe UI Semibold", 14)).pack(anchor="w")
        ttk.Label(vertical_card, text="Clips breves con encuadre y subtítulos.",
                  style="Subtitle.TLabel", wraplength=260).pack(anchor="w", pady=(3, 5))
        ttk.Radiobutton(vertical_card, text="Editar Shorts", variable=self.workflow_var,
                        value="Shorts verticales",
                        command=lambda: self._select_workflow("Shorts verticales")).pack(anchor="w")
        horizontal_card = ttk.LabelFrame(self.format_row, text="HORIZONTAL  ·  16:9", padding=10)
        horizontal_card.pack(side="left", fill="both", expand=True, padx=(5, 0))
        self.multi_output_panel = ttk.LabelFrame(edit, text="SI HAS AÑADIDO VARIOS CLIPS", padding=9)
        ttk.Radiobutton(
            self.multi_output_panel, text="Ordenarlos y unirlos en un vídeo horizontal",
            variable=self.multi_output_var, value="montage",
            command=self._update_multi_output_label
        ).pack(anchor="w")
        ttk.Radiobutton(
            self.multi_output_panel, text="Ordenarlos y generar Shorts independientes",
            variable=self.multi_output_var, value="shorts",
            command=self._update_multi_output_label
        ).pack(anchor="w")
        ttk.Label(horizontal_card, text="Vídeo principal",
                  font=("Segoe UI Semibold", 14)).pack(anchor="w")
        ttk.Label(horizontal_card, text="Limpia pausas o crea mejores momentos.",
                  style="Subtitle.TLabel", wraplength=280).pack(anchor="w", pady=(3, 5))
        ttk.Radiobutton(horizontal_card, text="Editar vídeo", variable=self.workflow_var,
                        value="horizontal",
                        command=lambda: self._select_workflow("horizontal")).pack(anchor="w")

        self.settings_title = ttk.Frame(edit, style="App.TFrame")
        self.settings_title.pack(fill="x", pady=(1, 6))
        ttk.Label(self.settings_title, text="CONTROLES DE EDICIÓN",
                  style="Eyebrow.TLabel").pack(side="left")
        self.options_host = ttk.Frame(edit, style="App.TFrame")
        self.options_host.pack(fill="both", expand=True)

        self.vertical_options = ttk.Frame(self.options_host, style="App.TFrame")
        profile_panel = ttk.LabelFrame(self.vertical_options, text="CONTENIDO Y ENCUADRE", padding=10)
        profile_panel.pack(fill="x", pady=(0, 7))
        p_row = ttk.Frame(profile_panel)
        p_row.pack(fill="x")
        ttk.Label(p_row, text="Perfil").pack(side="left", padx=(0, 7))
        ttk.Combobox(p_row, textvariable=self.profile_var, state="readonly",
                     values=("Automático", "Gameplay", "Vlog", "General"), width=15).pack(side="left")
        ttk.Label(p_row, text="Diseño").pack(side="left", padx=(12, 7))
        ttk.Combobox(p_row, textvariable=self.layout_var, state="readonly",
                     values=("Webcam arriba", "Webcam abajo", "Sin webcam"), width=17).pack(side="left")
        ttk.Label(profile_panel, text="La composición con webcam está pensada para capturas 2560×1440.",
                  style="Subtitle.TLabel").pack(anchor="w", pady=(6, 0))

        v_row = ttk.Frame(self.vertical_options, style="App.TFrame")
        v_row.pack(fill="x", pady=(0, 7))
        duration_panel = ttk.LabelFrame(v_row, text="DURACIÓN", padding=9)
        duration_panel.pack(side="left", fill="both", expand=True, padx=(0, 4))
        for value in ("15–30 s", "20–45 s", "30–60 s"):
            ttk.Radiobutton(duration_panel, text=value, variable=self.duration_var, value=value).pack(anchor="w")
        count_panel = ttk.LabelFrame(v_row, text="CANTIDAD", padding=9)
        count_panel.pack(side="left", fill="both", expand=True, padx=(4, 0))
        for value in ("3", "5", "10", "Todos los buenos"):
            ttk.Radiobutton(count_panel, text=value, variable=self.count_var, value=value).pack(anchor="w")

        v_subs = ttk.LabelFrame(self.vertical_options, text="SUBTÍTULOS", padding=9)
        v_subs.pack(fill="x")
        ttk.Checkbutton(v_subs, text="Añadir subtítulos", variable=self.subtitle_var).pack(side="left")
        ttk.Checkbutton(v_subs, text="Pantalla final personalizada", variable=self.youtube_outro_var).pack(side="left", padx=(12, 0))
        ttk.Button(v_subs, text="Elegir imagen…", command=self.choose_youtube_outro).pack(side="left", padx=(6, 0))
        ttk.Button(v_subs, text="Personalizar…", command=self.edit_subtitles).pack(side="right")

        self.horizontal_options = ttk.Frame(self.options_host, style="App.TFrame")
        h_mode = ttk.LabelFrame(self.horizontal_options, text="MODO DE MONTAJE", padding=9)
        h_mode.pack(fill="x", pady=(0, 7))
        ttk.Radiobutton(h_mode, text="Mejores momentos", variable=self.horizontal_mode_var,
                        value="Mejores momentos horizontales").pack(anchor="w")
        ttk.Radiobutton(h_mode, text="Limpiar silencios", variable=self.horizontal_mode_var,
                        value="Limpiar silencios del directo").pack(anchor="w")
        h_opts = ttk.LabelFrame(self.horizontal_options, text="CONFIGURACIÓN", padding=9)
        h_opts.pack(fill="x", pady=(0, 7))
        h_row = ttk.Frame(h_opts)
        h_row.pack(fill="x")
        ttk.Label(h_row, text="Selección").pack(side="left")
        ttk.Combobox(h_row, textvariable=self.horizontal_choice_var, state="readonly",
                     values=("Automático", "Elegir manualmente"), width=16).pack(side="left", padx=(6, 12))
        ttk.Label(h_row, text="Minutos").pack(side="left")
        ttk.Combobox(h_row, textvariable=self.target_minutes_var, state="readonly",
                     values=("5", "10", "15", "20", "30", "45", "60"), width=5).pack(side="left", padx=6)
        ttk.Checkbutton(h_opts, text="Render rápido NVENC P4",
                        variable=self.horizontal_fast_var).pack(anchor="w", pady=(6, 0))
        h_silence = ttk.LabelFrame(self.horizontal_options, text="LIMPIEZA DE SILENCIOS", padding=9)
        h_silence.pack(fill="x", pady=(0, 7))
        sil_row = ttk.Frame(h_silence)
        sil_row.pack(fill="x")
        for label, variable, padding in (
            ("Umbral dB", self.silence_db_var, (4, 10)),
            ("Mínimo s", self.silence_min_var, (4, 10)),
            ("Margen s", self.silence_padding_var, (4, 0)),
        ):
            ttk.Label(sil_row, text=label).pack(side="left")
            ttk.Entry(sil_row, textvariable=variable, width=6).pack(side="left", padx=padding)
        h_subs = ttk.LabelFrame(self.horizontal_options, text="SUBTÍTULOS", padding=9)
        h_subs.pack(fill="x")
        ttk.Checkbutton(h_subs, text="ASS", variable=self.subtitle_var).pack(side="left")
        ttk.Checkbutton(h_subs, text="SRT para Premiere",
                        variable=self.horizontal_srt_var).pack(side="left", padx=(12, 0))
        ttk.Button(h_subs, text="Personalizar…", command=self.edit_subtitles).pack(side="right")

        # Exportación y consola ocupan una franja fija inferior como en un NLE.
        footer = ttk.Frame(workspace, style="App.TFrame")
        footer.pack(fill="x", pady=(12, 0))
        self.progress = ttk.Progressbar(
            footer, mode="determinate", maximum=100,
            style="Horizontal.TProgressbar"
        )
        self.progress.pack(fill="x", pady=(0, 5))
        status_row = ttk.Frame(footer, style="App.TFrame")
        status_row.pack(fill="x")
        ttk.Label(status_row, textvariable=self.status_var,
                  style="Subtitle.TLabel").pack(side="left", fill="x", expand=True)
        self.generate_button = ttk.Button(
            status_row, text="EXPORTAR SHORTS", command=self.start,
            style="Accent.TButton"
        )
        self.generate_button.pack(side="right", padx=(10, 0))

        log_panel = ttk.LabelFrame(workspace, text="REGISTRO DE RENDER", padding=7)
        log_panel.pack(fill="x", pady=(8, 0))
        self.log_box = tk.Text(log_panel, height=5, wrap="word", state="disabled",
                               font=("Cascadia Mono", 9), bg=self.colors["field"],
                               fg="#cbd7e8", insertbackground=self.colors["text"],
                               selectbackground="#384869", relief="flat", padx=9, pady=6,
                               highlightthickness=1, highlightbackground=self.colors["border"])
        self.log_box.pack(fill="x")

        self._select_workflow(self.workflow_var.get())
        self._refresh_input_list()

    def _refresh_input_list(self):
        if not hasattr(self, "input_listbox"):
            return
        self.input_listbox.delete(0, tk.END)
        for path in self.input_files:
            self.input_listbox.insert(tk.END, Path(path).name)
        if len(self.input_files) > 1:
            self.format_row.pack_forget()
            self.multi_output_panel.pack(fill="x", pady=(0, 10), before=self.settings_title)
            self._update_multi_output_label()
        else:
            self.multi_output_panel.pack_forget()
            if not self.format_row.winfo_manager():
                self.format_row.pack(fill="x", pady=(0, 10), before=self.settings_title)
            self._select_workflow(self.workflow_var.get())

    def _update_multi_output_label(self):
        if len(self.input_files) > 1:
            label = ("MONTAR VÍDEO CON IA" if self.multi_output_var.get() == "montage"
                     else "GENERAR SHORTS CON IA")
            self.generate_button.configure(text=label)

    def remove_selected_inputs(self):
        selected = list(self.input_listbox.curselection())
        if not selected:
            return
        for index in reversed(selected):
            del self.input_files[index]
        self.video_var.set(str(self.input_files[0]) if self.input_files else "")
        self._refresh_input_list()

    def clear_inputs(self):
        self.input_files.clear()
        self.video_var.set("")
        self._refresh_input_list()

    def _select_workflow(self, workflow):
        self.workflow_var.set(workflow)
        self.vertical_options.pack_forget()
        self.horizontal_options.pack_forget()
        if workflow == "horizontal":
            self.horizontal_options.pack(fill="x", expand=True)
            self.generate_button.configure(text="EXPORTAR VÍDEO HORIZONTAL")
            self.nav_horizontal.configure(style="NavSelected.TButton")
            self.nav_shorts.configure(style="Nav.TButton")
        else:
            self.vertical_options.pack(fill="x", expand=True)
            self.generate_button.configure(text="EXPORTAR SHORTS")
            self.nav_shorts.configure(style="NavSelected.TButton")
            self.nav_horizontal.configure(style="Nav.TButton")

    def edit_subtitles(self):
        updated = open_editor(self.root, self.subtitle_style)
        if updated:
            self.subtitle_style = updated
            self.log("Estilo de subtítulos guardado.")

    def check_updates(self):
        if getattr(sys, "frozen", False):
            self.update_button.config(state="disabled")
            self.status_var.set("Comprobando actualizaciones...")
            threading.Thread(target=self._check_exe_update, daemon=True).start()
            return

        updater = APP_DIR / "shortsai_updater.py"
        if not updater.exists():
            try:
                url = "https://raw.githubusercontent.com/convellorYT/ShortsAI/main/shortsai_updater.py"
                request = urllib.request.Request(url, headers={"User-Agent": "ShortsAI/UpdaterBootstrap"})
                with urllib.request.urlopen(request, timeout=30) as response:
                    payload = response.read()
                if len(payload) > 2000000:
                    raise RuntimeError("El archivo del actualizador supera el tamaño permitido.")
                updater.write_bytes(payload)
            except Exception as exc:
                messagebox.showerror("Actualizador", "No se pudo descargar el actualizador: " + str(exc))
                return
        python = APP_DIR / ".venv" / "Scripts" / "pythonw.exe"
        if not python.exists():
            python = Path(sys.executable)
        try:
            subprocess.Popen([str(python), str(updater)], cwd=str(APP_DIR))
            self.root.destroy()
        except Exception as exc:
            messagebox.showerror("Actualizador", str(exc))

    @staticmethod
    def _version_tuple(value):
        try:
            return tuple(int(part) for part in str(value).lstrip("v").split("."))
        except Exception:
            return (0,)

    def _check_exe_update(self):
        temp_root = None
        try:
            api = "https://api.github.com/repos/convellorYT/ShortsAI/releases/latest"
            request = urllib.request.Request(api, headers={"User-Agent": "ShortsAI-Updater/1.0", "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(request, timeout=30) as response:
                release = json.loads(response.read().decode("utf-8"))
            remote_version = str(release.get("tag_name", "")).lstrip("v")
            if not remote_version:
                raise RuntimeError("GitHub no ha devuelto una versión válida.")
            version_file = APP_DIR / "version.json"
            try:
                local_version = json.loads(version_file.read_text(encoding="utf-8")).get("version", "0.1.0")
            except Exception:
                local_version = "0.1.0"
            if self._version_tuple(remote_version) <= self._version_tuple(local_version):
                self.root.after(0, lambda: self._update_finished("Ya tienes la última versión (" + local_version + ")."))
                return

            assets = {item.get("name"): item for item in release.get("assets", [])}
            zip_asset = assets.get("ShortsAI-Windows-x64.zip")
            hash_asset = assets.get("ShortsAI-Windows-x64.zip.sha256")
            if not zip_asset or not hash_asset:
                raise RuntimeError("La publicación no incluye el paquete y su checksum de seguridad.")

            temp_root = Path(tempfile.mkdtemp(prefix="ShortsAI_update_"))
            zip_path = temp_root / "ShortsAI-Windows-x64.zip"
            for asset, destination in ((zip_asset, zip_path), (hash_asset, temp_root / "package.sha256")):
                req = urllib.request.Request(asset["browser_download_url"], headers={"User-Agent": "ShortsAI-Updater/1.0", "Accept": "application/octet-stream"})
                with urllib.request.urlopen(req, timeout=180) as response:
                    payload = response.read()
                if len(payload) > (2 * 1024 * 1024 * 1024):
                    raise RuntimeError("El paquete supera el tamaño máximo permitido.")
                destination.write_bytes(payload)

            expected_hash = (temp_root / "package.sha256").read_text(encoding="utf-8").strip().split()[0].lower()
            digest = hashlib.sha256()
            with zip_path.open("rb") as package_file:
                for chunk in iter(lambda: package_file.read(1024 * 1024), b""):
                    digest.update(chunk)
            actual_hash = digest.hexdigest()
            if len(expected_hash) != 64 or actual_hash != expected_hash:
                raise RuntimeError("La verificación SHA-256 ha fallado. No se instalará el paquete.")

            stage = temp_root / "package"
            stage.mkdir()
            with zipfile.ZipFile(zip_path) as archive:
                for member in archive.infolist():
                    destination = (stage / member.filename).resolve()
                    if stage.resolve() not in destination.parents and destination != stage.resolve():
                        raise RuntimeError("El ZIP contiene una ruta no permitida.")
                archive.extractall(stage)
            if not (stage / "ShortsAI.exe").is_file() or not (stage / "_internal").is_dir():
                raise RuntimeError("El ZIP descargado no tiene la estructura esperada.")
            staged_helper = stage / "ShortsAIUpdater.exe"
            if not staged_helper.is_file():
                raise RuntimeError("El ZIP no incluye el actualizador compatible.")

            command = [
                str(staged_helper), "--pid", str(os.getpid()),
                "--target", str(APP_DIR), "--stage", str(stage),
                "--preserve", "resultados;backups;config_subtitulos.json;modelos;cuda-libs"
            ]
            subprocess.Popen(command, cwd=str(stage), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.root.after(0, self._begin_update_restart)
        except Exception as exc:
            if temp_root is not None:
                shutil.rmtree(temp_root, ignore_errors=True)
            message = str(exc)
            self.root.after(0, lambda msg=message: self._update_failed(msg))

    def _update_finished(self, message):
        self.update_button.config(state="normal")
        self.status_var.set(message)
        messagebox.showinfo("Actualizaciones de ShortsAI", message)

    def _update_failed(self, message):
        self.update_button.config(state="normal")
        self.status_var.set("No se pudo actualizar ShortsAI.")
        messagebox.showerror("Actualizador", message)

    def _begin_update_restart(self):
        self.status_var.set("Actualización descargada y verificada. Reiniciando ShortsAI...")
        messagebox.showinfo("Actualización", "El paquete está verificado. ShortsAI se cerrará, instalará la actualización y volverá a abrirse automáticamente.")
        self.root.destroy()

    def choose_video(self):
        paths = filedialog.askopenfilenames(
            title="Añadir clips al proyecto",
            filetypes=[
                ("Vídeos", "*.mp4 *.mkv *.mov *.avi *.webm *.m4v"),
                ("Todos los archivos", "*.*"),
            ],
        )
        if not paths:
            return
        known = {str(Path(item).resolve()).casefold() for item in self.input_files}
        for item in paths:
            candidate = Path(item).resolve()
            if candidate.is_file() and str(candidate).casefold() not in known:
                self.input_files.append(candidate)
                known.add(str(candidate).casefold())
        self.video_var.set(str(self.input_files[0]) if self.input_files else "")
        self._refresh_input_list()
        if self.input_files:
            self.log(f"Clips en el proyecto: {len(self.input_files)}")

    def choose_youtube_outro(self):
        selected = filedialog.askopenfilename(
            title="Seleccionar imagen para el final del Short",
            filetypes=[
                ("Imágenes", "*.png *.jpg *.jpeg *.webp *.bmp"),
                ("Todos los archivos", "*.*"),
            ],
        )
        if not selected:
            return
        self.youtube_outro_image_var.set(selected)
        self.youtube_outro_var.set(True)
        self.log(f"Imagen de pantalla final seleccionada: {selected}")

    def choose_output_dir(self):
        current = Path(self.output_dir_var.get()).expanduser()
        initial = current if current.is_dir() else (current.parent if current.parent.is_dir() else Path.home())
        selected = filedialog.askdirectory(title="Elegir carpeta para guardar resultados", initialdir=str(initial))
        if not selected:
            return
        try:
            saved = save_output_directory(selected)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Carpeta de resultados", f"No se pudo usar o guardar esa carpeta:\n{exc}")
            return
        self.output_dir_var.set(str(saved))
        self.log(f"Carpeta de resultados configurada: {saved}")

    def start(self):
        paths = [Path(item) for item in self.input_files]
        if not paths:
            typed_path = Path(self.video_var.get().strip().strip(chr(34)))
            if typed_path.is_file():
                paths = [typed_path]
        if not paths:
            messagebox.showerror("Vídeo no válido", "Añade al menos un vídeo al proyecto.")
            return
        missing = [str(path) for path in paths if not path.is_file()]
        if missing:
            messagebox.showerror("Vídeo no válido", "No se encuentran estos archivos:\n" + "\n".join(missing[:8]))
            return
        try:
            ffmpeg_path()
            ffprobe_path()
        except RuntimeError:
            messagebox.showerror("FFmpeg", "No encuentro ffmpeg y ffprobe en el PATH.")
            return
        try:
            output_dir = save_output_directory(self.output_dir_var.get().strip())
        except (OSError, ValueError) as exc:
            messagebox.showerror("Carpeta de resultados", f"No se puede escribir en la carpeta seleccionada:\n{exc}")
            return
        self.output_dir_var.set(str(output_dir))
        self.generate_button.config(state="disabled")
        self.update_button.config(state="disabled")
        self.progress.stop()
        self.progress.configure(mode="determinate", maximum=100, value=0)
        self.progress_total = 0.0
        self.progress_started = None
        self.status_var.set("Preparando análisis...")
        if len(paths) > 1:
            selected_mode = "multi_montage" if self.multi_output_var.get() == "montage" else "multi_shorts"
        else:
            selected_mode = ("Shorts verticales" if self.workflow_var.get() == "Shorts verticales"
                             else self.horizontal_mode_var.get())
        settings = {
            "mode": selected_mode, "horizontal_choice": self.horizontal_choice_var.get(),
            "target_minutes": self.target_minutes_var.get(), "silence_db": self.silence_db_var.get(),
            "silence_min": self.silence_min_var.get(), "silence_padding": self.silence_padding_var.get(),
            "profile": self.profile_var.get(), "layout": self.layout_var.get(),
            "subtitles": self.subtitle_var.get(), "youtube_outro_image": self.youtube_outro_image_var.get() if self.youtube_outro_var.get() else "", "duration": self.duration_var.get(),
            "count": self.count_var.get(), "subtitle_style": dict(self.subtitle_style),
            "horizontal_srt": self.horizontal_srt_var.get(),
            "horizontal_fast": self.horizontal_fast_var.get(),
            "output_dir": str(output_dir),
            "local_ai": self.local_ai_var.get(),
        }
        source = paths if len(paths) > 1 else paths[0]
        threading.Thread(target=self.worker, args=(source, settings), daemon=True).start()
    def worker(self, video, settings):
        try:
            if isinstance(video, (list, tuple)):
                self.worker_multiple(video, settings)
                return
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            output_root = Path(settings.get("output_dir") or RESULTS_DIR).expanduser()
            output_root.mkdir(parents=True, exist_ok=True)
            workdir = output_root / f"{video.stem[:60]}_{stamp}"
            clips_dir = workdir / "clips"
            clips_dir.mkdir(parents=True, exist_ok=True)
            self.log_file = workdir / "registro_proceso.txt"
            self.log_file.write_text(
                f"Registro de ShortsAI\nInicio: {datetime.now().isoformat(timespec='seconds')}\n\n",
                encoding="utf-8"
            )
            self.log(f"Vídeo: {video}")
            self.log(f"Carpeta de resultados: {workdir}")
            self.log(f"Registro completo: {self.log_file}")
            self.log(f"Perfil: {settings['profile']} | Cámara: {settings['layout']} | Subtítulos: {settings['subtitles']}")
            mode = settings.get("mode", "Shorts verticales")
            if settings.get("local_ai", True) and mode != "Limpiar silencios del directo":
                check_local_ai()
                self.log("La selección semántica local está activa; no se analizará cada segundo del vídeo.")
            duration, width, height = probe_video(video)
            self.log(f"Duración original: {duration/60:.2f} minutos | Resolución: {width}x{height}")
            if settings["layout"] in ("Webcam arriba", "Webcam abajo") and (width < GAME_X + GAME_W or height < GAME_Y + GAME_H):
                raise RuntimeError(
                    "El diseño con webcam requiere la captura 2560x1440 con webcam en la zona superior izquierda "
                    "y gameplay a la derecha. Para un vlog u otro vídeo, selecciona 'Sin webcam'."
                )
            if mode == "Limpiar silencios del directo":
                silencios = detectar_silencios(video, duration, self.log, float(settings["silence_db"]), float(settings["silence_min"]))
                tramos = intervalos_conservados(duration, silencios, float(settings["silence_padding"]))
                output = workdir / f"{video.stem}_sin_silencios.mp4"
                base_output = output.with_name(output.stem + "_base.mp4") if settings["subtitles"] else output
                self.progress_total = sum(max(0.0, float(end) - float(start)) for start, end in tramos)
                self.progress_started = time.monotonic()
                self.events.put(("progress", (0.0, 0.0)))
                renderizar_intervalos(video, tramos, base_output, self.log, fast_mode=settings.get("horizontal_fast", False))
                if settings["subtitles"] or settings["horizontal_srt"]:
                    self.log("Transcribiendo el vídeo editado para sincronizar los subtítulos...")
                    final_transcript, _ = transcribir_video(base_output, workdir / "transcripcion_limpia", self.log, model_size="small", language="es", audio_stream_index=None, ffmpeg_executable=ffmpeg_path())
                    words = flatten_words(final_transcript)
                    finalizar_video_horizontal(base_output, output, final_transcript, settings["subtitle_style"], settings["subtitles"], settings["horizontal_srt"], output.with_suffix(".ass"), self.log)
                self.log("Proceso finalizado correctamente.")
                self.log(f"Carpeta de resultados: {workdir}")
                self.events.put(("done", str(workdir)))
                return

            transcript, info = transcribir_video(video, workdir, self.log, model_size="small", language="es", audio_stream_index=None, ffmpeg_executable=ffmpeg_path())
            cantidad = "Todos los buenos" if mode == "Mejores momentos horizontales" else settings["count"]
            if settings.get("local_ai", True):
                if mode == "Mejores momentos horizontales":
                    pool_count = str(min(150, max(30, int(settings["target_minutes"]) * 3)))
                else:
                    requested = 60 if cantidad == "Todos los buenos" else int(cantidad)
                    pool_count = str(max(20, requested * 5))
                candidates = select_clips(
                    transcript, duration, settings["profile"], settings["duration"],
                    pool_count, self.log, None
                )
                candidates = rank_candidates_with_local_ai(
                    candidates, video, cantidad, self.log
                )
            else:
                senales = analizar_senales(video, duration, workdir, self.log, audio_stream_index=None)
                candidates = select_clips(
                    transcript, duration, settings["profile"], settings["duration"],
                    cantidad, self.log, senales
                )
            if mode == "Mejores momentos horizontales":
                candidates = recortar_a_duracion(candidates, int(settings["target_minutes"]) * 60)
                if settings["horizontal_choice"] == "Elegir manualmente":
                    respuesta = threading.Event()
                    seleccion = {}
                    self.events.put(("review", (candidates, respuesta, seleccion)))
                    if not respuesta.wait(timeout=3600):
                        raise RuntimeError("Se agotó el tiempo de espera de la selección manual.")
                    candidates = seleccion.get("items", [])
                    if not candidates:
                        raise RuntimeError("No has seleccionado ningún momento.")
                (workdir / "momentos_seleccionados.json").write_text(json.dumps(candidates, ensure_ascii=False, indent=2), encoding="utf-8")
                output = workdir / f"{video.stem}_mejores_momentos_horizontal.mp4"
                base_output = output.with_name(output.stem + "_base.mp4") if settings["subtitles"] else output
                selected_intervals = [(float(x["start"]), float(x["end"])) for x in candidates]
                self.progress_total = sum(max(0.0, end - start) for start, end in selected_intervals)
                self.progress_started = time.monotonic()
                self.events.put(("progress", (0.0, 0.0)))
                renderizar_intervalos(video, selected_intervals, base_output, self.log, fast_mode=settings.get("horizontal_fast", False))
                if settings["subtitles"] or settings["horizontal_srt"]:
                    final_transcript, _ = transcribir_video(base_output, workdir / "transcripcion_compilacion", self.log, model_size="small", language="es", audio_stream_index=None, ffmpeg_executable=ffmpeg_path())
                    words = flatten_words(final_transcript)
                    finalizar_video_horizontal(base_output, output, final_transcript, settings["subtitle_style"], settings["subtitles"], settings["horizontal_srt"], output.with_suffix(".ass"), self.log)
                self.events.put(("done", str(workdir)))
                return

            (workdir / "candidatos_clips.json").write_text(json.dumps(candidates, ensure_ascii=False, indent=2), encoding="utf-8")
            for index, candidate in enumerate(candidates, 1):
                output = clips_dir / f"Short_{index:02}.mp4"
                render_video(video, candidate, index, output, settings["layout"], settings["subtitles"], transcript, self.log, settings["subtitle_style"], settings.get("youtube_outro_image"))
            self.log("Proceso finalizado correctamente.")
            self.log(f"Carpeta de resultados: {clips_dir}")
            self.events.put(("done", str(clips_dir)))
        except Exception as exc:
            error_text = f"{type(exc).__name__}: {exc}\n\nDetalles técnicos:\n{traceback.format_exc()}"
            self.log("ERROR: " + error_text)
            self.events.put(("error", error_text))

    def worker_multiple(self, videos, settings):
        """Ordena varias fuentes, monta una secuencia y exporta el formato elegido."""
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_root = Path(settings.get("output_dir") or RESULTS_DIR).expanduser()
        workdir = output_root / f"proyecto_clips_{stamp}"
        workdir.mkdir(parents=True, exist_ok=True)
        self.log_file = workdir / "registro_proceso.txt"
        self.log_file.write_text(
            f"Proyecto de clips ShortsAI\nInicio: {datetime.now().isoformat(timespec='seconds')}\n\n",
            encoding="utf-8"
        )
        self.log(f"Proyecto con {len(videos)} clips.")
        self.log(f"Registro completo: {self.log_file}")
        records = ordenar_clips(
            videos, workdir / "analisis_clips", self.log,
            use_ai=settings.get("local_ai", True)
        )
        order_file = workdir / "orden_propuesto.json"
        order_file.write_text(
            json.dumps([
                {"position": index, "file": item["path"], "duration": item["duration"],
                 "reason": item.get("reason", "")} 
                for index, item in enumerate(records, 1)
            ], ensure_ascii=False, indent=2),
            encoding="utf-8"
        )
        self.log(f"Orden guardado para revisión: {order_file}")
        base_output = workdir / "montaje_base.mp4"
        self.progress_total = sum(item["duration"] for item in records)
        self.progress_started = time.monotonic()
        self.events.put(("progress", (0.0, 0.0)))
        montar_clips(
            [item["path"] for item in records], base_output, self.log,
            fast_mode=settings.get("horizontal_fast", False),
            horizontal_output=settings.get("mode") != "multi_shorts"
        )

        if settings.get("mode") == "multi_shorts":
            self.log("Orden terminado. Buscando ahora los mejores momentos para Shorts independientes.")
            short_settings = dict(settings)
            short_settings["mode"] = "Shorts verticales"
            short_settings["output_dir"] = str(workdir / "shorts")
            if short_settings.get("layout") in ("Webcam arriba", "Webcam abajo"):
                _, width, height = probe_video(base_output)
                if width < GAME_X + GAME_W or height < GAME_Y + GAME_H:
                    self.log("El material no tiene el encuadre 2560×1440 de webcam; se usará vídeo completo en vertical.")
                    short_settings["layout"] = "Sin webcam"
            self.worker(base_output, short_settings)
            return

        output = workdir / "montaje_automatico.mp4"
        if settings.get("subtitles") or settings.get("horizontal_srt"):
            self.log("Transcribiendo el montaje para generar los subtítulos solicitados...")
            transcript, _ = transcribir_video(
                base_output, workdir / "transcripcion_montaje", self.log,
                model_size="small", language="es", audio_stream_index=None,
                ffmpeg_executable=ffmpeg_path()
            )
            finalizar_video_horizontal(
                base_output, output, transcript, settings["subtitle_style"],
                settings["subtitles"], settings["horizontal_srt"],
                output.with_suffix(".ass"), self.log
            )
        else:
            os.replace(base_output, output)
        self.log("Montaje terminado.")
        self.log(f"Vídeo final: {output}")
        self.events.put(("done", str(workdir)))
    def _poll(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "progress":
                    fraction, remaining = value
                    self.progress.configure(value=fraction * 100)
                    if fraction <= 0:
                        self.status_var.set("Preparando montaje horizontal...")
                    else:
                        percent = int(fraction * 100)
                        if remaining >= 3600:
                            eta = f"{int(remaining // 3600)} h {int((remaining % 3600) // 60)} min"
                        elif remaining >= 60:
                            eta = f"{int(remaining // 60)} min {int(remaining % 60)} s"
                        else:
                            eta = f"{int(remaining)} s"
                        self.status_var.set(f"Montando vídeo: {percent}% · Tiempo restante aprox.: {eta}")
                elif kind == "log":
                    self.log_box.config(state="normal")
                    self.log_box.insert("end", value + "\n")
                    self.log_box.see("end")
                    self.log_box.config(state="disabled")
                elif kind == "review":
                    candidates, response, selection = value
                    dialog = tk.Toplevel(self.root)
                    dialog.title("Elegir momentos para el vídeo horizontal")
                    dialog.geometry("800x520")
                    ttk.Label(dialog, text="Selecciona los momentos que quieres incluir. Puedes marcar varios.").pack(anchor="w", padx=12, pady=8)
                    listing = tk.Listbox(dialog, selectmode="extended", font=("Consolas", 9))
                    listing.pack(fill="both", expand=True, padx=12, pady=6)
                    for item in candidates:
                        start = int(item["start"]); end = int(item["end"])
                        stamp = lambda n: f"{n//3600:02}:{(n%3600)//60:02}:{n%60:02}"
                        listing.insert("end", f"{stamp(start)} - {stamp(end)} | Puntuación {item.get(chr(115)+chr(99)+chr(111)+chr(114)+chr(101), 0):.1f} | {item.get(chr(116)+chr(101)+chr(120)+chr(116), chr(39)+chr(39))[:100]}")
                    buttons = ttk.Frame(dialog); buttons.pack(fill="x", padx=12, pady=10)
                    def accept_review():
                        selection["items"] = [candidates[i] for i in listing.curselection()]
                        dialog.destroy(); response.set()
                    def cancel_review():
                        selection["items"] = []
                        dialog.destroy(); response.set()
                    ttk.Button(buttons, text="Usar seleccionados", command=accept_review).pack(side="right")
                    ttk.Button(buttons, text="Cancelar", command=cancel_review).pack(side="right", padx=8)
                    dialog.protocol("WM_DELETE_WINDOW", cancel_review)
                elif kind == "done":
                    self.progress.stop(); self.progress.configure(value=100)
                    self.generate_button.config(state="normal"); self.update_button.config(state="normal")
                    self.status_var.set("Proceso terminado correctamente.")
                    self.last_results = value
                    log_path = Path(value).parent / "registro_proceso.txt"
                    if not log_path.is_file():
                        log_path = Path(value) / "registro_proceso.txt"
                    messagebox.showinfo(
                        "ShortsAI",
                        f"Proceso terminado.\n\nResultados:\n{value}\n\n"
                        f"Registro completo:\n{log_path if log_path.is_file() else 'No disponible'}"
                    )
                elif kind == "error":
                    self.progress.stop(); self.generate_button.config(state="normal"); self.update_button.config(state="normal")
                    self.progress.configure(value=0)
                    self.status_var.set("Se ha producido un error.")
                    self.log_box.config(state="normal")
                    self.log_box.insert("end", "\nERROR: " + value + "\n")
                    self.log_box.see("end"); self.log_box.config(state="disabled")
                    log_path = self.log_file
                    suffix = f"\n\nRegistro completo: {log_path}" if log_path else ""
                    messagebox.showerror("Error en ShortsAI", value + suffix)
        except queue.Empty:
            pass
        self.root.after(100, self._poll)

    def open_results(self):
        if self.last_results and Path(self.last_results).exists():
            os.startfile(self.last_results)
        else:
            results = load_output_directory()
            results.mkdir(parents=True, exist_ok=True)
            os.startfile(str(results))


def main():
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista")
    except tk.TclError:
        pass
    ShortsAIApp(root)
    if getattr(sys, "frozen", False):
        # Limpia el respaldo restante incluso si la aplicación antigua lanzó
        # el helper anterior durante la primera actualización a esta versión.
        root.after(8000, lambda: cleanup_update_backups(APP_DIR))
    root.mainloop()


if __name__ == "__main__":
    main()
