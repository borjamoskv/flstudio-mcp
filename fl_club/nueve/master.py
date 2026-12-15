"""Máster transparente con control de pico real y limitación estéreo enlazada."""

import math
import wave
from pathlib import Path

import numpy as np
from scipy import ndimage, signal
from scipy.io import wavfile

from ..auditar import auditar
from ..medidor import medir

TECHO = -1.2
LIMITE = 4.0
CRUCE = 105


def _centrar(x, sr):
    # Conserva la suma mono y evita rotaciones de fase entre los dos canales.
    lado = (x[:, 0] - x[:, 1]) * 0.5
    filtro = signal.butter(2, CRUCE, "highpass", fs=sr, output="sos")
    delta = (signal.sosfiltfilt(filtro, lado) - lado).astype("float32")
    x[:, 0] += delta
    x[:, 1] -= delta


def _picos(x, paso):
    """Máximos en ventanas de 1 ms. El solape cubre los extremos del FIR."""
    p = np.zeros(math.ceil(len(x) / paso), dtype=np.float64)
    for i in range(0, len(p), 4096):
        a, b = i * paso, min((i + 4096) * paso, len(x))
        ini = max(0, a - 32)
        bloque = signal.resample_poly(
            x[ini : b + 32], 4, 1, axis=0, window=("kaiser", 9.0)
        )
        v = np.abs(bloque[(a - ini) * 4 : (b - ini) * 4]).max(axis=1)
        v = np.pad(v, (0, (-len(v)) % (4 * paso)))
        valores = v.reshape(-1, 4 * paso).max(axis=1)
        p[i : i + len(valores)] = valores
    return 20 * np.log10(np.maximum(p, 1e-12))


def _suavizar_puntas(x, techo):
    """Saturación suave estéreo solo en picos aislados. Remuestrea el residuo a 4x."""
    limite = 10 ** (techo / 20)
    rodilla = limite * 10 ** (-1.9 / 20)
    amplitud = limite - rodilla
    y = x.copy()
    afectadas = 0
    for i in range(0, len(x), 2**16):
        a, b = max(0, i - 64), min(len(x), i + 2**16)
        bloque = x[a : b + 64]
        if np.max(np.abs(bloque)) < rodilla * 0.8:
            continue
        senal = signal.resample_poly(bloque, 4, 1, axis=0, window=("kaiser", 9.0))
        v = np.max(np.abs(senal), axis=1)
        mascara = v > rodilla
        afectadas += np.count_nonzero(mascara[(i - a) * 4 : (b - a) * 4])
        if not mascara.any():
            continue
        maximo = v[mascara]
        ganancia = (
            rodilla + amplitud * np.tanh((maximo - rodilla) / amplitud)
        ) / maximo
        dif = np.zeros_like(senal)
        dif[mascara] = senal[mascara] * (ganancia[:, None] - 1)
        y[i:b] += signal.resample_poly(dif, 1, 4, axis=0, window=("kaiser", 9.0))[
            i - a : b - a
        ]
    return y, round(100 * afectadas / (len(x) * 4), 5)


def _envolvente(picos):
    # Ventana de anticipación centrada. La guarda incluye la interpolación.
    curva = ndimage.maximum_filter1d(picos, 9, mode="nearest")
    # Recuperación de 4 dB en 80 ms, sin reiniciar la rampa en cada bloque.
    tiempo = np.arange(len(curva)) * 0.05
    return np.maximum.accumulate(curva + tiempo) - tiempo


def _procesar(x, curva, paso, margen, objetivo):
    ganancia = min(objetivo, margen + LIMITE)
    reduccion = np.maximum(0, curva - curva.max() + ganancia - margen)
    for _ in range(2):
        reduccion = ndimage.uniform_filter1d(reduccion, 3, mode="nearest")
    atenuacion = 10 ** ((ganancia - reduccion) / 20)
    posiciones = np.arange(len(curva)) * paso + paso / 2
    y = np.empty_like(x)
    for a in range(0, len(x), 2**18):
        b = min(a + 2**18, len(x))
        g = np.interp(np.arange(a, b), posiciones, atenuacion)
        y[a:b] = x[a:b] * g[:, None]
    return y, ganancia, reduccion


def _escribir(ruta, y, sr, seed):
    """TPDF de dos LSB pico a pico, cuantización única y orden little endian."""
    rng = np.random.default_rng(seed)
    with ruta.open("xb") as f, wave.open(f, "wb") as w:
        w.setparams((2, 3, sr, len(y), "NONE", "not compressed"))
        for pos in range(0, len(y), 65536):
            x = y[pos : pos + 65536].astype("float64")
            pcm = np.rint(x * 2**23 + rng.random(x.shape) - rng.random(x.shape))
            if not np.isfinite(pcm).all() or pcm.min() < -(2**23) or pcm.max() >= 2**23:
                raise ValueError("El máster no cabe en PCM24 sin recorte.")
            w.writeframesraw(
                pcm.astype("<i4").view("u1").reshape(-1, 4)[:, :3].tobytes()
            )


def producir(plan, destino: Path, lufs: float) -> dict:
    """Controlar picos antes del dither y volver a medir el archivo final."""
    ruta = destino / "Master_24.wav"
    sr, x = wavfile.read(destino / "Mezcla.wav")
    if (
        not -24 <= lufs <= -7
        or sr != plan["sr"]
        or x.dtype != np.float32
        or x.shape != (plan["n"], 2)
        or len(x) < sr
        or not np.isfinite(x).all()
    ):
        raise ValueError("Revisa el objetivo y el formato de la mezcla.")
    antes = medir(x, sr)
    if antes["lufs"] < -55:
        raise ValueError("La mezcla no tiene suficiente señal.")
    _centrar(x, sr)
    paso = round(sr / 1000)
    curva = _envolvente(_picos(x, paso))
    margen = TECHO - 0.02 - float(curva.max())
    objetivo = lufs - antes["lufs"]
    previas = float(curva.max())
    fraccion = 0.0
    if objetivo > margen + LIMITE:
        techo_puntas = max(previas - 4.0, TECHO - objetivo + LIMITE - 1.0)
        candidato, afectadas = _suavizar_puntas(x, techo_puntas)
        if afectadas < 0.7:
            x, fraccion = candidato, afectadas
            curva = _envolvente(_picos(x, paso))
            margen = TECHO - 0.02 - float(curva.max())
    y, ganancia, reduccion = _procesar(x, curva, paso, margen, objetivo)
    nivel = medir(y, sr)
    # Si la limitación restó sonoridad, recalcular desde la mezcla original.
    deficit = lufs - nivel["lufs"]
    if deficit > 0.08 and ganancia < margen + LIMITE:
        y, ganancia, reduccion = _procesar(x, curva, paso, margen, objetivo + deficit)
        nivel = medir(y, sr)
    # FFmpeg redondea sus lecturas a décimas. Incluimos 0,05 dB de tolerancia.
    estimado = max(nivel["dbtp"] + 0.05, float(_picos(y, paso).max()))
    ajuste = min(lufs - nivel["lufs"], TECHO - 0.01 - estimado)
    y *= 10 ** (ajuste / 20)
    _escribir(ruta, y, sr, plan["seed"] + 8)
    despues = auditar(ruta)
    if (
        not despues["correcto"]
        or max(despues["dbtp"], despues["pico_extremos_4x_db"], despues["pico_dbfs"])
        > TECHO
    ):
        raise ValueError("No se pudo garantizar el techo de pico real del máster.")
    return {
        "motor": "DSP local, filtro lateral de fase cero, saturación selectiva de picos aislados y limitador enlazado con detección 4x y dither TPDF",
        "decision": "Se priorizó el margen de pico y la pegada."
        if lufs - despues["lufs"] > 0.15
        else "Objetivo de sonoridad alcanzado dentro del margen.",
        "archivo": ruta.name,
        "objetivo_lufs": lufs,
        "techo_dbtp": TECHO,
        "cruce_lateral_hz": CRUCE,
        "ganancia_db": round(ganancia + ajuste, 3),
        "porcentaje_saturacion_4x": fraccion,
        "recorte_suave_db": round(previas - float(curva.max()), 3),
        "reduccion_max_db": round(float(reduccion.max()), 3),
        "reduccion_media_db": round(float(reduccion.mean()), 3),
        "antes": antes,
        "despues": despues,
    }
