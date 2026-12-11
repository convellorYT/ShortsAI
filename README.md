# ShortsAI

Aplicación de escritorio para analizar grabaciones de vídeo y generar clips verticales con subtítulos.

## Requisitos

- Windows 10/11 de 64 bits.
- Python 3.13 (la instalación actual del proyecto utiliza este entorno).
- FFmpeg y FFprobe disponibles en PATH.
- Entorno virtual creado en `.venv`.

## Instalación inicial

1. Clona o descarga este repositorio en una carpeta local.
2. Crea el entorno virtual:
   ```powershell
   py -3.13 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install --upgrade pip
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```
3. Comprueba que FFmpeg y FFprobe funcionan desde PowerShell.
4. Inicia con `Iniciar ShortsAI.bat`.

## Datos locales

Los vídeos, transcripciones, resultados, modelos, CUDA DLLs y configuraciones locales no forman parte del repositorio. Se mantienen en el equipo del usuario.

## Actualizaciones

El canal de actualizaciones se preparará mediante manifiesto versionado y un actualizador independiente. Hasta que se publique una versión estable del actualizador, no se debe reemplazar la instalación existente automáticamente.

## Estado

Código base inicial. Las funciones de selección se apoyan principalmente en transcripción y heurísticas; no debe interpretarse como comprensión visual completa de las escenas.
