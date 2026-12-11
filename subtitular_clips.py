import json
import subprocess
from pathlib import Path

BASE = Path(__file__).parent
TRANSCRIPCION = BASE / "transcripcion.json"
CARPETA_CLIPS = BASE / "clips"
SALIDA = BASE / "clips_subtitulados"

ANCHO_LINEA = 25
TAMANO_FUENTE = 76
FUENTE = "Arial"


def cargar_candidatos():
    for nombre in ("candidatos_clips.json", "candidatos_minecraft.json", "candidatos.json"):
        archivo = BASE / nombre
        if archivo.exists():
            datos = json.loads(archivo.read_text(encoding="utf-8"))
            if isinstance(datos, list):
                return datos
            for clave in ("clips", "candidatos", "results"):
                if isinstance(datos.get(clave), list):
                    return datos[clave]
    raise FileNotFoundError("No encuentro el JSON de candidatos.")


def tiempo_ass(t):
    t = max(0, t)
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    return f"{h}:{m:02}:{s:05.2f}"


def escapar(texto):
    return str(texto).replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}")


def obtener_palabras(transcripcion, inicio, final):
    resultado = []
    for segmento in transcripcion:
        for p in segmento.get("words", []):
            a = float(p.get("start", 0))
            b = float(p.get("end", 0))
            if b <= inicio or a >= final:
                continue
            palabra = p.get("word", "").strip()
            if palabra:
                resultado.append({
                    "word": palabra,
                    "start": max(a, inicio) - inicio,
                    "end": min(b, final) - inicio
                })
    return sorted(resultado, key=lambda x: x["start"])


def crear_bloques(palabras):
    bloques = []
    actual = []
    linea1 = ""
    linea2 = ""

    for p in palabras:
        palabra = p["word"]
        candidato = (linea1 + " " + palabra).strip()

        if len(candidato) <= ANCHO_LINEA and not linea2:
            nueva1, nueva2 = candidato, ""
        elif len((linea2 + " " + palabra).strip()) <= ANCHO_LINEA:
            nueva1 = linea1
            nueva2 = (linea2 + " " + palabra).strip()
        else:
            if actual:
                bloques.append(actual)
            actual = []
            nueva1, nueva2 = palabra, ""

        actual.append(p)
        linea1, linea2 = nueva1, nueva2

        if palabra.endswith((".", "!", "?", "…")):
            bloques.append(actual)
            actual = []
            linea1 = linea2 = ""

    if actual:
        bloques.append(actual)

    return bloques


def crear_ass(palabras, ruta):
    cabecera = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{FUENTE},{TAMANO_FUENTE},&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,6,2,5,45,45,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    eventos = []

    for bloque in crear_bloques(palabras):
        for i, p in enumerate(bloque):
            inicio = p["start"]
            final = bloque[i + 1]["start"] if i + 1 < len(bloque) else p["end"]
            final = max(final, inicio + 0.08)

            linea1, linea2 = [], []
            longitud = 0

            for j, palabra in enumerate(bloque):
                texto = escapar(palabra["word"])
                destino = linea1 if longitud + len(palabra["word"]) + (1 if longitud else 0) <= ANCHO_LINEA else linea2

                if j == i:
                    texto = (
                        r"{\c&H0000FFFF&\fscx125\fscy125\t(0,100,\fscx100\fscy100)}"
                        + texto
                        + r"{\c&H00FFFFFF&\fscx100\fscy100}"
                    )

                destino.append(texto)
                longitud += len(palabra["word"]) + 1

            texto_final = " ".join(linea1)
            if linea2:
                texto_final += r"\N" + " ".join(linea2)
            texto_final = r"{\an5\pos(540,1510)}" + texto_final

            eventos.append(
                f"Dialogue: 0,{tiempo_ass(inicio)},{tiempo_ass(final)},"
                f"Default,,0,0,0,,{texto_final}"
            )

    ruta.write_text(cabecera + "\n".join(eventos), encoding="utf-8-sig")


def renderizar(video, ass, destino):
    ruta = str(ass.resolve()).replace("\\", "/").replace(":", r"\:")
    filtro = f"subtitles=filename='{ruta}'"
    comando = [
        "ffmpeg", "-y", "-i", str(video),
        "-vf", filtro,
        "-c:v", "libx264", "-preset", "medium", "-crf", "19",
        "-c:a", "copy", str(destino)
    ]
    subprocess.run(comando, check=True)


def main():
    if not TRANSCRIPCION.exists():
        raise FileNotFoundError("Falta transcripcion.json")
    if not CARPETA_CLIPS.exists():
        raise FileNotFoundError("No encuentro la carpeta clips")

    transcripcion = json.loads(TRANSCRIPCION.read_text(encoding="utf-8"))
    candidatos = cargar_candidatos()
    videos = sorted(CARPETA_CLIPS.glob("*.mp4"))

    if not videos:
        raise FileNotFoundError("No hay MP4 en la carpeta clips")
    if len(videos) != len(candidatos):
        raise RuntimeError(
            f"Hay {len(videos)} vídeos y {len(candidatos)} candidatos. "
            "Comprueba el emparejamiento."
        )

    SALIDA.mkdir(exist_ok=True)
    for i, (video, candidato) in enumerate(zip(videos, candidatos), 1):
        inicio = float(candidato["start"])
        final = float(candidato["end"])
        print(f"Procesando clip {i}: {inicio:.2f} - {final:.2f}")

        palabras = obtener_palabras(transcripcion, inicio, final)
        if not palabras:
            print("No hay palabras para este clip. Se omite.")
            continue

        ass = SALIDA / f"subtitulos_{i:02}.ass"
        destino = SALIDA / f"clip_{i:02}_subtitulado.mp4"
        crear_ass(palabras, ass)
        renderizar(video, ass, destino)
        print(f"Creado: {destino}")

    print("Proceso terminado.")


if __name__ == "__main__":
    main()
