# ITO-Master en CPU con FL Studio MCP

`fl_club_ito` procesa una mezcla estéreo y una referencia WAV exportadas desde FL Studio. Aplica la cadena de masterización del modelo `white_box` y, si se solicitan pasos, ajusta la representación de la referencia con `AudioFeatureLoss`. El procesamiento es local y se realiza fuera de FL Studio. Conserva los stems y el proyecto original para poder corregir la mezcla.

## Alcance y licencias

Este procedimiento se destina a investigación no comercial. El [código de Sony Research](https://github.com/SonyResearch/ITO-Master/tree/f8e7b819eca252a17825dc6ea9a15ff21f49b70f) de [Koo y colaboradores, ISMIR 2025](https://arxiv.org/abs/2506.16889) tiene licencia [CC BY-NC 4.0](https://github.com/SonyResearch/ITO-Master/blob/f8e7b819eca252a17825dc6ea9a15ff21f49b70f/LICENSE). Si compartes adaptaciones del código conserva la atribución, la licencia y el aviso de cambios. La [ficha del Space del autor](https://huggingface.co/spaces/jhtonyKoo/ITO-Master/blob/fd91575be2432523fd8da7ef8a1e1983b46a32f8/README.md) indica MIT para la demo. Esa etiqueta por sí sola no acredita una licencia comercial independiente para los [pesos](https://huggingface.co/spaces/jhtonyKoo/ITO-Master/tree/fd91575be2432523fd8da7ef8a1e1983b46a32f8/models) ni cambia la del código de Sony. Revisa los permisos de código, pesos y audio antes de cualquier uso comercial. [pymixconsole](https://github.com/csteinmetz1/pymixconsole/tree/49d86aeddfdd0b59c18830b02f63c98f721caf9d) usa la licencia MIT.

## Preparación en Linux x86-64

Se probó con Python 3.11.18, PyTorch 2.1.2 para CPU y SoX 14.4.2. Usa un entorno separado del servidor MCP y de PhraseLDM. En Debian o Ubuntu necesitarás `build-essential`, `pkg-config`, `sox`, `libsox-dev`, `libsox-fmt-all`, `libsndfile1`, `ffmpeg`, `curl`, `unzip` y `uv`. Los ejemplos usan Bash desde la raíz de este repositorio. La primera instalación descarga software y unos 368 MB de pesos. El entorno Python probado ocupó 1,3 GiB aparte de la caché.

Usa una carpeta nueva. Descarga y verifica las dos revisiones originales. Deja los archivos de Sony sin editar.

```bash
set -e
export ITO_BASE="$HOME/.local/share/fl-club/ito"
SONY=f8e7b819eca252a17825dc6ea9a15ff21f49b70f
MIX=49d86aeddfdd0b59c18830b02f63c98f721caf9d
mkdir -p "$(dirname "$ITO_BASE")"
mkdir "$ITO_BASE"
(
  cd "$ITO_BASE"
  curl -fsSL --retry 2 "https://codeload.github.com/SonyResearch/ITO-Master/zip/$SONY" -o sony.zip
  curl -fsSL --retry 2 "https://codeload.github.com/csteinmetz1/pymixconsole/zip/$MIX" -o pymixconsole.zip
  echo '74026e3aace82e52a483e3fa6719c111351b497cc26ed1461af7cd7ce88510c1  sony.zip' | sha256sum -c -
  echo '99006fac05f4f01299b0a11af77e4708a912c3345504966bf7008188152f536b  pymixconsole.zip' | sha256sum -c -
  unzip -q sony.zip
)
export CLUB_ITO_REPO="$ITO_BASE/ITO-Master-$SONY"
uv venv --python 3.11.18 "$ITO_BASE/env"
export CLUB_ITO_PYTHON="$ITO_BASE/env/bin/python"
uv pip install --python "$CLUB_ITO_PYTHON" --index https://download.pytorch.org/whl/cpu \
  torch==2.1.2+cpu torchaudio==2.1.2+cpu torchvision==0.16.2+cpu numpy==1.26.4
uv pip install --python "$CLUB_ITO_PYTHON" setuptools==71.1.0 wheel==0.48.0 Cython==3.0.12 pybind11==3.1.0
uv pip install --python "$CLUB_ITO_PYTHON" --no-build-isolation sox==1.5.0
CFLAGS="-Wno-error=incompatible-pointer-types" uv pip install --python "$CLUB_ITO_PYTHON" \
  --no-build-isolation -r fl_club/requirements-ito.txt "$ITO_BASE/pymixconsole.zip"
uv pip check --python "$CLUB_ITO_PYTHON"
```

En cada ejecución, [ito_fl.py](ito_fl.py) verifica `inference.py` y prepara una copia con los cambios de FL-Club. Al ejecutar se comprueban también `fxnorm_feat.npy` y las huellas SHA-256 de los dos pesos. La copia temporal del paquete difiere la importación de CLAP, innecesario para este objetivo. Los dos modelos se cargan con `weights_only=True` y `strict=True`. Sus parámetros permanecen congelados.

## Descargar una vez y verificar sin red

La función `verificar` usa el Space `jhtonyKoo/ITO-Master` en la revisión `fd91575be2432523fd8da7ef8a1e1983b46a32f8`. La primera llamada puede descargar los pesos. La segunda solo consulta la caché local. Ninguna requiere audio.

```bash
export HF_HOME="${HF_HOME:-$HOME/.cache/huggingface}"
export HF_HUB_CACHE="${HF_HUB_CACHE:-$HF_HOME/hub}"
export HF_HUB_DISABLE_TELEMETRY=1
verificar_ito() {
  "$CLUB_ITO_PYTHON" - <<'PY'
import os
from pathlib import Path
from fl_club.ito_fl import prepare, verificar

repo = Path(os.environ["CLUB_ITO_REPO"])
prepare(repo / "inference.py")
for nombre, ruta in verificar(repo, sin_red=os.environ["HF_HUB_OFFLINE"] == "1").items():
    print(nombre, Path(ruta).stat().st_size, "bytes verificados")
PY
}
HF_HUB_OFFLINE=0 verificar_ito
export HF_HUB_OFFLINE=1
verificar_ito
```

Se esperan `mastering_effects_encoder.pt` de 325 749 562 bytes y `white_box_converter.pt` de 42 277 602 bytes. Para trasladar la caché a otro equipo conserva el directorio completo `$HF_HUB_CACHE/spaces--jhtonyKoo--ITO-Master`, incluidos los enlaces de `snapshots` a `blobs`. Repite la verificación sin red en el destino. Si falla, revisa la ubicación y la revisión antes de procesar audio.

## Ejecutar desde el MCP

Coloca `Mezcla.wav` y `Referencia.wav` en una carpeta de sesión existente sin enlaces simbólicos. Prueba primero con dos fragmentos estéreo de igual duración a 44,1 kHz. Configura la ruta de sesión según tu equipo.

```bash
export FL_CLUB_SESSION="$HOME/Music/FL Studio Bounces"
export OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 NUMBA_NUM_THREADS=2
```

Inicia el servidor MCP en su propio entorno. Si lo inicia un cliente gráfico, copia en su configuración los valores absolutos de `CLUB_ITO_REPO`, `CLUB_ITO_PYTHON`, `FL_CLUB_SESSION`, `HF_HOME` y `HF_HUB_CACHE`, junto con las variables de hilos y de modo sin conexión. `HF_HUB_OFFLINE=1` afecta también a otras herramientas del mismo proceso que usen Hugging Face.

En un cliente Python con una sesión MCP inicializada, esta llamada solicita cinco pasos en CPU.

```python
resultado = await session.call_tool(
    "fl_club_ito",
    arguments=dict(
        mezcla="Mezcla.wav",
        referencia="Referencia.wav",
        destino="ITO/Prueba01",
        pasos=5,
        ejecutar=True,
        cuda=False,
        sin_red=True,
    ),
)
print(resultado.content)
```

El MCP usa `sin_red=True` por defecto. Con `ejecutar=False`, valor predeterminado, solo se preparan la copia y los argumentos. Usa una carpeta de destino nueva para cada intento, incluida la preparación. `pasos=0` aplica solo la transferencia inicial. La optimización requiere dos o más pasos.

## Interpretar los resultados

- `club_init.wav` contiene la transferencia inicial. Con optimización, `club_ito_best.wav` corresponde al paso de menor pérdida.
- `pesos.json` registra la revisión y las huellas. `perdidas.json` y `predicted_params_best.txt` documentan el mínimo cuando se optimiza.
- Los WAV son estéreo a 44,1 kHz en coma flotante de 32 bits. Se desactiva la normalización opcional a −14 LUFS. Mide sonoridad y pico real antes de escuchar e iguala la sonoridad para comparar. Revisa la suma mono del grave y la pegada del bombo. Una pérdida menor no demuestra una mejora audible.

Como referencia, ocho compases a 126 BPM (15,24 s) con cinco pasos y dos hilos tardaron unos 86 s y alcanzaron unos 3,7 GiB de memoria residente en la prueba de CPU. Deja margen adicional para el servidor y el sistema. El consumo puede crecer considerablemente con la duración y el número de pasos. Ajusta el tiempo de espera del cliente a la duración del proceso.
