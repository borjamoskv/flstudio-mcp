"""Contratos MCP en CPU y sin descargas de pesos ni dispositivos MIDI."""

import asyncio
import importlib
import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
server = importlib.import_module("mcp_server")
club = server.club


@pytest.fixture
def sesion(tmp_path, monkeypatch):
    monkeypatch.setenv("FL_CLUB_SESSION", str(tmp_path))
    for nombre in ["mezcla.wav", "ref.wav"]:
        (tmp_path / nombre).touch()
    for modelo in ["ITO", "PHRASE"]:
        monkeypatch.setenv(f"CLUB_{modelo}_REPO", str(tmp_path))
        monkeypatch.setenv(f"CLUB_{modelo}_PYTHON", sys.executable)
    return tmp_path


def swarm(destino="Salida"):
    return asyncio.run(server.fl_club_neural_swarm(destino, "mezcla.wav", "ref.wav"))


@pytest.mark.parametrize("destino", ["", ".", "../otra", "mezcla.wav"])
def test_reservar(sesion, destino):
    with pytest.raises(club.ErrorDeUso):
        swarm(destino)
    assert (sesion / "mezcla.wav").is_file()


def test_enlaces(sesion):
    (sesion / "enlace").symlink_to(sesion, target_is_directory=True)
    with pytest.raises(club.ErrorDeUso):
        swarm("enlace/otro")


def test_sin_entornos(sesion, monkeypatch):
    monkeypatch.delenv("CLUB_ITO_REPO")
    monkeypatch.delenv("CLUB_PHRASE_PYTHON")
    datos = swarm()
    assert datos["estado"] == "ERROR"
    assert "CLUB_ITO_REPO" in datos["ito"]["detalle"]
    assert "CLUB_PHRASE_PYTHON" in datos["phrase"]["detalle"]
    assert json.loads((sesion / "Salida/neural.json").read_text()) == datos
    with pytest.raises(club.ErrorDeUso):
        swarm()


def test_ramas_independientes(sesion, monkeypatch):
    async def falla(**kwargs):
        await asyncio.wait_for(inicio.wait(), 2)
        raise club.ErrorDeUso("Faltan pesos")

    async def modelo(**kwargs):
        inicio.set()
        assert kwargs["ejecutar"] and kwargs["sin_red"]
        return {"estado": "VERIFICADO"}

    inicio = asyncio.Event()
    monkeypatch.setattr(server, "fl_club_phrase", falla)
    monkeypatch.setattr(server, "fl_club_ito", modelo)
    datos = swarm()
    assert datos["estado"] == "PARCIAL"
    assert datos["ito"]["estado"] == "VERIFICADO"
    assert datos["phrase"]["detalle"] == "Faltan pesos"


def test_ito_preparar(sesion, monkeypatch):
    proceso = AsyncMock(return_value="preparado")
    monkeypatch.setattr(club, "run", proceso)
    datos = asyncio.run(server.fl_club_ito("mezcla.wav", "ref.wav", "ITO"))
    assert datos["estado"] == "PREPARADO"
    assert "--ejecutar" not in proceso.await_args.args
    assert "--sin-red" in proceso.await_args.args


def test_impedir_entrega_con_wav_ausente(sesion):
    salida = sesion / "ITO"
    salida.mkdir()
    (salida / "pesos.json").write_text("{}")
    datos = server.neural.informe_ito("ITO", 0)
    assert datos["estado"] == "REVISAR_AUDIO" and datos["salida"] is None
    assert datos["audios"][0]["errores"]


@pytest.mark.parametrize("pasos", [-1, 1])
def test_rechazar_pasos_ito(sesion, pasos):
    with pytest.raises(club.ErrorDeUso):
        asyncio.run(server.fl_club_ito("mezcla.wav", "ref.wav", "ITO", pasos=pasos))


def test_opciones_phrase(sesion, monkeypatch):
    proceso = AsyncMock(return_value='{"notas": 100}')
    monkeypatch.setattr(club, "run", proceso)
    resultado = asyncio.run(server.fl_club_phrase("Idea", pasos=50))
    assert Path(resultado["midi"]) == Path("Idea/idea.mid")
    assert "--sin-red" in proceso.await_args.args
    assert proceso.await_args.kwargs["python"] == Path(sys.executable)
