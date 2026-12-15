"""Interacción entre dos señales de graves con fase y tiempos conocidos."""

import json

import numpy as np
import pytest
from scipy.io import wavfile
from swarm_graves import analizar


def _guardar(ruta, nombre, sr, x):
    wavfile.write(ruta / nombre, sr, np.column_stack((x, x)).astype("float32"))


def _tren(sr):
    t = np.arange(2 * sr) / sr
    return np.sin(2 * np.pi * 60 * t) * 0.1 * (t % 0.5 < 0.15)


def _probar(ruta, sr, k, b, inicio=0, duracion=2):
    _guardar(ruta, "K.wav", sr, k)
    _guardar(ruta, "B.wav", sr, b)
    info = analizar(ruta, "K.wav", "B.wav", inicio, duracion)
    json.dumps(info, allow_nan=False)
    return info


@pytest.mark.parametrize("sr", [44100, 48000])
@pytest.mark.parametrize(
    ("ganancia", "esperado"), [(1.0, 3.0103), (-0.5, -6.9897), (-1.0, -120.0)]
)
def test_suma_y_correlacion(tmp_path, sr, ganancia, esperado):
    k = _tren(sr)
    info = _probar(tmp_path, sr, k, k * ganancia)
    m = info["metricas"]
    assert m["golpes_analizados"] == 4
    assert m["cambio_suma_db"] == pytest.approx(esperado, abs=0.001)
    assert m["correlacion"] == np.sign(ganancia)
    assert m["solapamiento_pct"] == 100
    assert m["golpes_con_perdida"] == (4 if ganancia < 0 else 0)
    assert bool(info["avisos"]) == (ganancia < 0)
    assert len(m["peores_golpes"]) == (3 if ganancia < 0 else 0)


def test_instantes_absolutos_y_cancelacion_local(tmp_path):
    sr = 44100
    k = _tren(sr)
    b = k.copy()
    b[sr : sr + sr // 2] *= -1
    info = _probar(tmp_path, sr, k, b, 0.25, 1.75)
    m = info["metricas"]
    assert m["golpes_analizados"] == 3
    assert m["golpes_con_perdida"] == 1
    assert m["peores_golpes"][0]["inicio_s"] == pytest.approx(1.0, abs=0.01)
    assert m["cambio_suma_db"] > 0
    assert "1.00 s" in info["recomendaciones"][0]


def test_bajo_entre_golpes(tmp_path):
    sr = 48000
    k = _tren(sr)
    b = np.roll(k, sr // 4)
    info = _probar(tmp_path, sr, k, b)
    m = info["metricas"]
    assert m["solapamiento_pct"] == 0
    assert m["golpes_con_perdida"] == 0
    assert not info["avisos"]


def test_bajo_muy_atenuado(tmp_path):
    k = _tren(48000)
    m = _probar(tmp_path, 48000, k, -0.01 * k)["metricas"]
    assert m["correlacion"] == -1
    assert m["golpes_con_perdida"] == 0
    assert m["solapamiento_pct"] == 0


def test_silencios_y_ventanas_cortas(tmp_path):
    k = _tren(48000)
    vacio = np.zeros_like(k)
    silencio = _probar(tmp_path, 48000, k, vacio)["metricas"]
    assert silencio["correlacion"] is None
    assert silencio["cambio_suma_db"] is None
    assert silencio["solapamiento_pct"] == 0
    assert not silencio["peores_golpes"]
    sin_bombo = _probar(tmp_path, 48000, vacio, k)
    assert sin_bombo["avisos"] and sin_bombo["metricas"]["golpes_analizados"] == 0
    solo = _probar(tmp_path, 48000, k, k, duracion=0.25)
    assert solo["avisos"] and solo["metricas"]["golpes_analizados"] == 1
    corto = _probar(tmp_path, 48000, k, k, duracion=0.05)
    assert corto["avisos"] and corto["metricas"]["golpes_analizados"] == 0


def test_rechazar_pistas_y_tiempos_incompatibles(tmp_path):
    k = _tren(48000)
    with pytest.raises(ValueError, match="longitud"):
        _probar(tmp_path, 48000, k, k[:-1])
    with pytest.raises(ValueError, match="intervalo|Intervalo"):
        _probar(tmp_path, 48000, k, k, inicio=0.1)
    with pytest.raises(ValueError, match="intervalo|Intervalo"):
        _probar(tmp_path, 48000, k, k, duracion=float("nan"))
    with pytest.raises(ValueError, match="distintas"):
        analizar(tmp_path, "B.wav", "B.wav", 0, 1)
    k[100] = float("nan")
    with pytest.raises(ValueError, match="finitas"):
        _probar(tmp_path, 48000, k, k)


def test_bucle_de_ocho_compases(tmp_path):
    sr = 48000
    bombo = np.tile(_tren(sr), 8)
    t = np.arange(len(bombo)) / sr
    bajo = 0.08 * np.sin(2 * np.pi * 100 * t) * (t % 0.5 >= 0.1)
    # Omitir el primer golpe y comprobar la continuidad entre bloques de 5 s.
    info = _probar(tmp_path, sr, bombo, bajo, inicio=0.25, duracion=15.75)
    m = info["metricas"]
    assert m["golpes_analizados"] == 31
    assert not info["avisos"]
    assert 20 < m["solapamiento_pct"] < 90
    assert abs(m["cambio_suma_db"]) < 0.1
