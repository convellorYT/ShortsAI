
import json
import re
from pathlib import Path

BASE = Path(__file__).parent
INPUT = BASE / "transcripcion.json"
OUTPUT_JSON = BASE / "candidatos_clips.json"
OUTPUT_TXT = BASE / "candidatos_clips.txt"

MIN_DUR = 20
MAX_DUR = 45
TARGET_DUR = 32
NUM_CLIPS = 5

KEYWORDS = [
    "increíble", "brutal", "madre mía", "no puede ser",
    "ostia", "hostia", "joder", "sorpresa", "espera",
    "cuidado", "mira", "nunca", "finalmente", "por fin",
    "qué", "cómo", "imposible", "épico", "error",
    "problema", "miedo", "gracioso", "jajaja", "ganar",
    "perder", "funciona", "fallo", "susto"
]

def load_segments():
    with INPUT.open("r", encoding="utf-8-sig") as f:
        data = json.load(f)

    if not isinstance(data, list):
        raise ValueError("El JSON no contiene una lista de segmentos.")

    return data

def score_clip(segments, start, end):
    selected = [
        s for s in segments
        if s["end"] > start and s["start"] < end
    ]

    text = " ".join(s.get("text", "") for s in selected)
    low = text.lower()

    score = 0
    score += min(len(text.split()) / 4, 12)

    for keyword in KEYWORDS:
        if keyword in low:
            score += 3

    score += min(text.count("!") * 1.5, 6)
    score += min(text.count("?") * 1.5, 6)

    if any(x in low for x in ["jajaja", "risas", "jeje"]):
        score += 5

    if selected:
        first = selected[0].get("text", "").strip()
        last = selected[-1].get("text", "").strip()

        if first and first[0].islower():
            score -= 2

        if last.endswith((".", "!", "?", "…")):
            score += 4

    duration = end - start
    score -= abs(duration - TARGET_DUR) * 0.25

    return round(score, 2), text

def main():
    segments = load_segments()

    print(f"Transcripcion cargada: {len(segments)} segmentos")

    candidates = []

    for segment in segments:
        start = float(segment["start"])

        possible_ends = [
            float(s["end"]) for s in segments
            if MIN_DUR <= float(s["end"]) - start <= MAX_DUR
        ]

        if not possible_ends:
            continue

        end = min(possible_ends, key=lambda x: abs(
            (x - start) - TARGET_DUR
        ))

        score, text = score_clip(segments, start, end)

        candidates.append({
            "start": round(start, 2),
            "end": round(end, 2),
            "duration": round(end - start, 2),
            "score": score,
            "text": text.strip()
        })

    candidates.sort(key=lambda x: x["score"], reverse=True)

    selected = []

    for candidate in candidates:
        overlaps = any(
            candidate["start"] < clip["end"] and
            candidate["end"] > clip["start"]
            for clip in selected
        )

        if not overlaps:
            selected.append(candidate)

        if len(selected) == NUM_CLIPS:
            break

    selected.sort(key=lambda x: x["start"])

    OUTPUT_JSON.write_text(
        json.dumps(selected, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

    lines = ["SHORTSAI - CANDIDATOS DE CLIPS", "=" * 40]

    for i, clip in enumerate(selected, 1):
        lines.extend([
            "",
            f"CLIP {i}",
            f"Inicio: {clip['start']} segundos",
            f"Final: {clip['end']} segundos",
            f"Duracion: {clip['duration']} segundos",
            f"Puntuacion: {clip['score']}",
            "",
            clip["text"],
            "-" * 40
        ])

    OUTPUT_TXT.write_text("\n".join(lines), encoding="utf-8")

    print("\nSELECCION TERMINADA")
    print(f"Clips encontrados: {len(selected)}")
    print(f"Resultados: {OUTPUT_JSON}")
    print(f"Resumen: {OUTPUT_TXT}")

    if len(selected) < NUM_CLIPS:
        print("Aviso: no se encontraron suficientes clips.")

if __name__ == "__main__":
    main()