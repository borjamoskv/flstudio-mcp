"""Motivo de PhraseLDM, respuesta contrapuntística y retornos de espacio."""

import hashlib
from collections import defaultdict
from pathlib import Path

import mido
import numpy as np
from scipy import signal

from .base import add, emit, empty


def _ventanas(fuente):
    """Ventanas de dos compases. De cada acorde se toma la nota superior."""
    midi = mido.MidiFile(fuente)
    for pista, track in enumerate(midi.tracks):
        tick = 0
        pares = {}
        quant = {}
        for msg in track:
            tick += msg.time
            if msg.type not in ("note_on", "note_off") or msg.channel == 9:
                continue
            clave = msg.channel, msg.note
            if msg.type == "note_on" and msg.velocity:
                pares[clave] = tick, msg.velocity
            elif clave in pares:
                ini, vel = pares.pop(clave)
                paso = round(ini * 4 / midi.ticks_per_beat)
                dur = max(1, round((tick - ini) * 4 / midi.ticks_per_beat))
                if paso not in quant or msg.note > quant[paso][0]:
                    quant[paso] = msg.note, dur, vel, ini
        ventanas = defaultdict(list)
        for paso, valor in sorted(quant.items()):
            for bloque in (paso // 16 - 1, paso // 16):
                if bloque >= 0:
                    ventanas[bloque].append((paso - bloque * 16, *valor))
        for bloque, notas in ventanas.items():
            if len(notas) < 3 or len({n[1] for n in notas}) < 2:
                continue
            pasos, alturas = zip(*[(n[0], n[1]) for n in notas])
            saltos = np.abs(np.diff(alturas))
            amplitud = max(alturas) - min(alturas)
            # Frase cantable, síncopas, un intervalo de identidad y sitio para contestar.
            puntos = (
                10
                - 0.9 * abs(len(notas) - 8)
                - 0.4 * abs(amplitud - 7)
                - 0.55 * abs(len(set(alturas)) - 4)
                - 0.7 * np.sum(np.maximum(saltos - 7, 0))
                + 1.5 * (3 <= max(saltos) <= 7)
                + 1.5 * (max(np.diff(pasos)) >= 6)
                + 1.5 * (sum(p % 4 != 0 for p in pasos) >= 4)
                + 1.5 * (pasos[0] <= 3 and pasos[-1] >= 16)
                + 1.0 * (min(alturas) >= 59)
                + 2.5 * (3 <= sum(p < 16 for p in pasos) <= len(pasos) - 3)
                + 1.0 * (min(np.diff(pasos)) >= 2)
            )
            yield float(puntos), pista, bloque, notas


def _cerca(nota, clases, minimo=60, maximo=82):
    opciones = (n for n in range(minimo, maximo + 1) if n % 12 in clases)
    return min(opciones, key=lambda n: abs(n - nota))


def _partes(barras, motivo):
    escala = {6, 8, 9, 11, 1, 2, 4}
    principal, respuesta = [], []
    for i, b in enumerate(barras):
        fuerza, seccion = b["lead"], b["section"]
        if not fuerza:
            continue
        acorde = {n % 12 for n in b["chord"]} & escala
        if not acorde:
            acorde = escala
        par = i % 8 // 2
        # Dos ciclos de llamada, apertura en el segundo drop, inversión en la vuelta.
        alto = seccion == "drop2" and (i // 8) % 3 == 1
        giro = seccion == "reprise"
        ancla = _cerca((69, 69, 73, 71)[par] + 5 * alto - 3 * giro, acorde)
        color = {
            "groove": 0,
            "break": 1,
            "build": 2,
            "drop1": 3,
            "drop2": 4,
            "reprise": 2,
        }[seccion]
        pasos = [n for n in motivo if n[0] // 16 == i % 2]
        ocupados = []
        for j, (paso, original, dur, vel, _) in enumerate(pasos):
            p = paso % 16
            if (seccion in {"groove", "build"} and j % 2) or (
                b["fill"] > 0.8 and p >= 12
            ):
                continue
            if seccion == "break" and dur == 1 and fuerza <= 0.5:
                continue
            delta = original - motivo[0][1]
            n = ancla + (-delta if giro else delta)
            if paso >= 24 and par == 3:
                n = ancla - (3 if giro else 7)
            if seccion == "groove":
                n -= 12
            tono = _cerca(
                n,
                acorde if p == 0 or dur >= 6 else escala,
                54 if seccion == "groove" else 60,
            )
            hueco = pasos[j + 1][0] - paso if j + 1 < len(pasos) else 16 - p
            limite = 6 if seccion == "break" else 4 if color >= 3 else 3
            largo = min(hueco, dur, limite)
            toque = min(127, round((vel * 0.38 + (75 if not p % 4 else 54)) * fuerza))
            principal.append((4 * i + p / 4, largo, tono, max(1, toque), color))
            ocupados.extend(range(p, p + largo))
        # La contestación de vidrio entra en los huecos de la voz principal.
        if not i % 2 or b["fill"] >= 0.8:
            continue
        blancos = (
            [(3, 73), (13, 76), (15, 71)] if par % 2 else [(5, 76), (12, 73), (14, 76)]
        )
        for p, n in blancos:
            if p in ocupados or p + 1 in ocupados:
                continue
            tono = _cerca(n + 3 * alto - 5 * giro, acorde)
            toque = max(1, round((84 + 12 * (p == 12)) * fuerza))
            respuesta.append((4 * i + p / 4, min(2, 16 - p), tono, toque, color))
    if not respuesta and principal:
        respuesta = [
            (t + 0.5, d, _cerca(n + 7, escala), v, c)
            for t, d, n, v, c in principal[::4]
            if t + 0.5 < 4 * len(barras)
        ]
    return principal, respuesta


def _voz(sr, beat, tono, dur, color, respuesta):
    """Pluck con tres osciladores de parciales limitados y vidrio de síntesis FM."""
    sostenido = dur * beat * 0.225 / sr
    t = np.arange(round(sr * (sostenido + 0.24))) / sr
    f = 440 * 2 ** ((tono - 69) / 12)
    ataque = 0.003 if respuesta else 0.006
    envolvente = (1 - np.exp(-t / ataque)) * np.exp(-t * (4.7 if respuesta else 2.4))
    suelta = np.clip((t - sostenido) / 0.24, 0, 1)
    envolvente *= (1 - suelta) ** 3
    fase = (
        2
        * np.pi
        * f
        * (t - 0.0006 * np.exp(-65 * t) + 0.000045 * np.sin(2 * np.pi * 5.1 * t))
    )
    abierto = color / 4
    brillo = 0.55 + 0.45 * abierto
    if respuesta:
        centro = np.sin(fase + 1.6 * np.sin(fase * 2.013) * np.exp(-13 * t))
        centro += 0.31 * np.sin(2.998 * fase) * np.exp(-5 * t)
    else:
        centro = 1.03 * np.sin(fase) + 0.37 * np.sin(fase * 2) * np.exp(-3 * t)
        # Breve refuerzo de presencia al abrir el filtro en los estribillos.
        centro += (
            brillo
            * (
                0.32 * np.sin(3 * fase)
                + 0.31 * np.sin(5 * fase)
                + 0.27 * np.sin(6 * fase)
            )
            * np.exp(-7 * t)
        )
    canales = []
    for lado in (-1, 1):
        p = fase * 2 ** (lado * 6 / 1200) + lado * 0.17
        u = np.zeros_like(p)
        for k in range(1, min(15, int(0.4 * sr / f))):
            u += (
                np.sin(k * p) * np.exp(-(k - 1) * (0.35 - 0.28 * abierto + 3.1 * t)) / k
            )
        canales.append(
            (centro + u * brillo * (0.24 if respuesta else 0.74)) * envolvente
        )
    return np.column_stack(canales).astype(np.float32)


def _tocar(plan, notas, respuesta):
    x = empty(plan)
    beat = plan["beat"]
    cache = {}
    eventos = []
    for t, d, n, v, c in notas:
        clave = d, n, c
        if clave not in cache:
            cache[clave] = _voz(plan["sr"], beat, n, d, c, respuesta)
        pan = 0.25 * np.sin(t * 1.1) if respuesta else 0.05 * np.cos(0.41 * t)
        add(x, round(beat * t), cache[clave], v / 112, pan)
        eventos.append((t, 0.225 * d, n, v))
    return x, eventos


def _ecos(plan, envio):
    """Ping pong de corchea con puntillo, difusión estéreo decorrelacionada."""
    sr, beat = plan["sr"], plan["beat"]
    rng = np.random.default_rng(plan["seed"] + 132)
    x = empty(plan)
    for k in range(1, 6):
        add(x, round(beat * 0.75 * k), envio, 0.57 ** (k - 1), 0.70 * (-1) ** k)
    t = np.arange(sr * 2) / sr
    for lado in range(2):
        ir = (
            rng.standard_normal(len(t))
            * np.exp(-3.5 * t)
            * np.clip((t - 0.026) * 38, 0, 1)
        )
        ir = (0.73 * ir / np.linalg.norm(ir)).astype(np.float32)
        x[:, lado] += signal.oaconvolve(envio[:, lado], ir)[: len(x)]
    filtro = signal.butter(2, [350, 5500], btype="bandpass", fs=sr, output="sos")
    return signal.sosfilt(filtro.astype(np.float32), x, axis=0)


def producir(plan, out, fuente: Path):
    candidatos = list(_ventanas(fuente))
    if not candidatos:
        raise ValueError(
            "Se necesita una pista melódica con tres notas y dos alturas en dos compases."
        )
    puntos, pista, bloque, motivo = max(candidatos, key=lambda c: c[0])
    principal, respuesta = _partes(plan["bars"], motivo)
    directo, notas = _tocar(plan, principal, False)
    replicas, contestacion = _tocar(plan, respuesta, True)
    ambiente = _ecos(plan, directo + 0.7 * replicas)
    beat = plan["beat"]
    bombeo = np.interp(
        np.arange(beat) / beat, [0, 0.04, 0.13, 0.43, 0.93, 1], [1, 0.98, 0.59, 0, 0, 1]
    ).astype(np.float32)
    for i, b in enumerate(plan["bars"]):
        zona = slice(4 * i * beat, 4 * (i + 1) * beat)
        curva = b["kick"] * np.tile(bombeo, 4)[:, None]
        # Preparar la envolvente del siguiente bombo durante los últimos 33 ms.
        if i + 1 < len(plan["bars"]):
            inicio = round(beat * 0.93)
            curva[inicio - beat :, 0] = bombeo[inicio:] * plan["bars"][i + 1]["kick"]
        directo[zona] *= 1 - 0.22 * curva
        replicas[zona] *= 1 - 0.30 * curva
        ambiente[zona] *= 1 - 0.55 * curva
    return {
        "midi_sha256": hashlib.sha256(Path(fuente).read_bytes()).hexdigest(),
        "candidatos": len(candidatos),
        "puntuacion": round(puntos, 2),
        "pista_midi_base_cero": pista,
        "compases_midi": [bloque + 1, bloque + 2],
        "campos_motivo": [
            "paso_16",
            "nota_midi",
            "duracion_16",
            "velocidad",
            "tick_original",
        ],
        "motivo": motivo,
        "criterios": "Contorno cantable, síncopas, intervalo destacado y huecos para contestar.",
        "decision": "Voz superior a semicorcheas, transporte a Fa sostenido menor y ajuste al acorde. Inversión en la reprise. Retorno estéreo a tres semicorcheas.",
        "pistas": [
            emit(plan, out, 11, "Motivo", directo, notas),
            emit(plan, out, 12, "Respuesta", replicas, contestacion),
            emit(plan, out, 13, "Eco", ambiente),
        ],
    }
