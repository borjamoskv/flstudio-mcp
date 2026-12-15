"""Conserva la rejilla, el fraseo, las notas y el mapa de secciones para FL Studio."""

import csv
import json
from collections import defaultdict

import mido

from .base import PISTAS, archivo

PPQ = 960
# Canales separados, incluso para los distintos elementos de percusión.
CANALES = (9, 0, 1, 2, 3, 4, 5, 6, 7, 8, 10, 11)
SECCIONES = {
    "intro": "Entrada DJ",
    "groove": "Pulso",
    "drop1": "Primer drop",
    "break": "Interludio",
    "build": "Subida",
    "drop2": "Segundo drop",
    "reprise": "Variacion",
    "outro": "Salida DJ",
}


def _secuencia(nombre, eventos, canal, longitud):
    """Un note-off precede a la siguiente pulsación de la misma altura."""
    alturas = defaultdict(dict)
    for pos, dur, tono, vel in eventos:
        tick = max(0, round(pos * PPQ))
        if tick >= longitud:
            continue
        fin = min(longitud, tick + max(1, round(dur * PPQ)))
        tono, vel = int(tono), min(127, max(1, round(vel)))
        if not 0 <= tono <= 127 or dur <= 0:
            raise ValueError(f"Nota inválida en {nombre}.")
        alturas[tono][tick] = max((vel, fin), alturas[tono].get(tick, (0, 0)))
    lista = []
    for tono, inicios in alturas.items():
        ticks = sorted(inicios)
        for t, sig in zip(ticks, [*ticks[1:], longitud], strict=True):
            vel, fin = inicios[t]
            lista.extend([(t, 1, tono, vel), (min(sig, fin), 0, tono, 0)])
    if not lista:
        raise ValueError(f"No hay notas en {nombre}.")
    pista = mido.MidiTrack([mido.MetaMessage("track_name", name=nombre)])
    previo = 0
    for t, on, tono, vel in sorted(lista):
        pista.append(
            mido.Message(
                "note_on" if on else "note_off",
                note=tono,
                channel=canal,
                velocity=vel,
                time=t - previo,
            )
        )
        previo = t
    pista.append(mido.MetaMessage("end_of_track", time=longitud - previo))
    return pista


def exportar(plan, crudos, destino):
    beat = plan["beat"]
    total = 4 * len(plan["bars"]) * PPQ
    meta = mido.MidiTrack(
        [
            mido.MetaMessage("time_signature", numerator=4, denominator=4),
            mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(plan["bpm"])),
            mido.MetaMessage("key_signature", key="F#m"),
        ]
    )
    cambios = []
    previo = 0
    for i, b in enumerate(plan["bars"]):
        if i and b["section"] == plan["bars"][i - 1]["section"]:
            continue
        t = 4 * i * PPQ
        nombre = SECCIONES[b["section"]]
        meta.append(mido.MetaMessage("marker", text=nombre, time=t - previo))
        previo = t
        cambios.append(
            {
                "compas": i + 1,
                "seccion": nombre,
                "segundo": round(i * 4 * beat / plan["sr"], 4),
            }
        )
    meta.append(mido.MetaMessage("end_of_track", time=total - previo))
    with (destino / "Secciones.csv").open("x", encoding="utf-8", newline="") as f:
        csvout = csv.DictWriter(f, fieldnames=("compas", "seccion", "segundo"))
        csvout.writeheader()
        csvout.writerows(cambios)
    carpeta = destino / "MIDI"
    carpeta.mkdir()
    pistas, medidas = [meta], {}
    for i, canal in enumerate(CANALES, 1):
        notas = (crudos / archivo(i)).with_suffix(".json")
        nombre = notas.stem
        pista = _secuencia(
            nombre, json.loads(notas.read_text(encoding="utf-8")), canal, total
        )
        pistas.append(pista)
        medidas[PISTAS[i - 1]] = sum(e.type == "note_on" for e in pista)
        mido.MidiFile(type=1, ticks_per_beat=PPQ, tracks=[meta, pista]).save(
            carpeta / f"{nombre}.mid"
        )
    ruta = destino / "Contraluz.mid"
    mido.MidiFile(type=1, ticks_per_beat=PPQ, tracks=pistas).save(ruta)
    leido = mido.MidiFile(ruta)
    if len(leido.tracks) != len(pistas) or any(
        sum(e.time for e in p) != total for p in leido.tracks
    ):
        raise ValueError("El MIDI final ha perdido la alineación de las pistas.")
    return {
        "secciones": cambios,
        "notas": medidas,
        "total": sum(medidas.values()),
        "ppq": PPQ,
    }
