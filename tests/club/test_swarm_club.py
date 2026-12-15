"""Orquestación real, controles de integridad y fallo limpio de un análisis."""

import hashlib
import json
import threading

import numpy as np
import pytest
import swarm_club as swarm
from scipy.io import wavfile


@pytest.fixture
def proyecto(tmp_path):
    carpeta = tmp_path / "Stems"
    carpeta.mkdir()
    t = np.arange(3 * 44100) / 44100
    bombo = 0.10 * np.cos(t * 2 * np.pi * 60) * np.exp(-18 * (t % 0.5))
    bajo = 0.055 * np.sin(t * 2 * np.pi * 99)
    bombo[35228] = 0.47
    for name, val in [("A.wav", bombo), ("B.wav", bajo)]:
        wavfile.write(carpeta / name, 44100, val.astype("float32"))
    perfil = tmp_path / "perfil.json"
    perfil.write_text(
        json.dumps(
            {
                "inicio_s": 0,
                "duracion_s": 3,
                "ancla": "A.wav",
                "limite_db": 2,
                "pistas": {"A.wav": 0, "B.wav": -3},
            }
        )
    )
    return carpeta, perfil, tmp_path / "Lote", "A.wav", "B.wav"


def test_paralelismo():
    barrera = threading.Barrier(3, timeout=10)
    r = swarm._paralelo({n: (barrera.wait, ()) for n in ("A", "B", "C")})
    assert sorted(r.values()) == [0, 1, 2]


def test_integridad_y_alternativa(proyecto):
    p = proyecto[2]
    datos = swarm.ejecutar(*proyecto, lufs=-9)
    assert datos["control"]["correcto"]
    assert datos["alternativa"]["control"]["correcto"]
    assert datos["alternativa"]["reduccion_max_db"] <= 1
    assert (
        datos["alternativa"]["perdida_cresta_max_db"]
        < datos["analisis"]["dinamica"]["metricas"]["perdida_cresta_max_db"]
    )
    assert (
        len(datos["escucha"]["lufs_ab"]) == 2 and datos["escucha"]["lufs_d"] is not None
    )
    assert len(swarm.respuesta(datos)["bandas"]) == 8
    for linea in (p / "SHA256SUMS").read_text().splitlines():
        sha, nombre = linea.split("  ", 1)
        assert hashlib.sha256((p / nombre).read_bytes()).hexdigest() == sha
    assert "@@DATOS@@" not in (p / "Escucha.html").read_text()
    assert datos == json.loads((p / "swarm.json").read_text())


def test_error_no_entrega(proyecto, monkeypatch):
    def romper(*args):
        raise ValueError("Prueba de fallo")

    monkeypatch.setattr(swarm, "graves", romper)
    with pytest.raises(RuntimeError, match="graves"):
        swarm.ejecutar(*proyecto)
    assert not proyecto[2].exists()
    assert not list(proyecto[2].parent.glob(".swarm-*"))


def test_referencia_independiente(proyecto):
    with pytest.raises(ValueError, match="referencia"):
        swarm.ejecutar(*proyecto, referencia=proyecto[0] / "B.wav")
    assert not proyecto[2].exists()


def test_bombo_y_bajo_distintos(proyecto):
    with pytest.raises(ValueError, match="distintos"):
        swarm.ejecutar(*proyecto[:-1], "A.wav")


def test_sin_alerta_no_crea_alternativa(proyecto):
    """Una cresta de 1,27 dB en la ventana queda bajo el umbral de revisión."""
    f = proyecto[0] / "A.wav"
    sr, audio = wavfile.read(f)
    audio[35228] = 0
    audio[32400] = 0.85
    wavfile.write(f, sr, audio)
    datos = swarm.ejecutar(*proyecto, lufs=-9)
    assert datos["analisis"]["dinamica"]["metricas"]["perdida_cresta_max_db"] < 1.5
    assert datos["alternativa"] is None
    assert not (proyecto[2] / "Master/Alternativa_24.wav").exists()
