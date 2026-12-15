"""Rejilla común, mezcla de voces, escritura de notas e intercambio entre agentes."""

import json
from pathlib import Path

import numpy as np
from scipy import signal
from scipy.io import wavfile

PISTAS = (
    "Bombo",
    "Sub",
    "Bajo",
    "Palmas",
    "HatCerrado",
    "HatAbierto",
    "Shaker",
    "Percusion",
    "Pad",
    "Arpegio",
    "Motivo",
    "Respuesta",
    "Eco",
    "Transiciones",
)


def archivo(index):
    return f"{index:02d}_{PISTAS[index - 1]}.wav"


def guardar(ruta, datos):
    def convertir(valor):
        if isinstance(valor, np.generic):
            return valor.item()
        raise TypeError(type(valor).__name__)

    with Path(ruta).open("x", encoding="utf-8") as f:
        json.dump(
            datos, f, ensure_ascii=False, indent=2, allow_nan=False, default=convertir
        )


def empty(plan):
    return np.zeros((plan["n"], 2), dtype=np.float32)


def add(x, at, voice, gain=1.0, pan=0.0):
    """Suma mono o estéreo en un desplazamiento absoluto en muestras."""
    at = round(at)
    lo, hi = max(at, 0), min(at + len(voice), len(x))
    if hi <= lo:
        return
    v = np.asarray(voice[lo - at : hi - at])
    if v.ndim == 1:
        v = v[:, None]
    pan = max(-1.0, min(1.0, float(pan)))
    niveles = np.array([1 - max(0, pan), 1 + min(0, pan)], dtype=np.float32) * gain
    x[lo:hi] += v * niveles


def emit(plan, out, index, name, x, notes=None):
    """Acondiciona el audio antes del balance. Modifica el búfer recibido."""
    if not 1 <= index <= len(PISTAS) or name != PISTAS[index - 1]:
        raise ValueError(f"Rol de pista desconocido {index} {name}.")
    if x.shape != (plan["n"], 2) or not np.isfinite(x).all():
        raise ValueError(f"Forma o muestras incorrectas en {name}.")
    sr = plan["sr"]
    # Filtro subsónico, con el mismo estado inicial en ambos canales.
    sos = signal.butter(2, 17, "highpass", fs=sr, output="sos")
    estado = np.zeros((len(sos), 2, 2))
    for pos in range(0, len(x), 2**18):
        parte = x[pos : pos + 2**18]
        parte[:], estado = signal.sosfilt(sos, parte, axis=0, zi=estado)
    n = min(len(x) // 2, round(sr * 0.008))
    rampa = np.sin(np.linspace(0, np.pi / 2, n))[:, None] ** 2
    x[:n] *= rampa
    x[-n:] *= rampa[::-1]
    pico = max(float(x.max()), -float(x.min()))
    if pico < 1e-8:
        raise ValueError(f"Pista vacía en {name}.")
    x *= (10 ** (-6 / 20)) / pico
    ruta = Path(out) / archivo(index)
    with ruta.open("xb") as f:
        wavfile.write(f, sr, x.astype("float32", copy=False))
    notas = [] if notes is None else list(notes)
    if notas:
        guardar(ruta.with_suffix(".json"), notas)
    return {
        "archivo": ruta.name,
        "notas": len(notas),
        "muestras": len(x),
        "pico_dbfs": -6.0,
    }
