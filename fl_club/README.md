# FL-Club en el MCP nativo de FL Studio

El servidor principal registra trece herramientas con prefijo `fl_club_`. Arranca solo `mcp_server.py`. Si antes usabas el lanzador independiente de FL-Club, sustituye esa entrada por la del servidor nativo.

## Qué hace cada proceso

- [`fl_club_nueve`](nueve/README.md) compone y renderiza *Contraluz* a 126 BPM con nueve agentes. Entrega 14 pistas WAV, 12 partes MIDI, mezcla, máster y auditoría. Puede partir de PhraseLDM en CPU o de un MIDI propio.
- `fl_club_estado` revisa la versión del SDK, FFmpeg y la telemetría del DAW. `fl_club_rae` consulta el catálogo local de plugins. Una ficha de parámetros por sí sola no acredita una conexión al DAW.
- `fl_club_verificar_midi` comprueba la telemetría y, si lo solicitas, la ida y vuelta de cuatro mensajes de control. Consulta la [prueba de escritorio](DIRECTO.md).
- `fl_club_phrase` genera una secuencia MIDI con PhraseLDM condicionado por longitud y la decodifica con PhraseVAE. `fl_club_midi` separa los canales en archivos editables para FL Studio.
- `fl_club_balance` suma los WAV alineados del perfil tras ajustar ganancias. `fl_club_master` aplica DSP local. `fl_club_control` mide suma, sonoridad, pico y graves en mono.
- `fl_club_producir` agrupa balance, máster y revisión. `fl_club_swarm` añade análisis paralelos de graves, dinámica y referencia, un panel local de escucha y las huellas SHA-256.
- `fl_club_ito` prepara o ejecuta la transferencia de estilo de masterización de Sony y optimiza sus parámetros contra una referencia. Uso de investigación no comercial. Consulta [instalación y licencia](README-ITO.md).
- `fl_club_neural_swarm` ejecuta la generación MIDI y el procesamiento de una mezcla existente en paralelo. Devuelve cada estado por separado y guarda `neural.json`. La audición MIDI usa un piano eléctrico sintetizado localmente. Para incluir la idea en el máster, asígnale instrumentos, expórtala junto con el resto de pistas y procesa la nueva mezcla.

La mezcla se basa en los niveles RMS del perfil. [Diff2Mix](https://github.com/zys711/Diff2Mix) queda fuera del proceso hasta disponer de una implementación y pesos verificables. Las herramientas de archivos pueden ejecutarse con el DAW cerrado. No abren ni sobrescriben un FLP.

## Servidor

Ejemplo para Bash con Git, uv, FFmpeg en el PATH y un entorno nuevo. Ejecuta los comandos desde la raíz del proyecto. Se probaron Python 3.12 y los SDK MCP 1.30.0 y 2.3.0 con transporte estándar de entrada y salida.

```bash
export CLUB_BASE="$HOME/.local/share/fl-club"
export FL_CLUB_SESSION="$HOME/Music/FL Studio Bounces"
mkdir -p "$CLUB_BASE" "$FL_CLUB_SESSION"
uv venv --python 3.12 "$CLUB_BASE/server"
export CLUB_SERVER_PYTHON="$CLUB_BASE/server/bin/python"
uv pip install --python "$CLUB_SERVER_PYTHON" -r fl_club/requirements.txt "mcp==2.3.0"
```

Para usar la rama 1 del SDK, sustituye la versión del último comando por `mcp==1.30.0`. La mezcla local funciona sin PyTorch. Para ambos modelos prepara los dos entornos siguientes antes de iniciar el servidor.

## PhraseLDM y PhraseVAE en CPU

Se usa la implementación de [Ou y Wang](https://github.com/Sonata165/PhraseLDM_code/tree/6f4696ae3ee11d58d3ce45e338eabf3a47dd1450), con copias temporales que corrigen dos importaciones ausentes y la selección del dispositivo. El adaptador compara las huellas del código y de los pesos de [PhraseLDM](https://huggingface.co/LongshenOu/phrase-ldm-lencond), [PhraseVAE](https://huggingface.co/LongshenOu/phrase-vae) y su [tokenizador](https://huggingface.co/LongshenOu/phrase-vae-tokenizer). Revisa las condiciones de cada recurso antes de distribuir material.

```bash
export CLUB_PHRASE_REPO="$CLUB_BASE/phrase/repo"
export CLUB_PHRASE_WEIGHTS="$CLUB_BASE/phrase/weights"
export CLUB_PHRASE_PYTHON="$CLUB_BASE/phrase/env/bin/python"
git clone https://github.com/Sonata165/PhraseLDM_code.git "$CLUB_PHRASE_REPO"
git -C "$CLUB_PHRASE_REPO" checkout --detach 6f4696ae3ee11d58d3ce45e338eabf3a47dd1450
uv venv --python 3.12 "$CLUB_BASE/phrase/env"
uv pip install --python "$CLUB_PHRASE_PYTHON" torch==2.8.0 --index-url https://download.pytorch.org/whl/cpu
uv pip install --python "$CLUB_PHRASE_PYTHON" -r fl_club/requirements-phrase.txt
"$CLUB_PHRASE_PYTHON" - <<'PY'
import os
from pathlib import Path
from fl_club.generar_phrase import verificar_pesos
pesos = Path(os.environ["CLUB_PHRASE_WEIGHTS"])
verificar_pesos(pesos, sin_red=False)
verificar_pesos(pesos, sin_red=True)
PY
```

El ejemplo de PyTorch CPU es para Linux x86-64. En macOS instala el paquete de PyTorch correspondiente a tu arquitectura. A continuación prepara [ITO-Master](README-ITO.md) en su propio entorno. Las pruebas neuronales se realizaron en Linux con CPU. CUDA queda pendiente de prueba.

## Arranque y sesión

```bash
"$CLUB_SERVER_PYTHON" "$PWD/mcp_server.py"
```

En el cliente MCP usa como comando la ruta absoluta de `CLUB_SERVER_PYTHON` y como único argumento la ruta absoluta de `mcp_server.py`. Pasa las variables exportadas de sesión, modelos y caché al proceso, incluido el PATH con FFmpeg y SoX. Conserva los ejecutables dentro de cada entorno virtual. Para una prueba de CPU permite al menos 900 s de espera en el cliente y empieza por ocho compases. Con poca memoria ejecuta los modelos por separado. Los pesos se buscan localmente de forma predeterminada. `sin_red=false` habilita su descarga.

Usa rutas relativas a la sesión sin enlaces simbólicos. Indica un destino nuevo por tarea. Si la conexión se interrumpe, revisa la carpeta de salida antes de volver a ejecutar. Los procesos locales pueden seguir trabajando.

## Ejemplos con un cliente MCP inicializado

Exporta los WAV del mismo intervalo en FL Studio desde el mismo origen, con idéntica frecuencia y duración. Conserva los retornos que necesites sin duplicar subgrupos ni el máster. Colócalos en `Pistas` dentro de la sesión. Ajusta [perfil.json](perfil.json) a los nombres exactos, el intervalo de medida y los niveles relativos al bombo. Copia el perfil a la raíz de la sesión. Para probar ITO coloca una referencia WAV con permiso de uso en `Referencia.wav`.

```python
produccion = await session.call_tool("fl_club_swarm", arguments=dict(
    pistas="Pistas", perfil="perfil.json", destino="Club",
    bombo="01_Bombo.wav", bajo="02_Bajo.wav", referencia="Referencia.wav",
))
print(produccion.content)
```

Comprueba `Club/swarm.json` y escucha el premáster antes de usarlo de referencia o entrada. Con `mantener=True` se conservan los niveles relativos de los stems.

```python
estudio = await session.call_tool("fl_club_neural_swarm", arguments=dict(
    destino="Neural", mezcla="Club/Balance/Mezcla.wav", referencia="Referencia.wav",
    bpm=126, semilla=42, compases=48, pasos_phrase=1000, pasos_ito=5,
    cuda=False, sin_red=True,
))
print(estudio.content)
```

`Neural/Phrase` conserva la idea y las huellas, `Neural/Partes` contiene las pistas MIDI y `Neural/Audicion` la escucha de hasta 16 compases. La longitud solicitada es una condición generativa. Las colas de notas pueden superar el último compás. `Neural/ITO/auditoria.json` identifica la salida verificada a 44,1 kHz. Una rama fallida deja el resultado de la otra disponible. Revisa los errores y avisos incluso cuando la llamada al protocolo haya finalizado.

Compara a sonoridad igualada. La pérdida de ITO mide el ajuste de características. La pegada del bombo, el enmascaramiento por el bajo y la traducción a un sistema de club requieren escucha. El objetivo LUFS del DSP es orientativo y cede ante el margen de pico y la reducción máxima de ganancia.

## Verificación sin modelos

```bash
python scripts/tool_catalog.py --check
ruff check fl_club tests/club tests/test_club*.py
pytest -q tests/club tests/test_club*.py
```
