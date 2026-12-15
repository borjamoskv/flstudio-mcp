"""Contratos del SWARM de producción sin descargar pesos ni abrir un puerto MIDI."""

import asyncio
import importlib
import json
import sys
import wave
from pathlib import Path
from unittest.mock import AsyncMock

import mido
import numpy as np
import pytest
from scipy.io import wavfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
server = importlib.import_module("mcp_server")
swarm = importlib.import_module("fl_club.nueve.orquesta")
base = importlib.import_module("fl_club.nueve.base")


def idea(path):
    secuencia = mido.MidiFile(ticks_per_beat=480)
    notas = secuencia.add_track()
    for tono in [69, 69, 76, 73, 71, 68, 66, 69, 73, 71, 68, 69, 66, 64, 61, 68]:
        notas.append(mido.Message("note_on", note=tono, velocity=91))
        notas.append(mido.Message("note_off", note=tono, time=240))
    secuencia.save(path)
    return path


def test_rejilla():
    p = swarm.direccion.crear(1731)
    assert p == swarm.direccion.crear(1731)
    secciones = swarm.arreglo.estructurar(p)
    assert secciones["entradas_principales"] == [33, 73]
    assert p["n"] == 10752000 == p["beat"] * 4 * len(p["bars"])
    assert p["sr"] * 60 == p["bpm"] * p["beat"]
    assert all(b["kick"] == 0 for b in p["bars"][48:64])
    assert [b["root"] for b in p["bars"][:8]] == [30, 30, 26, 26, 33, 33, 28, 28]


def test_nueve_con_midi_real(tmp_path, monkeypatch):
    # La prueba de ciclo completo renderiza los ocho compases más densos del plan.
    original = swarm.arreglo.estructurar

    def acortar(plan):
        datos = original(plan)
        plan["bars"] = plan["bars"][80:88]
        plan["n"] = 32 * plan["beat"]
        return datos

    monkeypatch.setattr(swarm.arreglo, "estructurar", acortar)
    midi = idea(tmp_path / "Idea.mid")
    entrega = tmp_path / "Entrega"
    resumen = swarm.ejecutar(entrega, midi=midi)
    assert resumen["pistas"] == 14
    assert len(set(resumen["agentes"])) == 9
    assert resumen["fuente"] == "MIDI aportado"
    assert resumen["escucha_fisica"] is False
    assert resumen["dbtp"] <= -1
    registro = json.loads((entrega / "SWARM.json").read_text())
    assert [a["id"] for a in registro["trabajos"]] == list(range(1, 10))
    control = registro["trabajos"][-1]["resultado"]
    assert control["correcto"] and len(control["audios"]) == 16
    assert all(a["bandas"] and not a["clipping"] for a in control["audios"].values())
    with wave.open(str(entrega / "Master_24.wav")) as audio:
        assert audio.getsampwidth() == 3 and audio.getnframes() == 672000
    sr, mezcla = wavfile.read(entrega / "Mezcla.wav")
    assert sr == 44100 and mezcla.dtype == np.float32
    suma = np.zeros_like(mezcla, dtype=np.float64)
    for nombre in range(1, 15):
        suma += wavfile.read(entrega / "Pistas" / base.archivo(nombre))[1]
    np.testing.assert_array_equal(suma.astype("float32"), mezcla)
    assert len(list((entrega / "MIDI").glob("*.mid"))) == 12
    tracks = mido.MidiFile(entrega / "Contraluz.mid").tracks
    assert len(tracks) == 13
    assert {sum(m.time for m in pista) for pista in tracks} == {32 * 960}
    assert (entrega / "Fuente/idea.mid").read_bytes() == midi.read_bytes()
    with pytest.raises(FileExistsError):
        swarm.ejecutar(entrega, midi=midi)


@pytest.mark.parametrize(
    "arg",
    [
        {"semilla": -1},
        {"semilla": 2**31},
        {"pasos": 0},
        {"pasos": 1001},
        {"lufs": -4},
        {"lufs": float("nan")},
        {"midi": "../idea.mid"},
        {"midi": "perdida.mid"},
    ],
)
def test_parametros_rechazados(tmp_path, monkeypatch, arg):
    monkeypatch.setenv("FL_CLUB_SESSION", str(tmp_path))
    with pytest.raises(server.club.ErrorDeUso):
        asyncio.run(server.fl_club_nueve("X", **arg))
    assert not list(tmp_path.iterdir())


def test_activacion_modelo(tmp_path, monkeypatch):
    monkeypatch.setenv("FL_CLUB_SESSION", str(tmp_path))
    monkeypatch.setenv("CLUB_PHRASE_REPO", str(tmp_path))
    monkeypatch.setenv("CLUB_PHRASE_PYTHON", sys.executable)
    ejecutar = AsyncMock(return_value='{"pistas":14}')
    monkeypatch.setattr(server.club, "run", ejecutar)
    assert asyncio.run(server.fl_club_nueve("X"))["pistas"] == 14
    assert "--repo-phrase" in ejecutar.await_args.args
    assert "--midi" not in ejecutar.await_args.args


def test_recorte_voz():
    x = np.zeros((4, 2), dtype="float32")
    base.add(x, -2, np.arange(4), pan=-1)
    base.add(x, 3, np.ones(10), pan=1)
    assert x.tolist() == [[2.0, 0.0], [3.0, 0.0], [0.0, 0.0], [0.0, 1.0]]
