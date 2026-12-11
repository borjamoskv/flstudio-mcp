# Exportar las fuentes del puente MIDI y MCP

Desde la raíz, elige una revisión que incluya el catálogo, esta guía y la regla de exportación. El siguiente ejemplo genera un ZIP de fuentes con una lista cerrada de archivos. Comprueba sus rutas antes de compartirlo.

```bash
set -eu
revision="$(git rev-parse --verify HEAD)"
output="$(mktemp -d)/flstudio-mcp-${revision}.zip"
git archive --format=zip --prefix=flstudio-mcp/ --output="$output" "$revision" -- \
  mcp_server.py hardware/device_Antigravity_MCP.py README.md LICENSE AGENTS.md \
  SECURITY.md docs/tools.md docs/source-export.md scripts/tool_catalog.py \
  tests/test_tool_catalog.py
python3 -m zipfile -t "$output"
python3 -m zipfile -l "$output"
printf '%s\n' "$output"
```

El ZIP permite consultar el código y comprobar el catálogo. Para usarlo, instala las dependencias del [README](../README.md) y configura el controlador MIDI. Algunas funciones dependen de scripts, módulos y medios externos al paquete. Comprueba cada función que vayas a utilizar en un proyecto de prueba.

## Cuándo usar el repositorio completo

La regla de `.gitattributes` excluye la carpeta raíz `remotion-video/` de una exportación completa con `git archive`. La regla no modifica los clones, el historial ni los permisos de acceso. Si necesitas el entorno de producción audiovisual, conserva una copia completa de la revisión correspondiente. Los siguientes consumidores tienen referencias a la carpeta y pueden fallar si falta.

- `scripts/fetch_media_clips.py`
- `scripts/generate_crocodile_json.py`
- `scripts/generate_narrative_json.py`
- `scripts/generate_ucvh_json.py`
- `scripts/render_master_audio_wav.py`
- `scripts/sync_labs_orchestrator.py`
- `ucvh_pipeline/pipeline.js`

Antes de trasladar los medios, verifica las copias con hashes, adapta las rutas de los consumidores y prueba una restauración. El material audiovisual requiere su propia revisión de derechos.
