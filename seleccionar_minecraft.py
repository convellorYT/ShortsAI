
import json
import re
from pathlib import Path

BASE = Path(__file__).parent
INPUT = BASE / "transcripcion.json"
OUTPUT_JSON = BASE / "candidatos_minecraft.json"
OUTPUT_TXT = BASE / "candidatos_minecraft.txt"

MIN_DUR = 20
MAX_DUR = 45
TARGET_DUR = 32
NUM_CLIPS = 5

CATEGORIES = {
    "DESCUBRIMIENTOS": [
        "diamante", "hierro", "oro", "netherite", "mineral",
        "cueva", "mina", "cofre", "tesoro", "estructura",
        "aldea", "portal", "encontrado", "encontré",
        "mira lo que", "fijaros", "fíjate"
    ],
    "TENSION": [
        "miedo", "pánico", "peligro", "cuidado", "susto",
        "monstruo", "zombi", "creeper", "esqueleto",
        "me persigue", "me va a matar", "no puede ser",
        "hostia", "madre mía", "qué miedo"
    ],
    "HUMOR": [
        "jajaja", "jeje", "risas", "qué gracioso",
        "qué desastre", "menuda", "la he liado",
        "me he caído", "qué tonto", "no me lo creo"
    ],
    "CONSTRUCCIONES": [
        "construir", "construcción", "casa", "base",
        "decoración", "queda bonito", "espectacular",
        "impresionante", "transformación", "entrada",
        "terminado", "terminada", "queda bien"
    ],
    "REACCIONES": [
        "buah", "guau", "wow", "increíble",
        "qué locura", "qué barbaridad", "brutal",
        "madre mía", "no me lo esperaba",
        "por fin", "perfecto"
    ]
}

FILLERS = [
    "vamos a", "a ver", "pues nada", "bueno",
    "vale", "así que", "vamos", "no sé",
    "yo creo", "un poco", "aquí", "ahí está"
]

def load_data():
    with INPUT.open("r", encoding="utf-8-sig") as f:
        data = json.load(f)

    if not isinstance(data, list):
        raise ValueError("El formato del JSON no es correcto.")

    return data


def prepare_segments(data):
    result = []

    for s in data:
        if not all(k in s for k in ("start", "end", "text")):
            continue

        start = float(s["start"])
        end = float(s["end"])
        text = str(s["text"]).strip()

        if end > start and text:
            result.append({
                "start": start,
                "end": end,
                "text": text
            })

    return sorted(result, key=lambda x: x["start"])


def get_text(segments, start, end):
    selected = [
        s for s in segments
        if s["end"] > start and s["start"] < end
    ]
    return " ".join(s["text"] for s in selected).strip()


def score_candidate(text, duration):
    low = text.lower()
    words = re.findall(r"\b[\wáéíóúñü]+\b", low)

    score = 0
    detected = []

    for category, keywords in CATEGORIES.items():
        matches = [
            keyword for keyword in keywords
            if keyword in low
        ]

        if matches:
            detected.append(category)
            score += min(len(matches), 3) * 5

    # Reacciones y expresividad
    score += min(text.count("!"), 4) * 2
    score += min(text.count("?"), 3) * 1.5

    # Densidad de conversación
    if len(words) >= 45:
        score += 5
    elif len(words) < 20:
        score -= 5

    # Penalizar fragmentos con demasiado relleno
    filler_count = sum(low.count(x) for x in FILLERS)
    score -= min(filler_count, 8) * 1.2

    # Penalizar conversaciones demasiado repetitivas
    unique_ratio = len(set(words)) / max(len(words), 1)
    if unique_ratio < 0.35:
        score -= 5

    # Premiar variedad temática
    score += max(0, len(detected) - 1) * 3

    # Preferir duraciones cercanas a 32 segundos
    score -= abs(duration - TARGET_DUR) * 0.3

    return round(score, 2), detected


def build_candidates(segments):
    candidates = []

    # Probar diferentes puntos de inicio
    starts = [
        s["start"] for s in segments
    ]

    for start in starts:
        possible = [
            s["end"] for s in segments
            if MIN_DUR <= s["end"] - start <= MAX_DUR
        ]

        if not possible:
            continue

        # Buscar un final cercano a 32 segundos
        end = min(
            possible,
            key=lambda x: abs((x - start) - TARGET_DUR)
        )

        text = get_text(segments, start, end)

        if not text:
            continue

        duration = end - start
        score, categories = score_candidate(text, duration)

        candidates.append({
            "start": round(start, 2),
            "end": round(end, 2),
            "duration": round(duration, 2),
            "score": score,
            "categories": categories,
            "text": text
        })

    return candidates


def select_best(candidates):
    candidates.sort(
        key=lambda x: x["score"],
        reverse=True
    )

    selected = []

    for candidate in candidates:
        overlap = any(
            candidate["start"] < clip["end"] + 5
            and candidate["end"] > clip["start"] - 5
            for clip in selected
        )

        if not overlap and candidate["score"] > 0:
            selected.append(candidate)

        if len(selected) >= NUM_CLIPS:
            break

    return sorted(selected, key=lambda x: x["start"])


def save_results(clips):
    OUTPUT_JSON.write_text(
        json.dumps(clips, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

    lines = [
        "SHORTSAI - SELECTOR MINECRAFT",
        "=" * 45,
        f"Clips seleccionados: {len(clips)}"
    ]

    for i, clip in enumerate(clips, 1):
        lines.extend([
            "",
            f"CLIP {i}",
            f"Inicio: {clip['start']} segundos",
            f"Final: {clip['end']} segundos",
            f"Duracion: {clip['duration']} segundos",
            f"Puntuacion: {clip['score']}",
            f"Categorias: {', '.join(clip['categories']) or 'Sin detectar'}",
            "",
            clip["text"],
            "-" * 45
        ])

    OUTPUT_TXT.write_text(
        "\n".join(lines),
        encoding="utf-8"
    )


def main():
    if not INPUT.exists():
        raise FileNotFoundError(
            f"No se encuentra: {INPUT}"
        )

    data = prepare_segments(load_data())

    print(f"Segmentos cargados: {len(data)}")
    print("Analizando momentos de Minecraft...")

    candidates = build_candidates(data)
    clips = select_best(candidates)

    save_results(clips)

    print("\nANALISIS COMPLETADO")
    print(f"Candidatos evaluados: {len(candidates)}")
    print(f"Clips seleccionados: {len(clips)}")
    print(f"Resultados: {OUTPUT_JSON}")
    print(f"Resumen: {OUTPUT_TXT}")

    for i, clip in enumerate(clips, 1):
        print(
            f"Clip {i}: {clip['start']}s - "
            f"{clip['end']}s | {clip['score']} puntos"
        )


if __name__ == "__main__":
    main()