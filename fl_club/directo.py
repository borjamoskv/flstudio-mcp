"""Prueba de ida y vuelta con el puerto virtual del propio proceso y FL Studio."""

import secrets
import time

import mido

from .estado_fl import EDAD_MAX_S, EN_VIVO, ORIGEN, diagnosticar

PROTOCOLO = "cc116-119-v1"


def _vigente(datos, ahora):
    if not isinstance(datos, dict):
        return False
    marca, edad = datos.get("timestamp"), datos.get("age_seconds")
    return (
        datos.get("status") == EN_VIVO
        and datos.get("telemetry_source") == ORIGEN
        and datos.get("probe_protocol") == PROTOCOLO
        and type(marca) in (float, int)
        and type(edad) in (float, int)
        and 0 <= edad <= EDAD_MAX_S
        and 0 <= ahora - marca <= EDAD_MAX_S
    )


def _eco(datos, valores, inicio):
    if not _vigente(datos, time.time()):
        return False
    respuesta = datos.get("last_probe")
    if not isinstance(respuesta, dict):
        return False
    marca = respuesta.get("timestamp")
    return (
        type(marca) in (int, float)
        and inicio <= marca <= datos["timestamp"]
        and respuesta.get("values") == valores
    )


def verificar(original, enviar_prueba=False):
    """El diagnóstico pasivo nunca confirma la recepción de mensajes de salida."""
    informe = diagnosticar(original)
    informe.update(sonda_enviada=False, eco_recibido=False)
    if not enviar_prueba or informe["estado"] != "TELEMETRIA_ACTIVA":
        return informe

    def terminar(estado, mensaje):
        informe["estado"] = estado
        informe["mensajes"] = [mensaje]
        return informe

    try:
        datos = original.fl_get_live_telemetry()
        if not _vigente(datos, time.time()):
            return terminar(
                "SONDA_NO_DISPONIBLE",
                "Comprueba la telemetría y activa el controlador compatible con cc116-119-v1.",
            )
        informe["controlador"] = datos.get("version")
        if (
            datos.get("is_playing") is not False
            or datos.get("is_recording") is not False
        ):
            return terminar(
                "TRANSPORTE_ACTIVO_O_DESCONOCIDO",
                "Detén la reproducción y la grabación antes de la prueba.",
            )
        puerto = original.get_midi_port()
        if puerto is None or puerto.closed:
            return terminar("SIN_PUERTO", "Comprueba el puerto Antigravity MCP Out.")
        valores = [secrets.randbelow(128) for _ in range(4)]
        inicio = time.time()
        reloj = time.monotonic()
        for cc, valor in enumerate(valores, 116):
            puerto.send(
                mido.Message("control_change", channel=14, control=cc, value=valor)
            )
        informe["sonda_enviada"] = True
        while time.monotonic() - reloj < 3.0:
            lectura = original.fl_get_live_telemetry()
            if _eco(lectura, valores, inicio):
                informe.update(
                    eco_recibido=True,
                    entrega_comandos_verificada=True,
                    tiempo_hasta_lectura_ms=round((time.monotonic() - reloj) * 1000, 1),
                    marca_eco=lectura["last_probe"]["timestamp"],
                )
                return terminar(
                    "ECO_MIDI_VERIFICADO",
                    "El controlador devolvió los cuatro valores. La prueba cubre el enlace MIDI y la telemetría. El audio requiere una escucha aparte.",
                )
            time.sleep(0.08)
    except (OSError, RuntimeError, TypeError, AttributeError, ValueError):
        return terminar(
            "ERROR_DE_ENLACE", "Revisa el puerto y la telemetría y repite la prueba."
        )
    return terminar(
        "SIN_ECO",
        "No llegó el eco esperado. Revisa la entrada asignada en FL y cierra otros servidores MIDI.",
    )
