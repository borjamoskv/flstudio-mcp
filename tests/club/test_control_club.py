"""Comprobaciones con WAV sintéticos reproducibles tanto en el ZIP ligero como en el completo."""

import json

import numpy as np
import pytest
from control_club import evaluar
from scipy.io import wavfile


@pytest.fixture
def sesion(tmp_path):
    p = tmp_path / "Aportes"
    p.mkdir()
    nombres = ["bombo.wav", "bajo.wav"]
    mix, master = tmp_path / "mezcla.wav", tmp_path / "master.wav"
    sr = 48000
    tiempo = np.arange(sr * 3) / sr
    x = np.zeros((len(tiempo), 2), dtype="float32")
    for nombre, frecuencia in zip(nombres, (60, 85)):
        canal = 0.1 * np.sin(2 * np.pi * frecuencia * tiempo)
        parte = np.column_stack((canal, canal)).astype("float32")
        x += parte
        wavfile.write(p / nombre, sr, parte)
    wavfile.write(mix, sr, x)
    wavfile.write(master, sr, 2 * x)
    return mix, master, p, nombres


def test_suma_y_medicion_real(sesion):
    info = evaluar(*sesion, corte_hz=0)
    json.dumps(info, allow_nan=False)
    assert info["correcto"] and not info["avisos"]
    assert info["banda_grave_hz"] == [20, 120]
    assert info["residuo_suma_pico_dbfs"] < -120
    assert info["master"]["cambio_grave_mono_db"] == pytest.approx(0)
    assert info["master"]["correlacion_lr"] == pytest.approx(1)
    assert -20 < info["master"]["lufs"] < -10
    assert -8.2 < info["master"]["dbtp"] < -7.8


@pytest.mark.parametrize(
    "fallo", ["longitud", "sr", "desplazamiento", "nan", "formato"]
)
def test_pista_alterada(sesion, fallo):
    archivo = sesion[2] / "bajo.wav"
    sr, x = wavfile.read(archivo)
    if fallo == "longitud":
        x = x[:-1]
    if fallo == "sr":
        sr = 44100
    if fallo == "desplazamiento":
        x = np.roll(x, 1, axis=0)
    if fallo == "nan":
        x[-1, -1] = np.nan
    if fallo == "formato":
        x = (x * 32768).astype("int16")
    wavfile.write(archivo, sr, x)
    info = evaluar(*sesion)
    json.dumps(info, allow_nan=False)
    assert not info["correcto"] and info["errores"]
    if fallo == "desplazamiento":
        assert info["residuo_suma_pico_dbfs"] > -120


def test_cancelacion_parcial_avisa_sin_rechazar(sesion):
    archivo = sesion[1]
    sr, x = wavfile.read(archivo)
    x[sr : 2 * sr, 1] *= -1
    wavfile.write(archivo, sr, x)
    info = evaluar(*sesion)
    assert info["correcto"] and info["avisos"]
    assert info["master"]["inicio_peor_tramo_s"] == 1
    assert info["master"]["peor_cambio_grave_mono_db"] < -6
    assert any("mono" in a for a in info["avisos"])


def test_master_pcm_con_silencio_en_un_lado(sesion):
    archivo = sesion[1]
    sr, x = wavfile.read(archivo)
    x[:, 1] = 0
    wavfile.write(archivo, sr, (x * 32768).astype("int16"))
    info = evaluar(*sesion)
    assert info["correcto"] and info["avisos"]
    assert info["master"]["correlacion_lr"] is None
    assert info["master"]["cambio_grave_mono_db"] == pytest.approx(-3.0103)


def test_sobrepico_y_master_invalido(sesion):
    archivo = sesion[1]
    sr, x = wavfile.read(archivo)
    x[-1, -1] = 1.1
    wavfile.write(archivo, sr, x)
    info = evaluar(*sesion)
    assert not info["correcto"] and info["master"]["pico_extremos_4x_db"] > 0
    x[-1, -1] = np.inf
    wavfile.write(archivo, sr, x)
    info = evaluar(*sesion)
    assert not info["correcto"] and info["errores"]
    json.dumps(info, allow_nan=False)


def test_perfil_invalido(sesion):
    for nombres in ([], ["bajo.wav"] * 2, ["../mezcla.wav"], ["noexiste.wav"]):
        assert not evaluar(*sesion[:-1], nombres)["correcto"]
