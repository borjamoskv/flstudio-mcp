"""Comprobación local de FL Studio por MCP 2. Ejecuta python -m fl_club.probar_mac."""

import argparse
import asyncio
import hashlib
import json
import shutil
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
FUENTE = RAIZ / "hardware" / "device_Antigravity_MCP.py"
HARDWARE = Path.home() / "Documents/Image-Line/FL Studio/Settings/Hardware"


def _fecha():
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")


def _instalar(hardware):
    destino = hardware / "AntigravityMCP" / FUENTE.name
    if destino.is_symlink() or destino.parent.is_symlink():
        raise ValueError("Revisa los enlaces de la carpeta de controladores.")
    if destino.is_file() and FUENTE.read_bytes() == destino.read_bytes():
        print("El controlador ya está actualizado.")
        return
    print(f"Controlador de FL Studio en {destino}")
    print(
        "Cierra FL Studio antes de copiarlo. Si existe otro, se guardará una copia de respaldo."
    )
    if (
        input("Escribe instalar para copiarlo o pulsa Intro para omitirlo. ")
        .strip()
        .lower()
        != "instalar"
    ):
        return
    destino.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destino.parent) as tmp:
        nuevo = Path(tmp) / FUENTE.name
        shutil.copyfile(FUENTE, nuevo)
        if destino.exists():
            copia = destino.with_name(f"{destino.name}.{_fecha()}.bak")
            shutil.copy2(destino, copia)
            print(f"Respaldo en {copia}")
        nuevo.replace(destino)


async def _probar(pasivo):
    from mcp import Client, StdioServerParameters

    servidor = StdioServerParameters(
        command=sys.executable, args=[str(RAIZ / "mcp_server.py")]
    )
    async with Client(servidor, read_timeout_seconds=45) as cliente:

        async def leer(enviar):
            res = await cliente.call_tool(
                "fl_club_verificar_midi", {"enviar_prueba": enviar}
            )
            if res.is_error or not res.structured_content:
                raise RuntimeError(
                    "Falló la comunicación con la herramienta de diagnóstico."
                )
            datos = res.structured_content
            print(datos["estado"])
            for mensaje in datos["mensajes"]:
                print(mensaje)
            return datos

        resultado = await leer(False)
        if not pasivo:
            print(
                "Abre FL Studio con un proyecto vacío. Detén la reproducción y la grabación."
            )
            print("En Options > MIDI settings, activa Antigravity MCP Out como entrada")
            print("y elige Antigravity MCP Controller. Mantén esta ventana abierta.")
            while not resultado["eco_recibido"]:
                respuesta = (
                    (
                        await asyncio.to_thread(
                            input,
                            "Intro vuelve a leer. Escribe eco para enviar cuatro CC de prueba o salir para terminar. ",
                        )
                    )
                    .strip()
                    .lower()
                )
                if respuesta == "salir":
                    break
                resultado = await leer(respuesta == "eco")
        return {
            "utc": _fecha(),
            "sistema": sys.platform,
            "protocolo_mcp": str(cliente.protocol_version),
            "sha256_controlador_del_kit": hashlib.sha256(
                FUENTE.read_bytes()
            ).hexdigest(),
            "resultado": resultado,
            "escucha_sala": "PENDIENTE",
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--solo-estado", action="store_true", help="Sin instalación ni envío de CC."
    )
    parser.add_argument(
        "--hardware",
        type=Path,
        default=HARDWARE,
        help="Carpeta Settings/Hardware de FL Studio.",
    )
    args = parser.parse_args()
    if not args.solo_estado:
        if sys.platform != "darwin":
            parser.error(
                "La prueba interactiva requiere macOS. Usa --solo-estado para diagnóstico."
            )
        _instalar(args.hardware.expanduser())
    informe = asyncio.run(_probar(args.solo_estado))
    destino = Path.cwd() / f"Validacion-FL-{informe['utc']}.json"
    with destino.open("x", encoding="utf-8") as salida:
        json.dump(informe, salida, ensure_ascii=False, indent=2, allow_nan=False)
    print(f"Informe local en {destino}")
    return (
        0
        if informe["resultado"][
            "eco_recibido" if not args.solo_estado else "recibe_telemetria"
        ]
        else 1
    )


if __name__ == "__main__":
    sys.exit(main())
