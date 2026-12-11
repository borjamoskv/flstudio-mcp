# FL Studio MCP

Servidor local de FastMCP para controlar el transporte y el mezclador de FL Studio mediante MIDI, generar secuencias y procesar audio. El cliente se conecta por entrada y salida estándar (`stdio`).

[Catálogo de herramientas](docs/tools.md) · [Código del servidor](mcp_server.py) · [Historial de Actions](https://github.com/borjamoskv/flstudio-mcp/actions) · [Licencia](LICENSE)

## Primer arranque en macOS

Usa un entorno virtual con Python 3.11 o posterior. El siguiente comando instala el servidor MCP y el soporte MIDI básico. FastMCP debe estar disponible en el paquete `mcp`. Algunas herramientas requieren componentes adicionales al invocarlas. Por ejemplo, `fl_balag_omega_produce` depende de `c5_music_schema` y `balag_omega_engine`, que no se distribuyen en este repositorio.

```bash
git clone https://github.com/borjamoskv/flstudio-mcp.git
cd flstudio-mcp
python3 -m venv .venv
.venv/bin/python -m pip install "mcp>=1.9.4,<2" mido python-rtmidi
.venv/bin/python mcp_server.py
```

El servidor espera mensajes de un cliente MCP. Para que el cliente inicie su propia instancia, detén la prueba manual. Sustituye ambas rutas de ejemplo por rutas absolutas locales en la configuración del cliente.

```json
{
  "mcpServers": {
    "flstudio": {
      "command": "/ruta/al/proyecto/.venv/bin/python",
      "args": ["/ruta/al/proyecto/mcp_server.py"]
    }
  }
}
```

El módulo crea una carpeta de exportación en Música al arrancar. Revisa las rutas locales de carga y las herramientas que autorizas. Algunas escriben archivos, ejecutan procesos o envían órdenes a una sesión abierta.

## Comprobar el puente

1. Instala el [script de controlador](hardware/device_Antigravity_MCP.py) en la carpeta de datos de usuario de FL Studio. El diagnóstico busca `Settings/Hardware/AntigravityMCP/device_Antigravity_MCP.py` en la ubicación predeterminada de macOS.
2. Invoca `fl_health_check` desde el cliente para abrir el puerto virtual y comprobar la aplicación y los scripts locales. Mantén el servidor en ejecución.
3. En los ajustes MIDI de FL Studio, activa **Antigravity MCP Out** como entrada y selecciona **Antigravity MCP Controller**.
4. En una copia de prueba del proyecto, llama a `fl_set_tempo` con `{"bpm": 104}`. Comprueba en la interfaz de FL Studio que el tempo cambió. Un envío MIDI correcto por sí solo no confirma la recepción en el DAW.

| Operación | Función | Ejemplo de argumentos |
| --- | --- | --- |
| Detener transporte | `fl_transport_control` | `{"action": "stop"}` |
| Ajustar nivel | `fl_set_mixer_volume` | `{"track_id": 1, "volume": 0.7}` |
| Generar un ritmo euclídeo | `fl_generate_euclidean_rhythm` | `{"pulses": 5, "steps": 16, "bars": 8, "bpm": 104}` |

## Verificar el catálogo sin abrir el DAW

El [índice generado](docs/tools.md) enumera las declaraciones estáticas del servidor e identifica los argumentos obligatorios y opcionales. Usa `tools/list` en la sesión MCP para comprobar qué herramientas expone realmente el proceso.

```bash
python3 scripts/tool_catalog.py --check
python3 -m unittest discover -s tests -p 'test_tool_catalog.py'
```

Si cambias las declaraciones, regenera el índice con `python3 scripts/tool_catalog.py`. El generador usa la biblioteca estándar de Python y analiza el árbol sintáctico sin importar el servidor.

## Licencia y material de producción

El archivo [LICENSE](LICENSE) establece un régimen de licencia dual con condiciones diferenciadas para usos comerciales y no comerciales. Revisa el texto completo antes de reutilizar o distribuir el proyecto. Comprueba los permisos de cada muestra y pieza audiovisual por separado.

La [guía de exportación](docs/source-export.md) permite obtener un ZIP del puente sin el material de vídeo e identifica los siete programas que lo necesitan. Para trabajar solo con el catálogo basta con el archivo del servidor, el generador y la documentación.

[Política de seguridad](SECURITY.md) · [Criterios de validación](AGENTS.md)
