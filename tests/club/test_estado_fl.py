"""El diagnóstico solo debe consultar la salud del MCP y el estado de FL."""

import json
from types import SimpleNamespace
from unittest.mock import Mock, call

import estado_fl
import pytest

ACTIVO = "✅ CoreMIDI Port: ACTIVE ('Antigravity MCP Out')"
APAGADO = "❌ CoreMIDI Port: OFFLINE\n✅ Centralized Music: ACTIVE (/ruta)"


def viva(t, **cambios):
    return {
        "status": "LIVE_DAW_CONNECTED",
        "telemetry_source": "HARDWARE_CONTROLLER_CLOSED_LOOP",
        "timestamp": t,
        "age_seconds": 0.1,
        **cambios,
    }


@pytest.fixture
def esperar(monkeypatch):
    pausa = Mock()
    monkeypatch.setattr(estado_fl, "sleep", pausa)
    monkeypatch.setattr(estado_fl, "time", Mock(side_effect=(100.1, 101.3)))
    return pausa


def probar(lecturas, salud=ACTIVO, cerrado=False):
    original = Mock(spec=["fl_health_check", "fl_get_live_telemetry", "_outport"])
    original._outport = SimpleNamespace(closed=cerrado)
    if isinstance(salud, Exception):
        original.fl_health_check.side_effect = salud
    else:
        original.fl_health_check.return_value = salud
    original.fl_get_live_telemetry.side_effect = lecturas
    resultado = estado_fl.diagnosticar(original)
    assert original.method_calls == [call.fl_health_check()] + [
        call.fl_get_live_telemetry()
    ] * len(lecturas)
    assert resultado["entrega_comandos_verificada"] is False
    assert resultado["mensajes"]
    json.dumps(resultado, allow_nan=False)
    return resultado


@pytest.mark.parametrize(
    "salud,cerrado,esperado",
    [
        (ACTIVO, False, True),
        (ACTIVO, True, False),
        (APAGADO, False, False),
        ("CoreMIDI Port: INACTIVE", False, None),
        ("CoreMIDI Port: ACTIVE ('Otro puerto')", False, None),
        (RuntimeError(), False, None),
    ],
)
def test_recepcion_y_puerto_independientes(esperar, salud, cerrado, esperado):
    r = probar([viva(100), viva(101.2)], salud, cerrado)
    esperar.assert_called_once_with(1.2)
    assert r["estado"] == ("TELEMETRIA_ACTIVA" if esperado else "SOLO_TELEMETRIA")
    assert r["recibe_telemetria"] is True
    assert r["puerto_midi_activo"] is esperado
    assert r["lecturas"][1]["edad_local_s"] == pytest.approx(0.1)


@pytest.mark.parametrize("estado", ["DAW_OFFLINE", "DAW_ONLINE_NO_CONTROLLER"])
def test_una_lectura_sin_controlador(esperar, estado):
    r = probar([{"status": estado, "telemetry_source": "PROCESS_FALLBACK"}])
    esperar.assert_not_called()
    assert r["estado"] == estado
    assert r["recibe_telemetria"] is False


@pytest.mark.parametrize(
    "segunda,estado",
    [
        (viva(100), "TELEMETRIA_NO_AVANZA"),
        (viva(99), "TELEMETRIA_NO_AVANZA"),
        (viva(102), "RELOJ_INVALIDO"),
        (viva(float("nan")), "RELOJ_INVALIDO"),
        (viva(101, age_seconds=float("inf")), "RELOJ_INVALIDO"),
        (viva(101, age_seconds=-0.1), "RELOJ_INVALIDO"),
        (viva(101, age_seconds=None), "RELOJ_INVALIDO"),
        (viva(101, age_seconds=4.0), "TELEMETRIA_OBSOLETA"),
        (viva(101, telemetry_source="PROCESS_FALLBACK"), "ORIGEN_NO_VERIFICADO"),
        ({"status": "DAW_OFFLINE"}, "DAW_OFFLINE"),
        (None, "ERROR_TELEMETRIA"),
        (OSError(), "ERROR_TELEMETRIA"),
    ],
)
def test_descarta_segunda_lectura(esperar, segunda, estado):
    r = probar([viva(100), segunda])
    esperar.assert_called_once_with(1.2)
    assert r["estado"] == estado
    assert r["recibe_telemetria"] is False


def test_archivo_reciente_con_datos_viejos(esperar):
    r = probar([viva(80), viva(81)])
    assert r["estado"] == "TELEMETRIA_OBSOLETA"
    assert r["recibe_telemetria"] is False
