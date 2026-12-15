"""Subgrave y bajo medio con articulación determinada por el bombo impreso."""

from functools import lru_cache
from itertools import pairwise

import numpy as np
from scipy import signal
from scipy.io import wavfile

from .base import add, emit, empty


def _curva(x):
    """Transición sin saltos de valor ni de pendiente en los extremos."""
    return 0.5 - 0.5 * np.cos(np.pi * np.clip(x, 0, 1))


def _detector(path, sr, n, beat):
    """Localiza transitorios en cuadros de 5 ms, incluidos los golpes fuera de pulso."""
    rate, x = wavfile.read(path, mmap=True)
    if rate != sr or x.shape != (n, 2) or x.dtype != np.float32:
        raise ValueError("El bombo debe compartir formato estéreo float32 y duración.")
    paso = round(0.005 * sr)
    mono = 0.5 * (x[:, 0] + x[:, 1])
    cuadros = np.pad(mono, (0, -n % paso)).reshape(-1, paso)
    rms = np.sqrt(np.mean(cuadros**2, axis=1))
    if not np.all(np.isfinite(rms)) or np.max(rms) < 1e-6:
        raise ValueError("Bombo vacío o con muestras no finitas.")
    techo = np.max(rms)
    previo = np.convolve(rms, np.ones(7) / 7)[: len(rms)]
    inicios = np.flatnonzero((rms > 0.08 * techo) & (rms > 3 * np.r_[0.0, previo[:-1]]))
    # Una anticipación de semicorchea y la siguiente negra son dos eventos.
    ataques = []
    for k in inicios:
        if not ataques or (k - ataques[-1]) * paso >= beat * 0.20:
            ataques.append(int(k))
    golpes = []
    reduccion = np.zeros(n, dtype=np.float32)
    for k, siguiente in pairwise([*ataques, len(rms)]):
        inicio = k * paso
        curva = rms[k : min(siguiente, k + max(1, round(0.44 * beat / paso)))]
        pico = np.max(curva)
        cola = (1 + np.flatnonzero(curva > 0.25 * pico)[-1]) * paso
        pausa = int(np.clip(0.61 * cola, 0.135 * beat, 0.24 * beat))
        fin = int(np.clip(0.56 * cola + 0.31 * beat, 0.40 * beat, 0.53 * beat))
        # La rampa anticipada evita recortar la nota que pasa bajo el siguiente golpe.
        ataque = round(0.007 * sr)
        a, b = max(0, inicio - ataque), min(n, inicio + fin)
        t = np.arange(a - inicio, b - inicio, dtype=np.float32)
        puerta = _curva(1 + t / ataque) * _curva((fin - t) / (fin - pausa))
        fuerza = min(1.0, float(pico / techo) * 1.3)
        np.maximum(reduccion[a:b], fuerza * puerta, out=reduccion[a:b])
        golpes.append((inicio, pausa, fin))
    if not golpes:
        raise ValueError("No se han identificado ataques en el bombo.")
    datos = {
        "golpes_detectados": len(golpes),
        "retencion_mediana_ms": round(
            float(np.median([g[1] for g in golpes])) * 1000 / sr, 1
        ),
        "recuperacion_mediana_ms": round(
            float(np.median([g[2] for g in golpes])) * 1000 / sr, 1
        ),
    }
    return reduccion, datos


@lru_cache(maxsize=80)
def _voz(sr, nota, longitud, medio):
    """Osciladores con fase inicial fija y caída rápida del brillo en el registro medio."""
    t = np.arange(longitud, dtype=np.float64) / sr
    hz = 440 * 2 ** ((nota - 69) / 12)
    fase = 2 * np.pi * hz * (t + 0.0007 * (1 - np.exp(-t / 0.018)))
    if medio:
        # Pulso estrecho y sierra oscura. El cambio de timbre deja hueco a la respuesta.
        opaca = np.zeros(len(t))
        brillante = np.zeros(len(t))
        for h in range(1, 15):
            parcial = np.sin(h * fase + 0.13 * (h % 4)) / h
            opaca += parcial * np.exp(-(h**2) / 16)
            brillante += parcial * np.sin(h * np.pi * 0.32)
        color = 0.12 + 0.83 * np.exp(-t / 0.073)
        onda = np.tanh(1.55 * (opaca + color * (brillante - opaca)))
        # Reforzar el segundo armónico y compensar el filtro paso alto en las notas graves.
        onda += 0.26 * np.sin(2 * fase)
        onda *= (0.32 + 0.68 * np.exp(-t / 0.126)) * 2 ** ((42 - nota) / 20)
        ataque, caida = 0.0045, 0.021
    else:
        onda = np.sin(fase) + 0.097 * np.sin(2 * fase) + 0.041 * np.sin(3 * fase)
        onda *= 0.90 + 0.10 * np.exp(-t / 0.115)
        ataque, caida = 0.012, 0.034
    env = _curva(t / ataque) * _curva((t[-1] - t) / caida)
    return (env * onda).astype(np.float32)


# Posición y duración en semicorcheas, semitonos desde la fundamental y acento.
_PROFUNDO = (
    ((0, 3.8, 0, 1), (4, 3.9, 0, 0.94), (8, 3.5, 0, 0.98), (12, 3.4, 0, 0.95)),
    (
        (0, 3.5, 0, 1),
        (4, 2.8, 0, 0.92),
        (7, 0.85, 7, 0.69),
        (8, 3.9, 0, 1),
        (12, 3.8, 0, 0.94),
    ),
    ((0, 3.9, 0, 1), (4, 3.25, 0, 0.96), (8, 3.05, 0, 1), (11.5, 4.1, 0, 0.97)),
    ((0, 3.4, 0, 1), (4, 3.9, 0, 0.92), (8, 3.8, 0, 1), (13, 1.8, 0, 0.92)),
)
_RESPUESTA = (
    (
        (2, 1.34, 12, 1),
        (5, 0.76, 12, 0.68),
        (7, 0.73, 19, 0.73),
        (10, 1.6, 12, 0.94),
        (14, 1.12, 12, 0.91),
    ),
    (
        (2, 0.84, 12, 1),
        (3, 0.64, 24, 0.47),
        (6, 1.44, 12, 0.88),
        (9, 0.8, 19, 0.66),
        (11, 0.8, 12, 0.86),
        (14, 1.55, 12, 0.98),
    ),
    (
        (2, 1.45, 12, 1),
        (6, 1.18, 12, 0.87),
        (9, 0.83, 12, 0.75),
        (11, 1.13, 19, 0.71),
        (14, 0.84, 12, 0.96),
        (15, 0.55, 24, 0.53),
    ),
    (
        (1, 0.74, 12, 0.79),
        (3, 0.79, 19, 0.71),
        (6, 1.6, 12, 0.96),
        (10, 1.4, 12, 1),
        (13, 0.78, 12, 0.68),
        (15, 0.73, 19, 0.69),
    ),
)


def _patron(i, bar, medio):
    bloque = bar["section"]
    if bloque == "break":
        return ((6, 1.95, 12, 0.41),) if medio else ((0, 15.9, 0, 0.82),)
    if bloque in {"intro", "outro", "build"}:
        return ((2, 1.1, 12, 0.79), (10, 1.5, 12, 0.7)) if medio else _PROFUNDO[0]
    offset = {"drop2": 1, "reprise": 2}.get(bloque, 0)
    if medio:
        return _RESPUESTA[(i + offset) % 4]
    return _PROFUNDO[(i + offset) % 4]


def _pista(plan, out, reduccion, medio):
    sr, beat = plan["sr"], plan["beat"]
    rng = np.random.default_rng(plan["seed"] + (419 if medio else 411))
    x = empty(plan)
    notas = []
    for i, bar in enumerate(plan["bars"]):
        if bar["bass"] <= 0:
            continue
        for paso, dur, semitonos, acento in _patron(i, bar, medio):
            if paso >= 12 and bar["fill"] > 0.72:
                continue
            # Las semicorcheas débiles del registro medio entran ligeramente tarde.
            swing = 0.019 if medio and paso % 2 == 1 else 0
            pos = 4 * i + paso / 4 + swing
            nota = bar["root"] + semitonos
            fuerza = float(bar["bass"] * acento * rng.uniform(0.965, 1))
            longitud = round(dur * beat / 4)
            add(x, round(pos * beat), _voz(sr, nota, longitud, medio), fuerza)
            notas.append((pos, longitud / beat, nota, max(1, round(118 * fuerza))))
    if medio:
        # El carácter estéreo se limita a las componentes superiores del bajo.
        filtro = signal.butter(4, 138, fs=sr, btype="highpass", output="sos")
        x[:, 0] = signal.sosfilt(filtro, x[:, 0])
        x[:, 1] = x[:, 0]
        alto = signal.butter(2, 410, fs=sr, btype="highpass", output="sos")
        brillo = signal.sosfilt(alto, x[:, 0]).astype(np.float32)
        d = round(sr * 0.008)
        x[d:, 0] += 0.11 * brillo[:-d]
        x[d:, 1] -= 0.11 * brillo[:-d]
    profundidad = 0.68 if medio else 0.935
    solape = reduccion >= 0.8
    antes = x[solape].ravel()
    x *= 1 - profundidad * reduccion[:, None]
    despues = x[solape].ravel()
    # El análisis usa la misma máscara y se efectúa antes de normalizar la pista.
    delta = 10 * np.log10(
        (np.dot(despues, despues) + 1e-14) / (np.dot(antes, antes) + 1e-14)
    )
    pista = emit(plan, out, 3 if medio else 2, "Bajo" if medio else "Sub", x, notas)
    return {**pista, "cambio_energia_durante_ataques_db": round(float(delta), 2)}


def producir(plan, out):
    """Genera ambos registros a partir de la armonía y los ataques del bombo real."""
    reduccion, datos = _detector(
        out / "01_Bombo.wav", plan["sr"], plan["n"], plan["beat"]
    )
    pistas = [_pista(plan, out, reduccion, medio) for medio in (False, True)]
    return {
        "decision": "Subgrave mono sobre la fundamental y bajo medio sincopado con respuestas de quinta y octava. La envolvente del bombo determina el hueco de ambos registros.",
        "sidechain": datos,
        "pistas": pistas,
    }
