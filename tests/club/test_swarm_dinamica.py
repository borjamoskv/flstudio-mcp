"""Verificar dinámica con señales de cresta y ganancia conocidas."""

import json
import wave

import numpy as np
import pytest
from scipy.io import wavfile
from swarm_dinamica import analizar


def _tono(sr=48000, segundos=6):
    t = np.arange(sr * segundos) / sr
    x = 0.1 * np.sin(2 * np.pi * 100 * t)
    return np.column_stack((x, x)).astype("float32")


def _probar(tmp_path, x, y, sr=48000):
    a, b = tmp_path / "mezcla.wav", tmp_path / "master.wav"
    wavfile.write(a, sr, x)
    with wave.open(str(b), "wb") as w:
        w.setparams((2, 3, sr, len(y), "NONE", "not compressed"))
        cuantizado = np.rint(y * 8388608.0).astype("<i4")
        pcm = cuantizado.view("u1").reshape(-1, 4)[:, :3]
        w.writeframes(pcm.tobytes())
    informe = analizar(a, b)
    json.dumps(informe, allow_nan=False)
    return informe


@pytest.mark.parametrize("sr", [44100, 48000])
def test_ganancia_y_rms_pcm24(tmp_path, sr):
    x = _tono(sr)
    x[sr : sr * 4] *= 3
    r = _probar(tmp_path, x, x * 2, sr)
    m = r["metricas"]
    assert not r["avisos"]
    assert m["contraste_mezcla_db"] == pytest.approx(9.542, abs=0.001)
    assert m["contraste_master_db"] == m["contraste_mezcla_db"]
    assert m["tramo_intenso_master"]["inicio_s"] == 1
    assert m["tramo_intenso_master"]["fin_s"] == 4
    assert m["tramo_intenso_master"]["rms_dbfs"] == pytest.approx(-7.447, abs=0.001)
    assert m["perdida_cresta_max_db"] == pytest.approx(0, abs=0.001)
    assert m["peor_ataque_s"] is None


def test_reduccion_y_tiempo_de_pico_en_canal_derecho(tmp_path):
    x = _tono()
    posicion = 2 * 48000 + 137
    x[posicion, 1] = -0.75
    y = x.copy()
    y[posicion, 1] *= 0.4
    r = _probar(tmp_path, x, y)
    m = r["metricas"]
    assert m["perdida_cresta_max_db"] > 7.5
    assert m["peor_ataque_s"] == pytest.approx(posicion / 48000, abs=1 / 48000)
    assert m["serie"][2]["perdida_cresta_db"] == m["perdida_cresta_max_db"]
    assert r["avisos"] and r["recomendaciones"]


def test_silencio_y_ruido_de_dither(tmp_path):
    x = _tono() * 0
    ruido = np.random.default_rng(42).uniform(-1e-7, 1e-7, x.shape)
    r = _probar(tmp_path, x, ruido)
    m = r["metricas"]
    assert m["ventanas_comparadas"] == 0
    assert m["tramo_intenso_master"] is None
    assert m["perdida_cresta_max_db"] is None
    assert m["contraste_master_db"] is None
    assert m["serie"][0]["master_dbfs"] is None
    assert r["avisos"]


def test_hueco_en_master(tmp_path):
    x = _tono()
    y = x.copy()
    y[48000 : 2 * 48000] = 0
    r = _probar(tmp_path, x, y)
    m = r["metricas"]
    assert m["ventanas_comparadas"] == 50
    assert m["serie"][1]["master_dbfs"] is None
    assert m["serie"][1]["perdida_cresta_db"] is None
    assert any("1.0 s" in a for a in r["avisos"])


def test_cola_muy_corta_y_serie_acotada(tmp_path):
    x = _tono(44100, 62)[: 61 * 44100 + 27]
    y = x.copy()
    x[-1] = 0.8
    m = _probar(tmp_path, x, y, 44100)["metricas"]
    assert len(m["serie"]) <= 60
    assert m["ventanas_comparadas"] == 610
    assert m["peor_ataque_s"] is None


def test_longitud_desigual(tmp_path):
    x = _tono()
    with pytest.raises(ValueError, match="longitud"):
        _probar(tmp_path, x, x[:-1])


def test_muestra_no_finita(tmp_path):
    x = _tono()
    y = x.copy()
    x[334, 0] = float("nan")
    with pytest.raises(ValueError, match="inválidas"):
        _probar(tmp_path, x, y)


def test_wav_float_doce_segundos(tmp_path):
    sr = 44100
    x = _tono(sr, 12)
    x[5 * sr : 8 * sr] *= 3
    pre, master = tmp_path / "mezcla.wav", tmp_path / "master.wav"
    wavfile.write(pre, sr, x)
    wavfile.write(master, sr, x * 2)
    r = analizar(pre, master)
    json.dumps(r, allow_nan=False)
    m = r["metricas"]
    assert m["ventanas_comparadas"] == 120
    assert m["tramo_intenso_mezcla"]["inicio_s"] == 5
    assert m["perdida_cresta_mediana_db"] < 0.5
    assert (
        m["tramo_intenso_mezcla"]["inicio_s"] == m["tramo_intenso_master"]["inicio_s"]
    )
