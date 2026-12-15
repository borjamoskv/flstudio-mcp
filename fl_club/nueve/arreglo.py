"""Evolución por frases de cuatro compases y diseño de transiciones de club."""

import numpy as np
from scipy import signal

from .base import add, emit, empty

# Índices desde cero. Ganancias en porcentaje, sin alterar los acordes del director.
_NIVELES = ("kick", "bass", "clap", "hat", "perc", "pad", "arp", "lead")
_FRASES = (
    # compás, sección, bombo, bajo, palma, hats, percusión, pad, arpegio, motivo
    (0, "intro", 96, 0, 0, 61, 0, 0, 0, 0),
    (4, "intro", 96, 0, 0, 72, 60, 0, 0, 0),
    (8, "intro", 98, 56, 70, 81, 72, 24, 0, 0),
    (12, "intro", 98, 68, 80, 85, 82, 36, 24, 0),
    (16, "groove", 100, 92, 95, 92, 85, 42, 69, 0),
    (20, "groove", 100, 92, 95, 92, 85, 55, 60, 42),
    (24, "groove", 100, 96, 92, 95, 94, 62, 58, 60),
    (28, "groove", 100, 95, 88, 88, 80, 75, 76, 30),
    (31, "groove", 0, 0, 84, 55, 40, 54, 72, 0),
    (32, "drop1", 100, 100, 100, 96, 96, 76, 76, 95),
    (36, "drop1", 100, 100, 96, 100, 97, 82, 65, 92),
    (40, "drop1", 100, 100, 100, 100, 98, 76, 86, 97),
    (44, "drop1", 100, 100, 96, 97, 100, 86, 70, 91),
    (47, "drop1", 100, 95, 88, 72, 65, 85, 55, 64),
    (48, "break", 0, 0, 0, 0, 0, 86, 0, 50),
    (52, "break", 0, 0, 0, 0, 0, 95, 32, 0),
    (56, "break", 0, 35, 0, 0, 35, 100, 50, 72),
    (60, "break", 0, 46, 0, 30, 45, 98, 70, 88),
    (64, "build", 73, 62, 55, 60, 55, 88, 75, 58),
    (68, "build", 0, 0, 82, 70, 65, 94, 92, 36),
    (71, "build", 0, 0, 72, 42, 32, 52, 48, 0),
    (72, "drop2", 100, 100, 100, 95, 100, 88, 76, 100),
    (76, "drop2", 100, 100, 96, 98, 95, 84, 80, 97),
    (80, "drop2", 100, 100, 100, 100, 100, 90, 85, 100),
    (88, "drop2", 100, 100, 96, 90, 85, 68, 94, 78),
    (92, "drop2", 100, 100, 100, 98, 98, 82, 80, 98),
    (96, "reprise", 100, 98, 97, 94, 96, 73, 54, 88),
    (100, "reprise", 100, 98, 95, 93, 92, 68, 80, 56),
    (104, "reprise", 100, 94, 92, 98, 98, 70, 66, 78),
    (108, "reprise", 100, 94, 92, 92, 86, 54, 55, 40),
    (112, "outro", 100, 88, 88, 92, 86, 36, 44, 0),
    (116, "outro", 98, 70, 84, 84, 81, 16, 0, 0),
    (120, "outro", 98, 0, 74, 80, 62, 0, 0, 0),
    (124, "outro", 96, 0, 0, 62, 0, 0, 0, 0),
    (127, "outro", 96, 0, 0, 0, 0, 0, 0, 0),
)


def estructurar(plan):
    """Mantiene la rejilla del DJ y reserva espacio antes de cada caída."""
    bars = plan["bars"]
    secciones = []
    for j, (inicio, seccion, *niveles) in enumerate(_FRASES):
        if inicio >= len(bars):
            break
        if not secciones or secciones[-1]["seccion"] != seccion:
            secciones.append({"seccion": seccion, "compas": inicio + 1})
        ganancias = dict(zip(_NIVELES, (x / 100 for x in niveles), strict=True))
        fin = _FRASES[j + 1][0] if j + 1 < len(_FRASES) else len(bars)
        for bar in bars[inicio:fin]:
            bar.update(ganancias, section=seccion)

    for i, bar in enumerate(bars):
        # La primera preparación es más corta. La segunda incluye una subida larga.
        tension = 0.0
        if 28 <= i < 32:
            tension = (i - 27) / 5
        elif 64 <= i < 72:
            tension = ((i - 63) / 8) ** 1.35
        remate = {3: 0.27, 7: 0.54, 11: 0.38, 15: 0.76}.get(i % 16, 0.0)
        remate = {31: 0.88, 47: 0.92, 71: 1.0, 95: 0.9, 111: 0.75}.get(i, remate)
        if i < 7 or 48 <= i < 60 or i >= 119:
            remate = 0.0
        bar.update(drop=i in (32, 72), fill=remate, build=round(tension, 4))
    return {
        "secciones": secciones,
        "entradas_principales": [i + 1 for i, b in enumerate(bars) if b["drop"]],
        "decision": "Base de DJ al inicio y al cierre. El primer motivo anticipa el descanso central y el segundo ascenso dura el doble.",
    }


def _aire(rng, sr, fase):
    """Mueve el centro de energía de una banda a otra sin escalones de filtro."""
    x = np.zeros((len(fase), 2))
    bandas = ((320, 810), (680, 1650), (1350, 3300), (2700, 6700), (5700, 11500))
    for j, (lo, hi) in enumerate(bandas):
        sos = signal.butter(2, (lo, hi), btype="bandpass", fs=sr, output="sos")
        ruido = signal.sosfilt(sos, rng.standard_normal(x.shape), axis=0)
        # Componente central y amplitud lateral de unos −6 dB.
        lado = ruido[:, 1] * 0.49
        centro = ruido[:, 0]
        foco = np.exp(-0.5 * ((fase - 0.25 * j) / 0.174) ** 2)
        foco *= (1 - 0.085 * j) * np.sqrt(sr / (2 * (hi - lo)))
        x[:, 0] += (centro - lado) * foco
        x[:, 1] += (centro + lado) * foco
    return x


def _subida(rng, sr, beat, pulsos, hz, larga):
    n = round(pulsos * beat)
    t = np.arange(n) / sr
    fase = np.linspace(0, 1, n)
    barrido = _aire(rng, sr, fase ** rng.uniform(0.7, 1.35))
    if larga:
        # Un glissando de octava y su quinta, desdoblados ligeramente en estéreo.
        ciclos = np.cumsum(hz * np.exp2(fase**2)) / sr
        for c, ajuste in enumerate((0.997, 1.003)):
            f = 2 * np.pi * ciclos * ajuste
            barrido[:, c] += 0.33 * np.sin(f) + 0.16 * np.sin(1.5 * f)
        # El pulso se estrecha sobre la rejilla, sin compresión del resto de pistas.
        barrido *= (1 - 0.38 * fase * np.sin(2 * np.pi * t * sr / beat) ** 4)[:, None]
    curva = fase**1.8 * np.minimum(1, (t[-1] - t) / 0.044)
    return barrido * curva[:, None]


def _cola(rng, sr, beat, pulsos, hz, profundidad):
    n = round(pulsos * beat)
    t = np.arange(n) / sr
    fase = np.linspace(0, 1, n)
    golpe = _aire(rng, sr, (1 - fase) ** 1.85)
    # El impacto se apoya en armónicos de la raíz, dejando libre el subgrave.
    for c, ajuste in enumerate((1.0, 1.006)):
        f = 2 * np.pi * hz * ajuste * t
        cuerpo = np.sin(f - 12 * np.exp(-t * 21)) * np.exp(-t * 6.7)
        cola = np.sin(f * 2.003 + c * 0.9) * np.exp(-t * 1.8)
        golpe[:, c] += profundidad * (1.25 * cuerpo + 0.25 * cola)
    ataque = 1 - np.exp(-t * 85)
    curva = ataque * (1 - fase) ** 2.85
    return golpe * curva[:, None]


# Entrada en índice de compás, anticipación y cola en negras, ganancia relativa.
_TRANSICIONES = (
    (4, 1, 2, 0.18),
    (8, 2, 4, 0.32),
    (16, 5, 6, 0.49),
    (24, 2, 4, 0.30),
    (32, 12, 9, 0.87),
    (40, 4, 5, 0.43),
    (48, 3, 12, 0.68),
    (56, 6, 5, 0.36),
    (64, 4, 5, 0.50),
    (72, 20, 12, 1.00),
    (80, 3, 8, 0.68),
    (84, 2, 4, 0.39),
    (88, 6, 6, 0.53),
    (96, 4, 7, 0.61),
    (104, 3, 4, 0.31),
    (112, 6, 6, 0.47),
    (120, 1, 4, 0.22),
)


def producir(plan, out):
    """Imprime aire en movimiento, inversiones y colas de impacto sobre la rejilla."""
    x = empty(plan)
    sr, beat = plan["sr"], plan["beat"]
    rng = np.random.default_rng(plan["seed"] + 600)
    eventos = []
    for i, previos, cola, nivel in _TRANSICIONES:
        if i >= len(plan["bars"]):
            break
        bar = plan["bars"][i]
        hz = 440 * 2 ** ((bar["root"] + 36 - 69) / 12)
        marca = 4 * i * beat
        # Un hueco algo mayor precede a la segunda entrada.
        hueco = (0.50 if i == 72 else 0.25) if bar["drop"] else 0.0
        subida = _subida(rng, sr, beat, previos - hueco, hz, bar["drop"])
        add(x, marca - previos * beat, subida, nivel * 0.85)
        profundidad = 0.9 if bar["drop"] or i == 48 else 0.24
        golpe = _cola(rng, sr, beat, cola, hz, profundidad)
        add(x, marca, golpe, nivel)
        if i in (16, 48, 64, 80, 112):
            # Ecos alternos de una figura invertida a corchea con puntillo.
            llamada = golpe[:beat][::-1].copy()
            llamada *= np.hanning(len(llamada))[:, None]
            for j in range(3):
                inicio = marca + round((1.5 + j * 0.75) * beat)
                add(x, inicio, llamada, nivel * 0.64 ** (j + 1), 0.70 * (-1) ** j)
        eventos.append(
            {"compas": i + 1, "subida_negras": previos - hueco, "cola_negras": cola}
        )
    return {
        "transiciones": eventos,
        "decision": "Barridos filtrados y ecos en estéreo. Huecos de un cuarto y media negra en los efectos antes de los dos drops.",
        "pistas": [emit(plan, out, 14, "Transiciones", x)],
    }
