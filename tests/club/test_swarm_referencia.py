"""Verificación de energía relativa y lectura independiente de la referencia."""

import json
import wave

import numpy as np
import pytest
from scipy.io import wavfile
from swarm_referencia import analizar


def _crear(path, tonos, sr=44100, segundos=2, ganancia=0.1, opuestos=False):
    tiempo = np.arange(round(sr * segundos)) / sr
    x = ganancia * sum(a * np.sin(2 * np.pi * f * tiempo) for a, f in tonos)
    if opuestos:
        x = np.column_stack((x, -x))
    wavfile.write(path, sr, x.astype("float32"))
    return path


def test_sin_referencia(tmp_path):
    ruta = _crear(tmp_path / "master.wav", [(1, 40), (1, 900)], opuestos=True)
    datos = analizar(ruta)
    json.dumps(datos, allow_nan=False)
    m = datos["metricas"]
    assert m["referencia"] is None
    assert m["bandas_comparadas"] == 0
    assert len(m["bandas"]) == 8
    assert m["bandas"][0]["master"]["energia_pct"] == pytest.approx(50)
    assert m["bandas"][4]["master"]["energia_pct"] == pytest.approx(50)
    assert all(b["delta_db"] is None for b in m["bandas"])
    assert not datos["avisos"]


@pytest.mark.parametrize("sr", [44100, 48000, 96000])
def test_ganancia_duracion_y_frecuencia_independientes(tmp_path, sr):
    tonos = [(1, f) for f in (40, 90, 180, 400, 800, 3000, 8000, 16000)]
    a = _crear(tmp_path / "a.wav", tonos, ganancia=0.004)
    b = _crear(tmp_path / "b.wav", tonos, sr=sr, segundos=3.12, opuestos=True)
    datos = analizar(a, b)
    json.dumps(datos, allow_nan=False)
    assert not datos["recomendaciones"]
    assert datos["metricas"]["bandas_comparadas"] == 8
    for banda in datos["metricas"]["bandas"]:
        assert banda["delta_db"] == pytest.approx(0, abs=0.001)
        assert banda["master"]["energia_pct"] == pytest.approx(12.5)


def test_diferencia_relativa_y_bandas_debiles(tmp_path):
    a = _crear(tmp_path / "a.wav", [(2, 40), (1, 3000), (0.001, 15000)])
    b = _crear(tmp_path / "b.wav", [(1, 40), (1, 3000), (0.00001, 15000)])
    datos = analizar(a, b)
    bandas = datos["metricas"]["bandas"]
    assert datos["metricas"]["bandas_comparadas"] == 2
    assert bandas[0]["delta_db"] == pytest.approx(10 * np.log10(0.8 / 0.5), abs=0.001)
    assert bandas[5]["delta_db"] == pytest.approx(10 * np.log10(0.2 / 0.5), abs=0.001)
    assert bandas[-1]["delta_db"] is None
    assert "2000–5000" in datos["recomendaciones"][0]


@pytest.mark.parametrize("nivel", [0.0, 1e-8])
def test_silencio_no_fabrica_diferencias(tmp_path, nivel):
    a = _crear(tmp_path / "a.wav", [(1, 80)])
    b = _crear(tmp_path / "b.wav", [(1, 80)], ganancia=nivel)
    datos = analizar(a, b)
    json.dumps(datos, allow_nan=False)
    assert datos["avisos"]
    assert datos["metricas"]["referencia"]["ventanas_activas"] == 0
    assert all(banda["delta_db"] is None for banda in datos["metricas"]["bandas"])
    assert not datos["recomendaciones"]


def test_cambio_de_banda_y_puerta(tmp_path):
    sr = 48000
    t = np.arange(sr * 3) / sr
    x = np.concatenate(
        (np.sin(2 * np.pi * 90 * t), np.zeros_like(t), np.sin(2 * np.pi * 8000 * t))
    )
    path = tmp_path / "pcm.wav"
    wavfile.write(path, sr, (x * 16000).astype("int16"))
    datos = analizar(path)["metricas"]
    assert datos["master"]["ventanas_activas"] < datos["master"]["ventanas"]
    for i in [1, 6]:
        banda = datos["bandas"][i]["master"]
        assert banda["p10_pct"] == pytest.approx(0)
        assert banda["p90_pct"] == pytest.approx(100)
        assert banda["energia_pct"] == pytest.approx(50, abs=0.1)


def test_pcm24_y_limite_fisico_de_bandas(tmp_path):
    path = tmp_path / "pcm24.wav"
    sr = 44100
    t = np.arange(sr) / sr
    datos = np.rint(2**21 * np.sin(2 * np.pi * 60 * t)).astype("<i4")
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 3, sr, len(t), "NONE", "not compressed"))
        w.writeframes(datos.view("u1").reshape(-1, 4)[:, :3].tobytes())
    bandas = analizar(path)["metricas"]["bandas"]
    for i in [0, 1]:
        assert bandas[i]["master"]["energia_pct"] == pytest.approx(50, abs=0.01)


def test_lectura_invalida_al_final(tmp_path):
    path = tmp_path / "no_finito.wav"
    x = np.zeros(54000, dtype="float32")
    x[-1] = np.nan
    wavfile.write(path, 48000, x)
    with pytest.raises(ValueError, match="no finitas"):
        analizar(path)


def test_autorreferencia_advertida(tmp_path):
    path = _crear(tmp_path / "master.wav", [(1, 40)])
    assert analizar(path, path)["avisos"]
