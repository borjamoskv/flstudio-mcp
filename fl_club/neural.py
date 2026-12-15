"""Orquestación de dos inferencias independientes con informes de cada rama."""

import asyncio
import json
from pathlib import Path

from . import bridge as club
from .auditar import auditar


def _leer(carpeta, nombre):
    return json.loads((carpeta / nombre).read_text(encoding="utf-8"))


def _guardar(ruta, datos):
    with ruta.open("x", encoding="utf-8") as salida:
        json.dump(datos, salida, ensure_ascii=False, indent=2, allow_nan=False)


def informe_ito(destino, pasos):
    carpeta = club.inside(destino)
    nombres = ["club_init.wav"] + (["club_ito_best.wav"] if pasos else [])
    audios = [auditar(carpeta / nombre) for nombre in nombres]
    ok = all(a["correcto"] for a in audios)
    datos = {
        "estado": "VERIFICADO" if ok else "REVISAR_AUDIO",
        "destino": destino,
        "modelo": "SonyResearch/ITO-Master",
        "uso": "Investigación no comercial, CC BY-NC 4.0",
        "pasos": pasos,
        "pesos": _leer(carpeta, "pesos.json"),
        "audios": audios,
        "salida": str(Path(destino) / nombres[-1]) if ok else None,
    }
    if pasos:
        datos.update(_leer(carpeta, "perdidas.json"))
    _guardar(carpeta / "auditoria.json", datos)
    return datos


async def _tarea(accion, **kwargs):
    try:
        return await accion(**kwargs)
    except club.ErrorDeUso as exc:
        return {"estado": "ERROR", "detalle": str(exc)}
    except (OSError, ValueError, KeyError, RuntimeError, TypeError, ImportError) as exc:
        return {"estado": "ERROR", "detalle": type(exc).__name__}


async def ejecutar(
    phrase,
    ito,
    midi,
    *,
    destino,
    mezcla,
    referencia,
    bpm,
    semilla,
    compases,
    pasos_phrase,
    pasos_ito,
    cuda,
    sin_red,
):
    carpeta = club.inside(destino)
    if carpeta == club.session():
        raise club.ErrorDeUso("Elige una carpeta nueva dentro de la sesión.")
    for nombre in (mezcla, referencia):
        ruta = club.inside(nombre)
        if not ruta.is_file() or ruta.suffix.lower() != ".wav":
            raise club.ErrorDeUso(
                "Se requieren la mezcla y la referencia WAV en la sesión."
            )
    with club._reservar(carpeta):
        carpeta.mkdir()

    def sub(nombre):
        return str(Path(destino) / nombre)

    async def audicion(archivo):
        salida = sub("Audicion")
        await club.run("escuchar.py", (club.inside(archivo),), salida)
        wav = club.inside(salida) / "Audicion.wav"
        medicion = await asyncio.to_thread(auditar, wav)
        return {
            "estado": "VERIFICADO" if medicion["correcto"] else "REVISAR_AUDIO",
            "salida": sub("Audicion/Audicion.wav") if medicion["correcto"] else None,
            "sintesis": "Piano eléctrico local",
            "medicion": medicion,
        }

    async def composicion():
        datos = await phrase(
            destino=sub("Phrase"),
            bpm=bpm,
            semilla=semilla,
            compases=compases,
            pasos=pasos_phrase,
            cuda=cuda,
            sin_red=sin_red,
        )
        partes, audio = await asyncio.gather(
            _tarea(midi, archivo=datos["midi"], destino=sub("Partes"), bpm=bpm),
            _tarea(audicion, archivo=datos["midi"]),
        )
        ok = "pistas" in partes and audio["estado"] == "VERIFICADO"
        return {
            "estado": "VERIFICADO" if ok else "PARCIAL",
            "inferencia": datos,
            "partes": partes,
            "audicion": audio,
        }

    idea, master = await asyncio.gather(
        _tarea(composicion),
        _tarea(
            ito,
            mezcla=mezcla,
            referencia=referencia,
            destino=sub("ITO"),
            pasos=pasos_ito,
            ejecutar=True,
            cuda=cuda,
            sin_red=sin_red,
        ),
    )
    estados = [idea["estado"], master["estado"]]
    resultado = {
        "estado": "VERIFICADO"
        if estados == ["VERIFICADO"] * 2
        else "ERROR"
        if estados == ["ERROR"] * 2
        else "PARCIAL",
        "destino": destino,
        "mezcla": mezcla,
        "referencia": referencia,
        "phrase": idea,
        "ito": master,
        "alcance": "El MIDI se entrega por separado. ITO procesa la mezcla de entrada. Diff2Mix no se ejecuta.",
    }
    _guardar(carpeta / "neural.json", resultado)
    return resultado
