"""Pruebas del control de entrega para resultados neuronales y renders MIDI."""

import hashlib
import importlib
import json
import math
import sys
import wave
from pathlib import Path

import numpy as np
import pytest
from scipy.io import wavfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
auditar = importlib.import_module("fl_club.auditar").auditar


def _tono(sr=48_000):
    return (0.25 * np.sin(2 * np.pi * 90 * np.arange(sr) / sr)).astype("float32")


def _control(ruta):
    datos = auditar(ruta)
    json.dumps(datos, allow_nan=False)
    assert datos["correcto"] == (not datos["errores"])
    return datos


def test_pcm24_mono_y_float_estereo(tmp_path):
    mono = tmp_path / "mono.wav"
    stereo = tmp_path / "stereo.wav"
    sr = 44_100
    tono = _tono(sr)
    with wave.open(str(mono), "wb") as w:
        w.setparams((1, 3, sr, len(tono), "NONE", "not compressed"))
        pcm = np.rint(tono * (2**23)).astype("<i4")
        w.writeframes(pcm.view("u1").reshape(-1, 4)[:, :3].tobytes())
    wavfile.write(stereo, sr, np.column_stack((tono, tono)))
    a, b = _control(mono), _control(stereo)
    assert a["canales"] == 1 and b["canales"] == 2
    assert b["lufs"] - a["lufs"] == pytest.approx(3.0, abs=0.1)
    for info in (a, b):
        assert info["correcto"] and not info["clipping"]
        assert info["muestras"] == info["frecuencia"] == sr
        assert info["pico_dbfs"] == pytest.approx(20 * math.log10(0.25), abs=0.01)
        assert info["dbtp"] == pytest.approx(-12.0, abs=0.1)
        assert info["bandas"][1]["rango_hz"] == [60, 120]
        assert info["bandas"][1]["energia_pct"] > 99
        with (tmp_path / info["archivo"]).open("rb") as f:
            assert info["sha256"] == hashlib.file_digest(f, "sha256").hexdigest()


@pytest.mark.parametrize("valor", [np.nan, np.inf, -np.inf])
def test_no_finitas(tmp_path, valor):
    ruta = tmp_path / "datos.wav"
    x = _tono()
    x[-1] = valor
    wavfile.write(ruta, 48_000, x)
    info = _control(ruta)
    assert not info["correcto"] and "no finitas" in info["errores"][0]


def test_clipping_al_final(tmp_path):
    ruta = tmp_path / "extremo.wav"
    x = _tono()
    x[-1] = 1.15
    wavfile.write(ruta, 48_000, x)
    info = _control(ruta)
    assert not info["correcto"] and info["clipping"]
    assert info["muestras_al_limite"] == 1
    assert info["pico_extremos_4x_db"] > 0


def test_pico_entre_muestras(tmp_path):
    ruta = tmp_path / "inter.wav"
    x = np.tile(np.array([0.85, 0.85, -0.85, -0.85], dtype="float32"), 12000)
    wavfile.write(ruta, 48_000, x)
    info = _control(ruta)
    assert info["pico_dbfs"] < 0 and info["dbtp"] > 0
    assert info["clipping"] and not info["correcto"]


def test_pcm_positivo_saturado(tmp_path):
    ruta = tmp_path / "pcm.wav"
    x = (_tono() * 32768).astype("int16")
    x[400:408] = 32767
    wavfile.write(ruta, 48_000, x)
    info = _control(ruta)
    assert info["muestras_al_limite"] == 8
    assert info["clipping"] and not info["correcto"]


def test_silencio_truncado_y_ausente(tmp_path):
    ruta = tmp_path / "prueba.wav"
    assert not _control(ruta)["correcto"]
    wavfile.write(ruta, 48_000, np.zeros(48_000, "float32"))
    assert not _control(ruta)["correcto"]
    wavfile.write(ruta, 48_000, _tono())
    with ruta.open("r+b") as f:
        f.truncate(ruta.stat().st_size - 400)
    assert not _control(ruta)["correcto"]


def test_medidor_ausente(tmp_path, monkeypatch):
    ruta = tmp_path / "ausente.wav"
    wavfile.write(ruta, 48_000, _tono())
    monkeypatch.setenv("PATH", str(tmp_path))
    info = _control(ruta)
    assert not info["correcto"] and "ffmpeg" in info["errores"][0]
