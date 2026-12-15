"""Dirección armónica de Contraluz y síntesis de las dos voces de soporte."""

import numpy as np
from scipy import signal

from .base import add, emit, empty

# La línea de bajo lleva la fundamental. Las inversiones dejan notas comunes
# entre compases y abren progresivamente el registro de la voz superior.
_CICLO = (
    (30, ("F#m7", [54, 61, 64, 69]), ("F#m9", [54, 57, 64, 68, 73])),
    (26, ("Dmaj7", [50, 57, 61, 66, 69]), ("Dmaj9", [50, 57, 61, 66, 76])),
    (33, ("Aadd9", [52, 57, 61, 64, 71]), ("A6/9", [52, 57, 61, 66, 71])),
    (28, ("Eadd9", [52, 59, 64, 66, 68]), ("E6sus4", [52, 59, 61, 69, 76])),
)


def crear(seed: int) -> dict:
    """Diseña la curva de color armónico de la mezcla de DJ en 4/4."""
    if type(seed) is not int or not 0 <= seed < 2**31:
        raise ValueError("La semilla debe ser un entero entre 0 y 2147483647.")
    sr, bpm = 44_100, 126
    beat = 60 * sr // bpm
    bars = []
    rng = np.random.default_rng(seed + 100)
    for i in range(128):
        raiz, cerrado, abierto = _CICLO[i // 2 % 4]
        # El descanso abre las voces. En las cadencias, la cuarta de Mi
        # resuelve hacia Sol# antes del regreso del bajo en Fa#.
        if i % 8 == 7:
            extension = False
        elif i % 8 == 6 or 48 <= i < 72:
            extension = True
        elif i % 2:
            extension = bars[-1]["chord"] == abierto[1]
        else:
            extension = rng.random() < (0.65 if 72 <= i < 96 else 0.30)
        nombre, notas = abierto if extension else cerrado
        bars.append({"root": raiz, "chord": list(notas), "acorde": nombre})
    return {
        "sr": sr,
        "bpm": bpm,
        "beat": beat,
        "n": 4 * beat * len(bars),
        "seed": seed,
        "bars": bars,
        "direccion": {
            "titulo": "Contraluz",
            "estilo": "Progressive house melódico",
            "tonalidad": "Fa# menor",
            "compas": "4/4",
            "armonia": "Dos compases por raíz en el ciclo Fa#m, Re, La, Mi. Apertura de las voces en el descanso y resolución de la cuarta suspendida sobre Mi al cerrar cada frase.",
            "arco": "Entrada de DJ, primera caída, descanso central en registro abierto, segunda caída prolongada y salida de DJ.",
            "paleta": "Bombo corto, bajo a dos alturas, percusión sincopada, acordes cálidos y respuestas con eco.",
        },
    }


def _hz(nota):
    return 440 * 2 ** ((nota - 69) / 12)


def _onda(nota, sr, beat, rng):
    """Capa centrada con dos osciladores de deriva lenta y parciales limitados."""
    t = np.arange(10 * beat, dtype=np.float64) / sr
    fase = 2 * np.pi * _hz(nota) * t
    fase += 0.19 * np.sin(2 * np.pi * 0.7 * t) + rng.uniform(0, 2 * np.pi)
    centro = 0.72 * np.sin(fase) - 0.17 * np.sin(2 * fase) + 0.085 * np.sin(3 * fase)
    ondas = np.empty((len(t), 2), dtype=np.float32)
    for canal, lado in enumerate((-1, 1)):
        f = fase * 2 ** (lado * rng.uniform(3.2, 6.5) / 1200)
        f += rng.uniform(0, 2 * np.pi)
        brillo = 0.55 + 0.33 * np.sin(2 * np.pi * rng.uniform(0.13, 0.28) * t + canal)
        parcial = np.zeros_like(f)
        for k in range(2, 14):
            parcial += (-1) ** (k + 1) * k ** (-1.28) * np.sin(f * k)
        ondas[:, canal] = centro + 0.37 * np.sin(f) + 0.54 * brillo * parcial
    return ondas


def _espacio(x, sr, corte, beat):
    """Retornos filtrados, cortos y cruzados. Conserva el centro de la voz seca."""
    retorno = signal.butter(2, [corte, 3100], btype="bandpass", fs=sr, output="sos")
    delays = (
        [(0.75, 0.19), (1.50, 0.09), (2.25, 0.045)]
        if beat
        else [(0.043, 0.16), (0.081, 0.12), (0.149, 0.08), (0.273, 0.05)]
    )
    unidad = beat or sr
    for ch in range(2):
        fuente = signal.sosfilt(retorno, x[:, ch]).astype(np.float32)
        for j, (retardo, mezcla) in enumerate(delays):
            n = round(retardo * unidad) + 83 * ch
            if n < len(x):
                x[n:, (ch + j + 1) % 2] += mezcla * fuente[:-n]
    filtro = signal.butter(2, corte, btype="highpass", fs=sr, output="sos")
    for canal in range(2):
        x[:, canal] = signal.sosfilt(filtro, x[:, canal])


def _respirar(plan, x, fuerza):
    """Deja libre el ataque del bombo y un hueco previo a cada caída."""
    beat = plan["beat"]
    fase = np.arange(beat) / beat
    hundir = (1 - np.exp(-fase * 300)) * np.exp(-((fase / 0.32) ** 1.5))
    for i, b in enumerate(plan["bars"]):
        curva = (1 - fuerza * b["kick"] * hundir).astype(np.float32)
        voz = x[4 * i * beat : 4 * (i + 1) * beat]
        voz.reshape(4, beat, 2)[:] *= curva[None, :, None]
        if b["drop"]:
            voz[:beat] *= np.sin(np.linspace(0, np.pi / 2, beat))[:, None] ** 2
        if i in (31, 71):
            pausa = round(beat * (0.6 if i == 31 else 1.15))
            voz[-pausa:] *= np.cos(np.linspace(0, np.pi / 2, pausa))[:, None] ** 4


def _pad(plan, out):
    rng = np.random.default_rng(plan["seed"] + 109)
    x = empty(plan)
    beat, sr = plan["beat"], plan["sr"]
    banco, notas = {}, []
    bars = plan["bars"]
    for i, b in enumerate(bars):
        if not b["pad"] or (
            i % 2
            and b["pad"] == bars[i - 1]["pad"]
            and b["chord"] == bars[i - 1]["chord"]
        ):
            continue
        unir = (
            i % 2 == 0
            and i + 1 < len(bars)
            and b["pad"] == bars[i + 1]["pad"]
            and b["chord"] == bars[i + 1]["chord"]
        )
        dur = 8 if unir else 4
        ataque = 0.47 if b["section"] == "break" else 0.205
        cola = round(sr * 0.56)
        env = np.ones(dur * beat + cola, dtype=np.float32)
        n = round(sr * ataque)
        env[:n] = np.sin(np.linspace(0, np.pi / 2, n)) ** 2
        env[-cola:] = np.cos(np.linspace(0, np.pi / 2, cola)) ** 2
        for j, nota in enumerate(b["chord"]):
            if nota not in banco:
                banco[nota] = _onda(nota, sr, beat, rng)
            onda = banco[nota]
            inicio = rng.integers(0, len(onda) - len(env))
            peso = (0.71 if j == 0 else 0.86 if nota >= 71 else 1.0) * rng.uniform(
                0.9, 1.0
            )
            gain = peso * b["pad"]
            pan = (1 if j % 2 else -1) * min(0.31, j * 0.075)
            add(
                x,
                4 * i * beat,
                onda[inicio : inicio + len(env)] * env[:, None],
                gain,
                pan,
            )
            notas.append((i * 4, dur, nota, max(1, round(104 * gain))))
    _espacio(x, sr, 147, None)
    _respirar(plan, x, 0.53)
    return emit(plan, out, 9, "Pad", x, notas)


def _pulso(nota, sr, intensidad, rng, largo):
    """Púa de modulación de fase. El brillo decae antes de la fundamental."""
    t = np.arange(round(sr * largo * 6)) / sr
    fase = 2 * np.pi * _hz(nota) * t
    fase += 0.14 * (1 - np.exp(-160 * t))
    mod = intensidad * 1.04 * np.sin(2.004 * fase) * np.exp(-22 * t)
    voz = np.sin(fase + mod) + 0.32 * np.sin(2.002 * fase) * np.exp(-12 * t)
    voz += 0.14 * np.sin(3.015 * fase) * np.exp(-20 * t)
    voz += 0.052 * rng.normal(size=len(t)) * np.exp(-150 * t)
    voz *= (1 - np.exp(-490 * t)) * np.exp(-t / largo)
    voz[-200:] *= np.linspace(1, 0, 200)
    return voz.astype(np.float32)


# Acento de tres en tres semicorcheas seguido por una respuesta más abierta.
_FIGURAS = (
    ((1, 0), (3, 2), (6, 1), (9, 3), (12, 2), (14, 1)),
    ((1, 0), (4, 1), (6, 3), (10, 2), (13, 1)),
    ((1, 1), (3, 2), (6, 3), (9, 1), (12, 0), (14, 2)),
    ((1, 3), (4, 1), (7, 0), (10, 2), (13, 1)),
)


def _arp(plan, out):
    rng = np.random.default_rng(plan["seed"] + 110)
    x = empty(plan)
    sr, beat = plan["sr"], plan["beat"]
    notas = []
    for i, b in enumerate(plan["bars"]):
        if not b["arp"]:
            continue
        teclas = sorted({n + 12 if n < 59 else n for n in b["chord"]})
        figura = _FIGURAS[i % 4]
        for j, (paso, grado) in enumerate(figura):
            if (i in (31, 71) and paso >= 10) or (b["drop"] and j < 2):
                continue
            if (b["lead"] > 0.85 and paso in (4, 12)) or (
                b["fill"] > 0.7 and paso >= 13
            ):
                continue
            if i % 16 >= 8 and j == 2:
                grado += 1
            nota = teclas[grado % len(teclas)]
            fuerte = paso in (1, 6, 9)
            intensidad = (1 if fuerte else 0.76) * rng.uniform(0.90, 1.04)
            nivel = b["arp"] * (1 - 0.18 * b["lead"]) * intensidad
            largo = 0.157 if b["section"] == "break" else 0.101
            tiempo = (
                i * 4
                + paso / 4
                + (0.020 if paso % 2 else 0)
                + rng.uniform(-0.006, 0.006)
            )
            voz = _pulso(nota, sr, intensidad + 0.29 * b["build"], rng, largo)
            pan = (1 if j % 2 else -1) * rng.uniform(0.11, 0.37)
            add(x, tiempo * beat, voz, nivel, pan)
            notas.append(
                (tiempo, 0.36 if fuerte else 0.24, nota, max(1, round(110 * nivel)))
            )
    _espacio(x, sr, 220, beat)
    _respirar(plan, x, 0.38)
    return emit(plan, out, 10, "Arpegio", x, notas)


def producir(plan, out):
    """Imprime las capas armónicas separadas y sus notas en la rejilla del DJ."""
    return {
        "pad": _pad(plan, out),
        "arpegio": _arp(plan, out),
        "decision": "El acorde se mantiene durante dos compases cuando la inversión no cambia. El arpegio omite ataques para despejar el motivo principal y los remates.",
        "filtros_paso_alto_hz": {"pad": 147, "arpegio": 220},
        "retardos_arpegio_negras": [0.75, 1.5, 2.25],
    }
