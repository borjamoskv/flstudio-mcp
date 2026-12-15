"""Enlace MCP y controlador real con módulos del DAW simulados en memoria."""

import asyncio
import importlib
import importlib.util
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
server = importlib.import_module("mcp_server")
directo = importlib.import_module("fl_club.directo")
estado_fl = importlib.import_module("fl_club.estado_fl")
probar_mac = importlib.import_module("fl_club.probar_mac")


@pytest.fixture
def enlace(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("controlador", probar_mac.FUENTE)
    controlador = importlib.util.module_from_spec(spec)
    with monkeypatch.context() as entorno:
        for nombre in [
            "mixer",
            "channels",
            "patterns",
            "general",
            "ui",
            "device",
            "plugins",
        ]:
            entorno.setitem(sys.modules, nombre, SimpleNamespace())
        entorno.setitem(sys.modules, "midi", SimpleNamespace(MIDI_CONTROLCHANGE=176))
        transporte = SimpleNamespace(isPlaying=lambda: False, isRecording=lambda: False)
        entorno.setitem(sys.modules, "transport", transporte)
        spec.loader.exec_module(controlador)
    ruta = tmp_path / "telemetria.json"
    controlador.TELEMETRY_PATH = str(ruta)
    controlador.UpdateTelemetry(force=True)
    monkeypatch.setattr(
        server,
        "Path",
        lambda path: (
            ruta if str(path) == "/tmp/antigravity_fl_telemetry.json" else Path(path)
        ),
    )
    monkeypatch.setattr(
        estado_fl, "sleep", lambda _: controlador.UpdateTelemetry(force=True)
    )
    mensajes = []

    def enviar(msg):
        status, cc, valor = msg.bytes()
        mensajes.append((status, cc, valor))
        evento = SimpleNamespace(handled=False, status=status, data1=cc, data2=valor)
        controlador.OnMidiMsg(evento)
        assert evento.handled

    monkeypatch.setattr(server, "_outport", SimpleNamespace(closed=False, send=enviar))
    return controlador, mensajes


def test_ida_y_vuelta(enlace):
    controlador, mensajes = enlace
    informe = asyncio.run(server.fl_club_verificar_midi())
    assert informe["estado"] == "TELEMETRIA_ACTIVA"
    assert not informe["eco_recibido"] and mensajes == []
    resultado = asyncio.run(server.fl_club_verificar_midi(True))
    assert resultado["estado"] == "ECO_MIDI_VERIFICADO"
    assert resultado["entrega_comandos_verificada"] and resultado["eco_recibido"]
    assert [(s, c) for s, c, v in mensajes] == [(190, c) for c in range(116, 120)]
    assert controlador._last_probe["values"] == [v for _, _, v in mensajes]


@pytest.mark.parametrize("funcion", ["isPlaying", "isRecording"])
def test_no_interrumpir_transporte(enlace, funcion):
    controlador, mensajes = enlace
    setattr(controlador.transport, funcion, lambda: True)
    resultado = directo.verificar(server, True)
    assert resultado["estado"] == "TRANSPORTE_ACTIVO_O_DESCONOCIDO"
    assert not mensajes


def test_controlador_antiguo(enlace):
    controlador, mensajes = enlace
    del controlador.transport.isRecording
    assert directo.verificar(server, True)["estado"] == "SONDA_NO_DISPONIBLE"
    assert not mensajes


@pytest.mark.parametrize(
    "secuencia",
    [(116, 117, 119), (117, 118, 119), (116, 117, 118), (116, 118, 117, 119)],
)
def test_respuesta_incompleta(enlace, secuencia):
    controlador, _ = enlace
    for cc in secuencia:
        controlador._receive_probe(cc, 99)
    assert controlador._last_probe is None


def test_no_aceptar_eco_anterior(enlace):
    controlador, _ = enlace
    for cc in range(116, 120):
        controlador._receive_probe(cc, 1)
    lectura = server.fl_get_live_telemetry()
    assert not directo._eco(lectura, [1] * 4, time.time() + 1)
    assert not directo._eco(lectura, [2] * 4, lectura["timestamp"] - 1)
    assert not directo._eco(
        {**lectura, "age_seconds": 5}, [1] * 4, lectura["timestamp"] - 1
    )


def test_sin_eco(enlace, monkeypatch):
    envio = Mock()
    monkeypatch.setattr(server._outport, "send", envio)
    reloj = SimpleNamespace(time=time.time, monotonic=Mock(side_effect=[0, 5]))
    monkeypatch.setattr(directo, "time", reloj)
    informe = directo.verificar(server, True)
    assert envio.call_count == 4 and informe["sonda_enviada"]
    assert informe["estado"] == "SIN_ECO" and not informe["entrega_comandos_verificada"]


def test_instalar_con_respaldo(tmp_path, monkeypatch):
    actual = tmp_path / "AntigravityMCP" / probar_mac.FUENTE.name
    actual.parent.mkdir()
    actual.write_text("# anterior")
    monkeypatch.setattr("builtins.input", lambda _: "")
    probar_mac._instalar(tmp_path)
    assert actual.read_text() == "# anterior"
    monkeypatch.setattr("builtins.input", lambda _: "instalar")
    probar_mac._instalar(tmp_path)
    probar_mac._instalar(tmp_path)
    assert actual.read_bytes() == probar_mac.FUENTE.read_bytes()
    assert [c.read_text() for c in actual.parent.glob("*.bak")] == ["# anterior"]
