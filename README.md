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
- Análisis audiovisual multimodal ligero: actividad/movimiento visual entre fotogramas y energía/picos de audio, combinado con la transcripción para puntuar ventanas.
- Perfiles Gameplay y Vlog ponderan de forma distinta las señales visuales y de audio. Si hay poca voz, puede seleccionar candidatos usando las señales audiovisuales.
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

## Cómo funciona el análisis multimodal

ShortsAI combina tres fuentes: (1) transcripción y marcas de tiempo de Faster-Whisper, (2) actividad visual estimada comparando fotogramas muestreados a 1 fps y (3) energía/picos de audio medidos en bloques de medio segundo. Las ventanas se puntúan combinando estas señales; Gameplay da algo más de peso a la actividad visual y Vlog a la dinámica de audio. El análisis se ejecuta sobre toda la grabación y no requiere una API externa ni una clave.

**Limitación importante:** esta versión no reconoce semánticamente objetos o acciones concretas. No puede afirmar que un cambio visual sea un choque, una explosión, una eliminación o una expresión facial, ni clasificar si una voz expresa alegría o enfado. Detecta actividad y cambios audiovisuales que ayudan a priorizar momentos; la interpretación semántica avanzada requiere un modelo de visión/audio adicional. La selección por transcripción sigue aportando contexto lingüístico.

## Modos de edición horizontal (0.6.23)

- **Limpiar silencios del directo:** detecta tramos de silencio mediante FFmpeg `silencedetect`, conserva un margen configurable y concatena los tramos restantes manteniendo el vídeo en horizontal. Puede volver a transcribir el resultado y crear archivos ASS con estilo y SRT para Premiere, sincronizados con los cortes.
- **Mejores momentos horizontales:** puntúa ventanas de la grabación completa y las une en un único vídeo horizontal. Permite indicar una duración objetivo de 5, 10, 15, 20, 30, 45 o 60 minutos.
- **Selección manual:** muestra una lista de momentos puntuados para incluir o excluir antes de montar el vídeo.

Los ajustes de silencios permiten configurar el umbral en dB, el silencio mínimo y el margen conservado. El detector analiza la pista de micrófono (pista 2 de OBS) y no el audio del juego. En grabaciones con una sola pista usa la primera disponible. La salida MP4 conserva las pistas de juego y micrófono separadas y sincronizadas con los mismos cortes. La resolución de origen se conserva; la tasa de fotogramas se fija a la tasa media reportada por FFprobe. En equipos compatibles, la edición usa NVDEC para decodificar y NVENC para codificar sin mover los fotogramas de vídeo a memoria del sistema. Si NVDEC no se puede usar con el archivo, reintenta por CPU; si NVENC falla, pasa a x264. La compilación de mejores momentos sigue usando puntuación heurística de transcripción, movimiento visual y energía de audio; no reconoce semánticamente choques, eliminaciones ni emociones.


## Ejecutable de Windows (0.6.1)

ShortsAI dispone de una compilación portable para Windows x64 generada mediante PyInstaller en modo carpeta (`onedir`). El paquete de publicación incluye la aplicación y las herramientas FFmpeg/FFprobe. No requiere instalar Python ni crear un entorno virtual.

1. Descarga `ShortsAI-Windows-x64.zip` desde [GitHub Releases](https://github.com/convellorYT/ShortsAI/releases/latest).
2. Extrae el ZIP completo en una carpeta donde tengas permisos de escritura (por ejemplo, `Documentos\ShortsAI`).
3. Ejecuta `ShortsAI.exe`. No muevas el EXE fuera de la carpeta extraída: necesita los archivos de `_internal` y `ffmpeg`.
4. Los resultados y la configuración de subtítulos se guardan junto a la aplicación.

La compilación intenta utilizar CUDA si el equipo tiene los controladores y bibliotecas compatibles. Si no puede inicializar CUDA, Faster-Whisper pasa a CPU en modo int8; la transcripción será más lenta. Esta distribución no incluye los controladores NVIDIA ni las bibliotecas CUDA/cuDNN.

En la versión ejecutable, pulsa **Actualizar ShortsAI** dentro de la aplicación. ShortsAI comprueba la última publicación, descarga el paquete y su checksum SHA-256, verifica la descarga y prepara la instalación. Después se cierra, un asistente externo sustituye la carpeta de la aplicación, conserva `resultados`, `backups`, `config_subtitulos.json`, `modelos` y `cuda-libs`, y vuelve a abrir ShortsAI. Se conserva una copia de seguridad de la carpeta anterior por si fuera necesario recuperar archivos. No tienes que descargar ni sustituir ZIP manualmente.

El flujo de GitHub Actions `.github/workflows/build-windows.yml` construye el ZIP en Windows. Se puede iniciar manualmente desde Actions o publicar una release creando un tag `v*`. La compilación solo se considera lista cuando el job termina correctamente y el ZIP se genera; además, cada versión debe probarse con vídeos reales en un equipo Windows.
