"""Comprobar el flujo de datos de FL Studio sin enviar mensajes MIDI."""

import math
from time import sleep, time

ORIGEN = "HARDWARE_CONTROLLER_CLOSED_LOOP"
EN_VIVO = "LIVE_DAW_CONNECTED"
EDAD_MAX_S = 3.0
PAUSA_S = 1.2


def _puerto(original):
    """El diagnóstico del MCP abre el puerto virtual bajo demanda."""
    try:
        informe = original.fl_health_check()
    except (AttributeError, OSError, RuntimeError, TypeError, ValueError):
        return None
    if not isinstance(informe, str):
        return None
    for linea in informe.splitlines():
        _, separador, estado = linea.partition("CoreMIDI Port:")
        if not separador:
            continue
        if estado.strip() == "OFFLINE":
            return False
        if estado.strip() == "ACTIVE ('Antigravity MCP Out')":
            # El puente original puede conservar un objeto de puerto cerrado.
            puerto = getattr(original, "_outport", None)
            return getattr(puerto, "closed", False) is not True
    return None


def _numero(valor):
    if type(valor) not in (int, float):
        return None
    try:
        return float(valor) if math.isfinite(valor) else None
    except OverflowError:
        return None


def _lectura(original):
    datos = original.fl_get_live_telemetry()
    ahora = time()
    if not isinstance(datos, dict):
        raise TypeError("Se esperaba un objeto de telemetría.")
    estado = datos.get("status")
    origen = datos.get("telemetry_source")
    marca = _numero(datos.get("timestamp"))
    return {
        "status": estado if isinstance(estado, str) else None,
        "telemetry_source": origen if isinstance(origen, str) else None,
        "timestamp": marca,
        "age_seconds": _numero(datos.get("age_seconds")),
        "edad_local_s": ahora - marca if marca is not None else None,
    }


def diagnosticar(original) -> dict:
    """Comprueba puerto y telemetría por separado. No modifica el proyecto."""
    puerto = _puerto(original)
    lecturas = []
    mensajes = []
    if puerto is None:
        mensajes.append(
            "Revisa el informe de fl_health_check para identificar el puerto MIDI."
        )
    elif not puerto:
        mensajes.append(
            "El puerto Antigravity MCP Out está inactivo. Comprueba python-rtmidi "
            "y ejecuta el MCP en el Mac de FL Studio."
        )

    def resultado(estado, mensaje, recibe=False):
        return {
            "estado": estado,
            "recibe_telemetria": recibe,
            "puerto_midi_activo": puerto,
            "entrega_comandos_verificada": False,
            "lecturas": lecturas,
            "mensajes": [mensaje, *mensajes],
        }

    try:
        lecturas.append(_lectura(original))
        if lecturas[0]["status"] == EN_VIVO:
            sleep(PAUSA_S)
            lecturas.append(_lectura(original))
    except (AttributeError, OSError, RuntimeError, TypeError, ValueError):
        return resultado(
            "ERROR_TELEMETRIA",
            "Falló la lectura. Comprueba fl_get_live_telemetry y repite.",
        )

    for lectura in lecturas:
        estado = lectura["status"]
        if estado == "DAW_OFFLINE":
            return resultado(
                estado,
                "El MCP no detecta FL Studio. Comprueba que esté abierto en el mismo Mac.",
            )
        if estado == "DAW_ONLINE_NO_CONTROLLER":
            return resultado(
                estado,
                "FL Studio está abierto. Activa Antigravity MCP Out como entrada MIDI "
                "y asigna Antigravity MCP Controller.",
            )
        if estado != EN_VIVO or lectura["telemetry_source"] != ORIGEN:
            return resultado(
                "ORIGEN_NO_VERIFICADO",
                "Revisa el estado y el origen de la telemetría del controlador.",
            )
        edades = (lectura["age_seconds"], lectura["edad_local_s"])
        if None in edades or min(edades) < 0:
            return resultado(
                "RELOJ_INVALIDO",
                "Falta una marca válida o está en el futuro. Revisa el reloj del Mac.",
            )
        if max(edades) > EDAD_MAX_S:
            return resultado(
                "TELEMETRIA_OBSOLETA",
                "Los datos superan los 3 segundos. Revisa el controlador y repite.",
            )
    if lecturas[1]["timestamp"] <= lecturas[0]["timestamp"]:
        return resultado(
            "TELEMETRIA_NO_AVANZA",
            "El reloj del controlador no avanzó. Revisa el script MIDI y repite.",
        )
    return resultado(
        "TELEMETRIA_ACTIVA" if puerto else "SOLO_TELEMETRIA",
        "Se reciben datos recientes de FL Studio. La entrega de órdenes MIDI queda sin probar.",
        recibe=True,
    )
