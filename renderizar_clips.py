
import json
import subprocess
from pathlib import Path

# ==================================================
# CONFIGURACION
# ==================================================

BASE = Path(__file__).parent

VIDEO = (
    Path.home()
    / "Documents"
    / "Adobe"
    / "Premiere Pro"
    / "26.0"
    / "Secuencia 01.mp4"
)

OUTPUT = BASE / "clips"

# True = renderiza solamente el primer clip
# False = renderiza todos los clips
MODO_PRUEBA = False

# Coordenadas aproximadas de la webcam en el vídeo original
CAM_X = 0
CAM_Y = 560
CAM_W = 640
CAM_H = 370

# Recorte del gameplay para eliminar la webcam
GAME_X = 680
GAME_Y = 0
GAME_W = 1200
GAME_H = 1440

# Resolución final vertical
OUTPUT_W = 1080
OUTPUT_H = 1920
FPS = 60


# ==================================================
# BUSCAR ARCHIVO DE CANDIDATOS
# ==================================================

def buscar_candidatos():

    nombres = [
        "candidatos_clips.json",
        "candidatos_minecraft.json",
        "candidatos.json"
    ]

    for nombre in nombres:
        archivo = BASE / nombre

        if archivo.exists():
            print(f"Archivo de candidatos: {nombre}")
            return archivo

    raise FileNotFoundError(
        "No encuentro el JSON de candidatos en la carpeta ShortsAI."
    )


# ==================================================
# COMPROBAR FFmpeg
# ==================================================

def comprobar_ffmpeg():

    try:
        subprocess.run(
            ["ffmpeg", "-version"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True
        )

        print("FFmpeg disponible.")

    except Exception:
        raise RuntimeError(
            "FFmpeg no está disponible. Comprueba su instalación."
        )


# ==================================================
# COMPOSICION VERTICAL
# ==================================================

def crear_filtro():

    filtro = (
        # Dividir el vídeo original en dos fuentes
        "[0:v]split=2[camSrc][gameSrc];"

        # Extraer webcam
        f"[camSrc]crop={CAM_W}:{CAM_H}:{CAM_X}:{CAM_Y},"
        f"scale={OUTPUT_W}:{624}:flags=lanczos[cam];"

        # Recortar gameplay eliminando la zona de webcam
        f"[gameSrc]crop={GAME_W}:{GAME_H}:{GAME_X}:{GAME_Y},"
        f"scale={OUTPUT_W}:1296:flags=lanczos[game];"

        # Unir webcam arriba y gameplay abajo
        "[cam][game]vstack=inputs=2,"
        "setsar=1,format=yuv420p[outv]"
    )

    return filtro


# ==================================================
# RENDERIZAR CLIP
# ==================================================

def renderizar_clip(numero, clip):

    inicio = float(clip["start"])
    final = float(clip["end"])

    duracion = final - inicio

    if duracion <= 0:
        raise ValueError(f"Duración incorrecta en clip {numero}")

    destino = OUTPUT / f"short_{numero:02}.mp4"

    filtro = crear_filtro()

    comando = [
        "ffmpeg",
        "-y",

        "-ss", str(inicio),
        "-i", str(VIDEO),

        "-t", str(duracion),

        "-filter_complex", filtro,

        "-map", "[outv]",
        "-map", "0:a?",

        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", "19",

        "-r", str(FPS),
        "-pix_fmt", "yuv420p",

        "-c:a", "aac",
        "-b:a", "192k",

        "-movflags", "+faststart",

        str(destino)
    ]

    print("\n" + "=" * 50)
    print(f"RENDERIZANDO CLIP {numero}")
    print(f"Inicio: {inicio:.2f} segundos")
    print(f"Final: {final:.2f} segundos")
    print(f"Duración: {duracion:.2f} segundos")
    print("=" * 50)

    subprocess.run(comando, check=True)

    if destino.exists():
        print(f"\nCLIP GENERADO: {destino}")
        print(f"Tamaño: {destino.stat().st_size / (1024*1024):.2f} MB")


# ==================================================
# PROGRAMA PRINCIPAL
# ==================================================

def main():

    print("\nSHORTSAI - RENDERIZADOR VERTICAL")
    print("=" * 50)

    if not VIDEO.exists():
        raise FileNotFoundError(
            f"No encuentro el vídeo original:\n{VIDEO}"
        )

    OUTPUT.mkdir(exist_ok=True)

    archivo_json = buscar_candidatos()

    comprobar_ffmpeg()

    with open(archivo_json, "r", encoding="utf-8-sig") as archivo:
        clips = json.load(archivo)

    if not isinstance(clips, list) or not clips:
        raise ValueError("El JSON no contiene una lista de clips válida.")

    print(f"\nClips encontrados: {len(clips)}")

    if MODO_PRUEBA:
        clips_a_renderizar = clips[:1]
        print("MODO PRUEBA: solamente se generará el primer clip.")
    else:
        clips_a_renderizar = clips
        print("MODO COMPLETO: se generarán todos los clips.")

    for numero, clip in enumerate(clips_a_renderizar, 1):
        renderizar_clip(numero, clip)

    print("\n" + "=" * 50)
    print("PROCESO TERMINADO")
    print(f"Vídeos guardados en: {OUTPUT}")
    print("=" * 50)


if __name__ == "__main__":

    try:
        main()

    except subprocess.CalledProcessError as error:
        print("\nERROR DURANTE EL RENDERIZADO:")
        print(error)

    except Exception as error:
        print("\nERROR:")
        print(error)

    input("\nPulsa ENTER para cerrar...")