"""Bombo mono sintetizado a doble frecuencia y seleccionado por medición."""

import numpy as np
from scipy import signal

from .base import add, emit, empty


def _pulso(sr, beat, tono, caida, maza, semilla):
    """Seno con barrido continuo, parche saturado y fricción de maza."""
    fs = 2 * sr
    t = np.arange(round(1.3 * beat)) / fs
    # Integral del barrido de afinación. Cada capa arranca en la misma fase.
    ciclos = tono * t
    for hz, tau in ((620, 0.00072), (163, 0.0058), (31, 0.019)):
        ciclos -= hz * tau * np.expm1(-t / tau)
    fase = 2 * np.pi * ciclos
    cuerpo = np.sin(fase) + 0.13 * np.exp(-t / 0.075) * np.sin(2 * fase)
    envolvente = np.exp(-((np.maximum(t - 0.016, 0) / caida) ** 1.65))
    parche = np.tanh((1.45 + 0.65 * np.exp(-t / 0.015)) * cuerpo * envolvente)

    ruido = np.random.default_rng(semilla).standard_normal(len(t))
    banda = signal.butter(2, [1300, 6200], btype="bandpass", fs=fs, output="sos")
    roce = signal.sosfilt(banda, ruido)
    mazo = np.sin(2 * np.pi * (810 * t - 3.2 * np.expm1(-t / 0.0015)))
    ataque = (mazo + 1.5 * roce) * np.exp(-t / 0.0058)
    golpe = np.tanh(1.2 * parche) + maza * np.tanh(ataque)
    golpe *= np.sin(np.minimum(t / 0.00042, 1) * np.pi / 2) ** 2

    # Recortar la energía subsónica y asegurar extremos sin salto.
    filtro = signal.butter(2, 20, fs=fs, btype="highpass", output="sos")
    golpe = signal.resample_poly(signal.sosfilt(filtro, golpe), 1, 2)
    golpe[0] = 0.0
    cola = round(0.23 * beat)
    golpe[-cola:] *= np.cos(np.linspace(0, np.pi / 2, cola)) ** 2
    return (golpe / np.max(np.abs(golpe))).astype(np.float32)


def _medir(pulso, sr, beat):
    """Comparar la pegada, la afinación y el hueco para la entrada del bajo."""
    x = pulso.astype(float)
    tramo = x[round(0.035 * sr) : round(0.160 * sr)]
    hz, p = signal.periodogram(tramo, sr, window="hann", nfft=sr * 2)
    dominante = hz[np.argmax(p)]
    cuerpo = np.mean(x[round(0.015 * sr) : round(0.085 * sr)] ** 2)
    transitorio = x[: round(0.012 * sr)]
    filtro = signal.butter(3, [1400, 6200], fs=sr, btype="bandpass", output="sos")
    brillo = np.mean(signal.sosfilt(filtro, transitorio) ** 2)
    cola = np.mean(x[round(beat * 0.45) :] ** 2)
    return {
        "cuerpo_hz": float(dominante),
        "ataque_db": round(float(10 * np.log10(brillo / cuerpo)), 2),
        "cola_db": round(float(10 * np.log10(cola / cuerpo)), 2),
        "cresta_db": round(float(10 * np.log10(np.max(x**2) * beat / np.sum(x**2))), 2),
    }


def _seleccion(sr, beat, semilla):
    """Distancia a la zona de cuerpo, ataque y cresta objetivo."""
    pulsos = {}
    opciones = {}
    for nombre, tono, fraccion, maza in (
        ("redondo", 49.0, 0.25, 0.13),
        ("centrado", 51.91, 0.195, 0.29),
        ("corto", 54.5, 0.17, 0.40),
    ):
        pulso = _pulso(sr, beat, tono, fraccion * beat / sr, maza, semilla)
        m = _medir(pulso, sr, beat)
        error = (
            ((m["cuerpo_hz"] - 52) / 3) ** 2
            + ((m["ataque_db"] + 19.5) / 4) ** 2
            + ((m["cresta_db"] - 11) / 2) ** 2
            + (max(0.0, m["cola_db"] + 27) / 4) ** 2
        )
        opciones[nombre] = {**m, "coste": round(error, 4)}
        pulsos[nombre] = pulso
    elegido = min(opciones, key=lambda k: opciones[k]["coste"])
    return pulsos[elegido], {
        "elegido": elegido,
        "candidatos": opciones,
        "criterio": (
            "Minimizar la distancia a 52 Hz de cuerpo, −19,5 dB de ataque y 11 dB "
            "de cresta por pulso. Se penaliza una cola por encima de −27 dB. "
            "El ataque (1,4–6,2 kHz en los primeros 12 ms) y la cola (desde 0,45 "
            "negras) se comparan con el RMS del cuerpo entre 15 y 85 ms."
        ),
    }


def producir(plan, out):
    """Golpear a negras con acentos sutiles y anticipaciones cortas sin subgrave."""
    sr, beat = plan["sr"], plan["beat"]
    semilla = plan["seed"] + 307
    rng = np.random.default_rng(semilla)
    golpe, informe = _seleccion(sr, beat, semilla)
    # El golpe de anticipación se extingue antes del siguiente tiempo fuerte.
    pasa_altos = signal.butter(2, 128, fs=sr, btype="highpass", output="sos")
    ligero = signal.sosfilt(pasa_altos, golpe)
    fantasma = (
        ligero[: round(beat * 0.21)]
        * np.cos(np.linspace(0, np.pi / 2, round(beat * 0.21))) ** 2
    )

    x = empty(plan)
    notas = []
    anticipaciones = 0
    bars = plan["bars"]
    for i, b in enumerate(bars):
        nivel = b["kick"]
        if nivel <= 0:
            continue
        # Reducir el peso en la reentrada gradual durante el build.
        mezcla = max(0, 1 - nivel / 0.75) if b["section"] in {"build", "break"} else 0
        voz = (1 - mezcla) * golpe + mezcla * ligero
        for pulso, acento in enumerate((1.0, 0.979, 0.993, 0.977)):
            posicion = i * 4 + pulso
            fuerza = nivel * acento * rng.uniform(0.996, 1.004)
            if pulso == 0 and b["drop"]:
                fuerza *= 1.035
            add(x, posicion * beat, voz, fuerza)
            notas.append((posicion, 0.62, 36, max(1, round(120 * fuerza))))
        if (
            i % 16 == 7
            and i + 1 < len(bars)
            and b["fill"] > 0
            and bars[i + 1]["kick"] >= 0.7
            and not bars[i + 1]["drop"]
        ):
            # Último tresillo, dejando libre el siguiente ataque del detector de bajo.
            posicion = (i + 1) * 4 - 1 / 3
            fuerza = nivel * (0.18 + 0.13 * b["fill"])
            add(x, round(posicion * beat), fantasma, fuerza)
            notas.append((posicion, 0.21, 36, max(1, round(120 * fuerza))))
            anticipaciones += 1
    return {
        **informe,
        "golpes_principales": len(notas) - anticipaciones,
        "anticipaciones": anticipaciones,
        "pistas": [emit(plan, out, 1, "Bombo", x, notas)],
    }
