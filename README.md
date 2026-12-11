# ShortsAI

Aplicación de escritorio para analizar grabaciones y generar clips verticales con subtítulos configurables.

## Funciones actuales

- Perfiles Automático, Gameplay, Vlog y General.
- Encuadre con webcam arriba/abajo o vídeo adaptado a vertical.
- Selección de duración y cantidad de clips.
- Editor de subtítulos: fuente, tamaño, colores, contorno, sombra, posición, fondo y estilo de animación.
- Transcripción con Faster-Whisper y aceleración CUDA cuando el equipo la admite.
- Actualización desde GitHub desde el botón **Buscar actualizaciones** de la aplicación.

## Requisitos

- Windows 10/11 de 64 bits.
- Python 3.13 y entorno virtual en `.venv`.
- FFmpeg y FFprobe disponibles en PATH.
- Dependencias de `requirements.txt`.

## Instalación inicial

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Después, inicia ShortsAI con `Iniciar ShortsAI.bat`.

## Actualizaciones

La aplicación descarga el actualizador desde este repositorio si todavía no está instalado. El actualizador consulta `latest.json`, descarga únicamente los archivos enumerados, crea una copia de seguridad en `backups\` y reemplaza los archivos de código. No modifica `.venv`, `cuda-libs`, vídeos, transcripciones ni resultados.

La primera actualización requiere conexión a Internet. Mantén ShortsAI cerrado mientras el actualizador trabaja.

## Limitaciones conocidas

La selección de momentos actual se basa en transcripción y heurísticas. La comprensión visual avanzada de escenas (choques, explosiones, jugadas o eventos visuales) todavía no está implementada.
