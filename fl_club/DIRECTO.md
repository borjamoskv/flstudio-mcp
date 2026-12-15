# Validar el enlace MIDI de FL Studio en macOS

Esta prueba abre una sesión MCP 2 y usa un puerto virtual de CoreMIDI. Permite distinguir una lectura pasiva del controlador de una prueba de ida y vuelta. Puedes usar una de las dos rutas siguientes. Usa un único proceso MCP con el puerto Antigravity MCP Out.

## Prueba autónoma

1. Cierra otros servidores de FL y guarda tu trabajo. Si vas a actualizar el controlador, cierra también FL Studio. Extrae el kit en una carpeta con permiso de escritura. Necesitas Python 3.12 o uv. La primera ejecución puede descargar Python y las dependencias de la prueba. No requiere pesos neuronales, FFmpeg ni una interfaz MIDI física.
2. Abre `fl_club/Validar_FL.command` o usa `bash fl_club/Validar_FL.command` desde la carpeta del kit. La instalación del controlador 8.1 es opcional. Escribe `instalar` para copiarlo a la carpeta de usuario. Si ya hay otro, el asistente guarda una copia con fecha y extensión `.bak`. Pulsa Intro para conservar el que tienes. Con un directorio de datos de FL personalizado utiliza `--hardware "/ruta/Settings/Hardware"`.
3. Deja abierta la ventana de la prueba. Abre FL Studio con un proyecto vacío. Selecciona **Options > MIDI settings** y habilita la entrada **Antigravity MCP Out**. En **Controller type** elige **Antigravity MCP Controller**. Si la entrada aún no aparece, vuelve a buscar dispositivos MIDI. Comprueba que la reproducción y la grabación estén detenidas.
4. Vuelve al asistente y pulsa Intro. `TELEMETRIA_ACTIVA` requiere un puerto abierto y dos muestras recientes con marcas que avanzan. Para verificar también la entrega, escribe `eco`. El controlador 8.1 consume cuatro mensajes de control reservados del canal 15 (CC 116 a 119). La prueba no cambia el mezclador, las notas ni el transporte. No asignes esos CC a otros dispositivos.
5. Busca `ECO_MIDI_VERIFICADO` y guarda `Validacion-FL-*.json` en la raíz del kit. Si algo falla, revisa el mensaje, corrige la asignación y repite. Escribe `salir` para guardar el diagnóstico incompleto. El cierre del asistente libera su puerto virtual. Para trabajar normalmente, arranca el MCP habitual con esta misma versión de controlador.

Para deshacer una actualización, cierra FL Studio y restaura la copia `.bak` con el nombre original `device_Antigravity_MCP.py`. Si no había controlador previo, retira únicamente la copia instalada por el asistente.

## Desde un MCP ya conectado

Llama a `fl_club_verificar_midi` sin argumentos para leer el estado. Con el controlador compatible y el transporte parado, usa `{"enviar_prueba": true}` para solicitar el eco. El diagnóstico comprueba que los cuatro valores devueltos coincidan con los enviados y que el controlador haya respondido después de iniciar la prueba. La duración indicada mide hasta la lectura del eco, incluyendo la espera de sondeo. No mide la latencia de audio.

- `SOLO_TELEMETRIA` indica que llegan datos pero falta el puerto del proceso actual.
- `SONDA_NO_DISPONIBLE` indica que falta la capacidad del controlador o la telemetría ha caducado.
- `SIN_ECO` indica que no se pudo comprobar la entrega. Revisa si hay otro servidor con el mismo nombre de puerto.
- `DAW_OFFLINE` también puede aparecer si el sistema no puede consultar AppleScript y no hay datos recientes. Revisa FL Studio en el equipo de escritorio.

La prueba opcional `FL_MCP_LIVE_MIDI=1 pytest -q tests/test_mcp_server.py::TestLiveFLStudio` comprueba el puerto y la telemetría sin enviar CC. Las pruebas ordinarias usan un puerto de memoria y no acreditan una conexión con FL Studio. La escucha en sala se documenta por separado.
