# ShortsAI

Aplicación de escritorio para analizar grabaciones y generar clips verticales con subtítulos configurables.

## Funciones actuales

- Perfiles Automático, Gameplay, Vlog y General.
- Encuadre con webcam arriba/abajo o vídeo adaptado a vertical.
- Selección de duración y cantidad de clips.
- Editor de subtítulos: fuente, tamaño, colores, contorno, sombra, posición, fondo y estilo de animación.
- Transcripción de voz con Faster-Whisper: en grabaciones OBS multipista se usa la pista 2 (micrófono) y la pista 1 queda disponible para analizar el audio del juego.
- Detección de silencios basada en la pista de micrófono, con fallback a la pista 1 si no existe la segunda pista.
- En la edición horizontal se conservan y sincronizan todas las pistas de audio detectadas.
- Los montajes horizontales se guardan en MP4 para facilitar la importación en Premiere. Se mantienen todas las pistas de audio sincronizadas y no se vuelve a codificar el vídeo al añadir archivos de subtítulos.
- Los subtítulos ASS conservan su estilo en un archivo lateral para reproductores compatibles. El SRT se puede exportar opcionalmente para importarlo como pista de captions en Premiere; el SRT no conserva los estilos ASS.
- La edición horizontal prioriza decodificación NVDEC y codificación NVENC en la GPU. NVENC usa QP constante 18, P5, ajuste HQ, multipaso a resolución completa, perfil High, AQ espacial, lookahead desactivado, dos B-frames y GOP de dos segundos. Si NVDEC no funciona con el archivo, reintenta con decodificación por CPU y NVENC; si falla NVENC, usa x264.
- La opción **Render rápido** mantiene QP 18 y usa NVENC P4 sin multipaso. Puede reducir el tiempo de codificación a cambio de archivos más grandes; el perfil P5 sigue siendo el predeterminado.
- Selección semántica local opcional para Shorts y mejores momentos horizontales mediante Ollama y Qwen2.5-VL 7B. Evalúa la transcripción y un fotograma por candidato, conserva solo candidatos con nota mínima 7/10 y evita analizar cada segundo del vídeo.
- Si la casilla de IA local se desactiva, el selector heurístico puntúa vocabulario, variedad, expresividad y señales de audio/imagen. Cuando no reconoce voz, la aplicación se detiene con un error claro en vez de inventar clips basados solo en ruido o movimiento.
- Para usar la IA local, instala Ollama para Windows y ejecuta `ollama pull qwen2.5vl:7b` (descarga aproximada de 6 GB). El modelo se ejecuta en el equipo y ShortsAI no envía vídeo ni transcripciones a Internet.
- Perfiles Gameplay y Vlog ponderan de forma distinta las señales visuales y de audio. Si hay poca voz, puede seleccionar candidatos usando las señales audiovisuales.
- Carpeta de resultados configurable desde **Guardar resultados en**; la selección se recuerda y se aplica a vídeos, clips y registros. En el ejecutable, la preferencia vive en los datos de usuario y se mantiene al actualizar.
- Actualización desde GitHub desde el botón **Buscar actualizaciones** de la aplicación.
- Importación de varios vídeos en un mismo proyecto. Con IA local activa, analiza la transcripción y un fotograma de cada fuente, propone una secuencia y guarda el orden y los motivos en `orden_propuesto.json`.
- Para varias fuentes se puede exportar un montaje horizontal único o generar Shorts independientes a partir del montaje ordenado. Sin IA local se conserva el orden en que se añadieron los archivos.

## Interfaz de escritorio

El espacio de edición organiza biblioteca de medios, formato, controles y registro de exportación en paneles separados. Una marca vectorial de ShortsAI aparece en la ventana y en la barra de tareas; PyInstaller incrusta la misma identidad en ShortsAI.exe. El icono se genera con Python estándar, sin recursos gráficos ni dependencias externas.

## Proyectos con varios clips (0.6.36)

Añade entre 2 y 32 archivos de vídeo. Con la IA local activa, ShortsAI transcribe la voz de cada archivo, extrae un fotograma representativo y pide a Qwen2.5-VL que sugiera una secuencia. Guarda la secuencia y los motivos en `orden_propuesto.json`. Si desactivas la IA, usa el orden de la lista. El orden automático puede equivocarse; el JSON permite revisarlo.

Puedes exportar un montaje horizontal único o Shorts independientes. El montaje usa una salida horizontal 16:9 (hasta 1440p), adapta las fuentes con bandas negras si hace falta, mantiene sincronizados los canales de audio y rellena con silencio los canales que falten. Para Shorts se conserva el formato de la primera fuente. Para los Shorts, el programa concatena el material ordenado y luego busca los mejores momentos con el selector de Shorts ya existente. Los cambios de plano se limitan a unir los clips: esta versión no añade transiciones ni corrección de color automática.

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

## Cómo funciona la selección de momentos

ShortsAI combina la transcripción y sus marcas de tiempo con actividad visual muestreada a 1 fps con NVDEC cuando está disponible y energía de audio por bloques de medio segundo. El texto se puntúa por cantidad y variedad de palabras con contenido, expresiones relevantes para el perfil y cierres de frase; la energía continua y el movimiento ayudan a priorizar, pero un pico aislado no basta. En OBS multipista se analiza la pista 2 (micrófono), igual que la transcripción; si no existe, se prueba la primera pista. Ambos modos de clips usan el mismo selector y se descartan ventanas solapadas o casi duplicadas por vocabulario.

**Limitación importante:** la selección semántica local requiere que Ollama esté instalado y el modelo descargado. Qwen2.5-VL 7B evalúa transcripción y un fotograma representativo de cada candidato; puede equivocarse y no procesa cada fotograma del vídeo. Con la casilla desactivada, queda el selector heurístico.

## Modos de edición horizontal (0.6.31)

- **Limpiar silencios del directo:** detecta tramos de silencio mediante FFmpeg `silencedetect`, conserva un margen configurable y concatena los tramos restantes manteniendo el vídeo en horizontal. Puede volver a transcribir el resultado y crear archivos ASS con estilo y SRT para Premiere, sincronizados con los cortes.
- **Mejores momentos horizontales:** puntúa ventanas de la grabación completa y las une en un único vídeo horizontal. Permite indicar una duración objetivo de 5, 10, 15, 20, 30, 45 o 60 minutos.
- **Selección manual:** muestra una lista de momentos puntuados para incluir o excluir antes de montar el vídeo.

Los ajustes de silencios permiten configurar el umbral en dB, el silencio mínimo y el margen conservado. El detector analiza la pista de micrófono (pista 2 de OBS) y no el audio del juego. En grabaciones con una sola pista usa la primera disponible. La salida MP4 conserva las pistas de juego y micrófono separadas y sincronizadas con los mismos cortes. La resolución de origen se conserva; la tasa de fotogramas se fija a la tasa media reportada por FFprobe. En equipos compatibles, la edición usa NVDEC para decodificar y NVENC para codificar sin mover los fotogramas de vídeo a memoria del sistema. Si NVDEC no se puede usar con el archivo, reintenta por CPU; si NVENC falla, pasa a x264. La compilación de mejores momentos sigue usando puntuación heurística de transcripción, movimiento visual y energía de audio; no reconoce semánticamente choques, eliminaciones ni emociones.


## Ejecutable de Windows (0.6.1)

ShortsAI dispone de una compilación portable para Windows x64 generada mediante PyInstaller en modo carpeta (`onedir`). El paquete de publicación incluye la aplicación y las herramientas FFmpeg/FFprobe. No requiere instalar Python ni crear un entorno virtual.

1. Descarga `ShortsAI-Windows-x64.zip` desde [GitHub Releases](https://github.com/convellorYT/ShortsAI/releases/latest).
2. Extrae el ZIP completo en una carpeta donde tengas permisos de escritura (por ejemplo, `Documentos\ShortsAI`).
3. Ejecuta `ShortsAI.exe`. No muevas el EXE fuera de la carpeta extraída: necesita los archivos de `_internal` y `ffmpeg`.
4. Elige la carpeta de resultados en la ventana de ShortsAI; puedes seleccionar otra unidad para ahorrar espacio. La preferencia se mantiene al actualizar.

La compilación intenta utilizar CUDA si el equipo tiene un controlador NVIDIA compatible. En Windows, ShortsAI también busca cuBLAS 12 dentro de Ollama (si está instalado) para acelerar Faster-Whisper. Si no encuentra cuBLAS, pasa a CPU en modo int8 y la transcripción será más lenta.

En la versión ejecutable, pulsa **Actualizar ShortsAI** dentro de la aplicación. ShortsAI comprueba la última publicación, descarga el paquete y su checksum SHA-256, verifica la descarga y prepara la instalación. Después se cierra, un asistente externo sustituye la carpeta de la aplicación, conserva `resultados`, `backups`, `config_subtitulos.json`, `config_salida.json`, `modelos` y `cuda-libs`, y vuelve a abrir ShortsAI. La actualización comprueba que la nueva versión se mantenga abierta y después elimina las copias de seguridad antiguas; si no inicia, restaura la instalación previa. No tienes que descargar ni sustituir ZIP manualmente.

El flujo de GitHub Actions `.github/workflows/build-windows.yml` construye el ZIP en Windows. Se puede iniciar manualmente desde Actions o publicar una release creando un tag `v*`. La compilación solo se considera lista cuando el job termina correctamente y el ZIP se genera; además, cada versión debe probarse con vídeos reales en un equipo Windows.
