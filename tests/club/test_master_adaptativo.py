"""Ganancia fija, intervención parcial, extremos y compatibilidad del máster."""

import json

import master_local as master
import numpy as np
import pytest
from scipy.io import wavfile


def _tono(sr):
    t = np.arange(sr * 2) / sr
    tono = 0.08 * np.sin(t * (2 * np.pi * 140))
    return np.column_stack((tono, tono * 0.5)).astype("float32")


def _procesar(tmp_path, x, sr, objetivo):
    entrada = tmp_path / "entrada.wav"
    salida = tmp_path / "salida"
    wavfile.write(entrada, sr, x)
    datos = master.ejecutar(entrada, salida, objetivo, 0, adaptativo=True)
    assert datos == json.loads((salida / "master.json").read_text())
    _, y = wavfile.read(salida / "Master_local.wav")
    assert np.isfinite(y).all()
    assert master.medir(y, sr) == datos["despues"]
    assert datos["despues"]["dbtp"] <= -1.2
    assert master.db(master._detector(y).max()) <= -1.2
    assert datos["pico_estimado_4x_db"] <= -1.2
    for name in ("A_mezcla", "B_master"):
        _, clip = wavfile.read(salida / (name + ".wav"))
        assert datos["comparacion"][name.lower()] == master.medir(clip, sr)
    assert abs(datos["comparacion"]["diferencia_lu"]) <= 0.1
    return y, datos


def test_solo_ganancia(tmp_path):
    sr = 48000
    x = _tono(sr)
    y, datos = _procesar(tmp_path, x, sr, -18.0)
    assert datos["reduccion_max_db"] == 0
    assert y == pytest.approx(x * master.gain(datos["ganancia_db"]), abs=1e-6)
    assert abs(datos["diferencia_objetivo_lu"]) <= 0.1


def test_reduccion_parcial_y_enlace_estereo(tmp_path):
    sr = 44100
    x = _tono(sr)
    x[sr] = (0.36, 0.18)
    ref = master.medir(x, sr)
    objetivo = round(ref["lufs"] - ref["dbtp"] - 1.2 + 0.6, 1)
    y, datos = _procesar(tmp_path, x, sr, objetivo)
    assert 0.5 <= datos["reduccion_max_db"] <= 1.0
    assert np.array_equal(y[:, 1], y[:, 0] / 2)
    assert abs(datos["diferencia_objetivo_lu"]) <= 0.1
    assert np.argmax(abs(y[:, 0])) == sr


@pytest.mark.parametrize(("sr", "pos"), [(44100, -1), (48000, 0)])
def test_extremos_y_tope_de_reduccion(tmp_path, sr, pos):
    x = _tono(sr)
    x[pos] = (1.3, -0.5)
    y, datos = _procesar(tmp_path, x, sr, -7.0)
    assert datos["reduccion_max_db"] == 2.0
    assert datos["diferencia_objetivo_lu"] < -1
    assert abs(y[pos, 0]) < master.gain(-1.2)


def test_envolvente_sin_salto_en_cambio_de_bloque():
    sr = 48000
    n = 262144
    p = np.zeros(n + 6000, dtype="float32")
    p[n - 500] = 1.0
    ancho = master._envolvente(p, sr)
    y = master._aplicar(np.ones((len(p), 2), "float32"), p, ancho, 0.0, 2.0)
    assert master.db(y[n - 500, 0]) == pytest.approx(-2, abs=1e-5)
    assert y[n + 4500, 0] == pytest.approx(1.0)
    assert np.max(abs(np.diff(y[:, 0]))) < 0.002


def test_bucle_y_compatibilidad(tmp_path):
    sr = 48000
    x = _tono(sr)
    x[sr // 4 :: sr // 2] = (0.22, 0.22)
    entrada = tmp_path / "mezcla.wav"
    wavfile.write(entrada, sr, x)
    anterior, adaptativo = tmp_path / "anterior", tmp_path / "adaptativo"
    viejo = master.ejecutar(entrada, anterior, -12.0, 120)
    nuevo = master.ejecutar(entrada, adaptativo, -12.0, 120, adaptativo=True)
    assert "adaptativo" not in viejo
    assert 0 < nuevo["reduccion_max_db"] < viejo["reduccion_max_db"]
    assert abs(nuevo["diferencia_objetivo_lu"]) <= 0.1
    assert nuevo["despues"]["dbtp"] <= -1.2
    assert abs(nuevo["comparacion"]["diferencia_lu"]) <= 0.1
