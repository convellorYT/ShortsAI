# ShortsAI

Aplicación de escritorio para analizar grabaciones y generar clips verticales con subtítulos configurables.

## Funciones actuales

- Perfiles Automático, Gameplay, Vlog y General.
- Encuadre con webcam arriba/abajo o vídeo adaptado a vertical.
- Selección de duración y cantidad de clips.
- Editor de subtítulos: fuente, tamaño, colores, contorno, sombra, posición, fondo y estilo de animación.
- Transcripción y análisis del contenido hablado con Faster-Whisper y aceleración CUDA cuando el equipo la admite.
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

## Modos de edición horizontal (0.4.0)

- **Limpiar silencios del directo:** detecta tramos de silencio mediante FFmpeg `silencedetect`, conserva un margen configurable y concatena los tramos restantes manteniendo el vídeo en horizontal. Puede volver a transcribir el resultado y quemar subtítulos sincronizados.
- **Mejores momentos horizontales:** puntúa ventanas de la grabación completa y las une en un único vídeo horizontal. Permite indicar una duración objetivo de 5, 10, 15, 20, 30, 45 o 60 minutos.
- **Selección manual:** muestra una lista de momentos puntuados para incluir o excluir antes de montar el vídeo.

Los ajustes de silencios permiten configurar el umbral en dB, el silencio mínimo y el margen conservado. El detector se basa en el nivel del audio mezclado: música, ruido de fondo o un micrófono abierto pueden impedir que una pausa de voz se detecte como silencio. Revisa el resultado, especialmente en grabaciones con música. La compilación de mejores momentos sigue usando puntuación heurística de transcripción, movimiento visual y energía de audio; no reconoce semánticamente choques, eliminaciones ni emociones.
