"""Límite de sesión, reserva de salidas y procesos de FL-Club."""

import asyncio
import json
import math
import os
import shutil
import subprocess
import sys
from contextlib import contextmanager, nullcontext
from importlib.metadata import version
from pathlib import Path
from threading import Lock

from .estado_fl import diagnosticar

SDK = version("mcp")
PRINCIPAL = int(SDK.split(".")[0])
if PRINCIPAL == 2:
    from mcp.server import MCPServer as FastMCP
    from mcp.server.mcpserver.exceptions import ToolError as ErrorDeUso
else:
    from mcp.server.fastmcp import FastMCP
    from mcp.server.fastmcp.exceptions import ToolError as ErrorDeUso

__all__ = [
    "SDK",
    "ErrorDeUso",
    "FastMCP",
    "estado",
    "get",
    "inside",
    "run",
    "verificar_midi",
]


TOOLS = Path(__file__).resolve().parent


def _ruta(base, nombre):
    """Admite rutas de sesión sin seguir enlaces, incluidos los de destino rotos."""
    if not nombre.strip() or "\0" in nombre:
        raise ErrorDeUso("Se requiere una ruta válida en la sesión.")
    ruta = base / nombre
    if not ruta.is_relative_to(base) or ".." in ruta.parts:
        raise ErrorDeUso("Usa rutas contenidas en la carpeta de la sesión.")
    actual = base
    for parte in ruta.relative_to(base).parts:
        actual = actual / parte
        if actual.is_symlink():
            raise ErrorDeUso(
                "Usa archivos y carpetas de la sesión sin enlaces simbólicos."
            )
    return ruta


@contextmanager
def _reservar(destino):
    """Reserva entre procesos. El hilo conserva la reserva si el cliente se desconecta."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    bloqueo = destino.with_name(f".fl-club-{destino.name}.lock")
    try:
        bloqueo.touch(exist_ok=False)
    except FileExistsError as exc:
        raise ErrorDeUso(
            "Destino reservado por otro trabajo. Elige otra carpeta."
        ) from exc
    try:
        if os.path.lexists(destino):
            raise ErrorDeUso("Elige otro destino. Se conserva la carpeta existente.")
        yield
    finally:
        bloqueo.unlink(missing_ok=True)


def _sin_duplicados(pares):
    objeto = dict(pares)
    if len(objeto) != len(pares):
        raise ErrorDeUso("Hay claves repetidas en el perfil.")
    return objeto


def _numero(valor):
    return type(valor) in (float, int) and math.isfinite(valor)


def _validar_perfil(pistas, perfil, bombo=None, bajo=None, *, control=False):
    """Comprueba nombres y valores antes de lanzar el proceso de audio."""
    if not perfil.is_file() or not pistas.is_dir():
        raise ErrorDeUso("Comprueba la ruta del perfil y la carpeta de pistas.")
    try:
        data = json.loads(
            perfil.read_text(encoding="utf-8-sig"), object_pairs_hook=_sin_duplicados
        )
    except (ValueError, RecursionError) as exc:
        raise ErrorDeUso("El perfil debe ser JSON válido en UTF-8.") from exc
    nombres = data.get("pistas") if isinstance(data, dict) else None
    if not isinstance(nombres, dict) or not nombres:
        raise ErrorDeUso(
            "Indica las pistas como un diccionario de nombres WAV en el perfil."
        )
    if bombo is not None and (
        bombo == bajo or bombo not in nombres or bajo not in nombres
    ):
        raise ErrorDeUso("Bombo y bajo deben ser dos nombres WAV distintos del perfil.")
    vistos = set()
    for nombre, nivel in nombres.items():
        if (
            Path(nombre).name != nombre
            or Path(nombre).suffix.lower() != ".wav"
            or "\\" in nombre
        ):
            raise ErrorDeUso("Usa nombres WAV sin subcarpetas en el perfil.")
        ruta = _ruta(pistas, nombre)
        # El control conserva el informe estructurado de archivos ausentes o dañados.
        if control and not ruta.is_file():
            continue
        if not ruta.is_file() or (not control and not _numero(nivel)):
            raise ErrorDeUso(
                f"Comprueba el archivo WAV y su objetivo de nivel ({nombre})."
            )
        st = ruta.stat()
        clave = st.st_dev, st.st_ino
        if clave in vistos:
            raise ErrorDeUso("Dos pistas del perfil corresponden al mismo archivo.")
        vistos.add(clave)
    if not control:
        ancla = data.get("ancla")
        if not isinstance(ancla, str) or nombres.get(ancla) != 0:
            raise ErrorDeUso(
                "El ancla del perfil debe ser una pista con objetivo 0 dB."
            )
        if not all(
            _numero(data.get(k)) for k in ("inicio_s", "duracion_s", "limite_db")
        ) or not (
            data["inicio_s"] >= 0
            and data["duracion_s"] > 0
            and 0 <= data["limite_db"] <= 6
        ):
            raise ErrorDeUso(
                "Revisa el tramo de medida y el límite de 0 a 6 dB del perfil."
            )


_acceso_midi = Lock()


def session():
    value = os.environ.get("FL_CLUB_SESSION")
    carpeta = (
        Path(value).expanduser()
        if value
        else Path.home() / "Music" / "FL Studio Bounces"
    )
    if not carpeta.is_dir():
        raise ErrorDeUso("FL_CLUB_SESSION debe apuntar a una carpeta existente.")
    return carpeta.resolve()


def inside(name):
    return _ruta(session(), name)


async def estado(original):
    def estado_midi():
        with _acceso_midi:
            return diagnosticar(original)

    return {
        "extension": "FL-Club 2.2",
        "sdk_mcp": SDK,
        "ffmpeg_disponible": bool(shutil.which("ffmpeg")),
        **await asyncio.to_thread(estado_midi),
    }


async def run(
    script, entradas, destino, *opciones, validar=None, python=sys.executable
):
    """Mantener la validación y la ejecución del proceso fuera del bucle de MCP."""

    def trabajo():
        base = session()
        salida = inside(destino) if destino is not None else None
        if salida == base:
            raise ErrorDeUso("Elige una carpeta nueva dentro de la sesión.")
        args = [*entradas, *([salida] if salida else []), *opciones]
        cmd = [str(python), str(TOOLS / script), *map(str, args)]
        try:
            if validar:
                _validar_perfil(*validar, control=salida is None)
            with _reservar(salida) if salida else nullcontext():
                proc = subprocess.run(
                    cmd,
                    check=False,
                    cwd=base,
                    capture_output=True,
                    text=True,
                    errors="replace",
                )
        except (OSError, OverflowError) as exc:
            raise ErrorDeUso(
                "Revisa las rutas, los permisos y los valores del perfil."
            ) from exc
        if proc.returncode:
            lineas = proc.stderr.strip().splitlines()
            if script in {"generar_phrase.py", "ito_fl.py"}:
                raise ErrorDeUso(
                    "El adaptador del modelo falló. Revisa las variables, los pesos y su entorno Python."
                )
            detalle = (
                lineas[-1]
                if lineas
                else "Comprueba los archivos de entrada y el destino."
            )
            raise ErrorDeUso(detalle[:420])
        return proc.stdout

    return await asyncio.to_thread(trabajo)


def get(label):
    value = os.environ.get(label)
    if not value:
        raise ErrorDeUso("Falta configurar " + label)
    path = Path(value).expanduser().absolute()
    if label.endswith("_PYTHON"):
        # Resolver el enlace bin/python de un venv puede cambiar sus paquetes.
        if not path.is_file() or not os.access(path, os.X_OK):
            raise ErrorDeUso("Revisa el intérprete de " + label)
    elif not path.is_dir():
        raise ErrorDeUso("Revisa la carpeta de " + label)
    return path


async def verificar_midi(original, enviar_prueba=False):
    """Comparte el bloqueo con el diagnóstico para no cruzar dos comprobaciones."""
    from .directo import verificar

    def ejecutar():
        with _acceso_midi:
            return verificar(original, enviar_prueba)

    return {
        "extension": "FL-Club 2.2",
        "sdk_mcp": SDK,
        **await asyncio.to_thread(ejecutar),
    }
