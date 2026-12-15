"""Pruebas reproducibles del flujo local en los dos tamaños del paquete."""

import json
import wave

import numpy as np
import produccion as motor
import pytest
from scipy.io import wavfile


@pytest.fixture
def proyecto(tmp_path):
    carpeta = tmp_path / "Pistas"
    carpeta.mkdir()
    t = np.arange(48000) / 48000
    for name, hz in [("Bombo.wav", 60), ("Bajo.wav", 100)]:
        wavfile.write(
            carpeta / name,
            48000,
            (np.sin(t * (2 * np.pi * hz)) * 0.2).astype("float32"),
        )
    perfil = tmp_path / "perfil.json"
    perfil.write_text(
        json.dumps(
            {
                "inicio_s": 0,
                "duracion_s": 1,
                "ancla": "Bombo.wav",
                "limite_db": 3,
                "pistas": {"Bombo.wav": 0, "Bajo.wav": -7},
            }
        )
    )
    return carpeta, perfil, tmp_path / "Entrega"


def test_entrega_24_bits_y_perfil(proyecto):
    carpeta, perfil, out = proyecto
    datos = motor.producir(*proyecto, mantener=True)
    assert datos["control"]["correcto"]
    assert datos["ajustes_db"] == {"Bombo.wav": 0, "Bajo.wav": 0}
    assert datos == json.loads((out / "informe.json").read_text())
    assert json.loads(perfil.read_text()) == json.loads(
        (out / "perfil.json").read_text()
    )
    wav = out / "Master/Master_24.wav"
    with wave.open(str(wav)) as archivo:
        assert archivo.getsampwidth() == 3
        assert archivo.getnchannels() == 2
        assert archivo.getnframes() == 48000
    _, pcm = wavfile.read(wav)
    _, referencia = wavfile.read(out / "Master/Master_local.wav")
    assert np.max(abs(pcm.astype(float) / 2**31 - referencia)) <= 1.51 / 2**23
    assert (carpeta / "Bombo.wav").is_file()
    assert len(list((out / "Balance/Aportes").glob("*.wav"))) == 2


def test_destino_existente(proyecto):
    out = proyecto[-1]
    out.mkdir()
    (out / "conservar.txt").write_text("ok")
    with pytest.raises(FileExistsError):
        motor.producir(*proyecto)
    assert (out / "conservar.txt").read_text() == "ok"


def test_control_rechazado_no_publica(proyecto, monkeypatch):
    monkeypatch.setattr(
        motor, "evaluar", lambda *a: {"correcto": False, "errores": ["Error de prueba"]}
    )
    with pytest.raises(ValueError, match="Error de prueba"):
        motor.producir(*proyecto)
    assert not proyecto[-1].exists()
    assert not list(proyecto[-1].parent.glob(".fl-club-*"))


def test_clave_repetida(proyecto):
    proyecto[1].write_text('{"pistas":{"Bombo.wav":0,"Bombo.wav":0}}')
    with pytest.raises(ValueError, match="repetida"):
        motor.producir(*proyecto)


def test_pista_ausente(proyecto):
    (proyecto[0] / "Bajo.wav").rename(proyecto[0] / "Otra.wav")
    with pytest.raises(ValueError, match="Bajo.wav"):
        motor.producir(*proyecto)
    assert not proyecto[-1].exists()


def test_enlace_no_se_procesa(proyecto):
    otra = proyecto[0] / "Bajo.wav"
    original = proyecto[0] / "Otra.wav"
    otra.rename(original)
    otra.symlink_to(original)
    with pytest.raises(ValueError, match="Bajo.wav"):
        motor.producir(*proyecto)
