"""Percusión de club. Una secuencia común alimenta el audio y el MIDI."""

import numpy as np
from scipy import signal

from .base import add, emit, empty


def _banda(x, sr, grave, agudo):
    sos = signal.butter(
        2, [grave, min(agudo, sr * 0.46)], "bandpass", fs=sr, output="sos"
    )
    return signal.sosfilt(sos, x)


def _envolvente(t, ataque, caida):
    return -np.expm1(-t / ataque) * np.exp(-t / caida)


def _membrana(t, hz, caida):
    # La tensión inicial eleva el tono durante los primeros milisegundos.
    fase = 2 * np.pi * hz * (t - 0.0026 * np.expm1(-t / 0.012))
    return (
        np.sin(fase) * _envolvente(t, 0.001, caida)
        + 0.36 * np.sin(1.63 * fase) * _envolvente(t, 0.0007, caida * 0.57)
        + 0.19 * np.sin(2.44 * fase) * _envolvente(t, 0.00043, caida * 0.31)
    )


def _palmas(t, sr, rng, redoble):
    ruido = rng.standard_normal(len(t))
    # Varias manos ligeramente desfasadas. La caja del redoble es más seca.
    centro = rng.uniform(1350, 1700)
    piel = _banda(ruido, sr, centro * 0.57, centro * 1.65)
    aire = _banda(ruido, sr, 2800, 9700)
    perfil = np.zeros_like(t)
    tomas = (0, 0.003) if redoble else (0, 0.008, 0.016, 0.024)
    for i, inicio in enumerate(tomas):
        x = np.maximum(0, t - inicio * rng.uniform(0.94, 1.06))
        perfil += (1 - 0.105 * i) * _envolvente(x, 0.00022, 0.0058)
    perfil += (
        _envolvente(t, 0.002, 0.032)
        if redoble
        else (0.6 * _envolvente(np.maximum(t - 0.016, 0), 0.004, 0.051))
    )
    cuerpo = _membrana(t, rng.uniform(182, 191), 0.042)
    room = _banda(rng.standard_normal(len(t)), sr, 580, 4900)
    cola = room * _envolvente(np.maximum(0, t - 0.029), 0.006, 0.08)
    return (
        (piel + 0.40 * aire) * perfil
        + (0.32 if redoble else 0.17) * cuerpo
        + (0.05 if redoble else 0.16) * cola
    )


def _charles(t, sr, rng, abierto):
    # Seis parciales inarmónicos y ruido de fricción del plato.
    metal = np.zeros_like(t)
    for f in (4537, 5867, 6703, 8797, 10433, 11813):
        hz = f * rng.uniform(0.97, 1.03)
        fase = 2 * np.pi * hz * t + rng.uniform(0, 2 * np.pi)
        metal += np.sin(fase + 2.2 * np.sin(2 * np.pi * rng.uniform(140, 370) * t))
    roce = _banda(rng.standard_normal(len(t)), sr, 5700, 14900)
    corta = _envolvente(t, 0.00014, 0.008)
    larga = _envolvente(t, 0.0009, rng.uniform(0.052, 0.073) if abierto else 0.016)
    return roce * (0.75 * corta + larga) + metal * (0.115 * corta + 0.049 * larga)


def _maraca(t, sr, rng):
    # El desplazamiento de muchas partículas crea subataques irregulares.
    golpes = np.zeros_like(t)
    sitios = (len(t) * rng.beta(1.9, 5.3, 44)).astype(int)
    np.add.at(golpes, sitios, rng.uniform(0.2, 1, len(sitios)))
    perfil = signal.lfilter([1], [1, -np.exp(-1 / (0.0021 * sr))], golpes)
    semillas = _banda(rng.standard_normal(len(t)), sr, 3600, 12200)
    return semillas * perfil


def _tabla(t, sr, hz, rng, madera):
    toque = _banda(rng.standard_normal(len(t)), sr, 700, 4700)
    if madera:
        ataque = _envolvente(t, 0.00029, 0.013)
        x = np.cos(2 * np.pi * t * hz * 4.12) + 0.57 * np.cos(2 * np.pi * t * hz * 6.93)
        return x * ataque + 0.4 * toque * _envolvente(t, 0.0001, 0.006)
    aro = np.sin(2 * np.pi * t * hz * 3.74) * _envolvente(t, 0.0007, 0.018)
    x = _membrana(t, hz, rng.uniform(0.048, 0.064))
    palma = toque * _envolvente(t, 0.00055, 0.012)
    return _banda(np.tanh(x + 0.34 * aro + 0.52 * palma), sr, 106, 8500)


# El número de nota dispara una articulación de batería GM. El parámetro tono
# afina las membranas de la síntesis independientemente del mapa del instrumento.
_DURACIONES = {39: 0.39, 38: 0.23, 42: 0.085, 46: 0.29, 82: 0.115, 75: 0.09}
_PISTAS = {4: "Palmas", 5: "HatCerrado", 6: "HatAbierto", 7: "Shaker", 8: "Percusion"}


def _golpe(sr, gm, tono, variante, seed):
    rng = np.random.default_rng([seed, 5, gm, tono, variante])
    t = np.arange(round(sr * _DURACIONES.get(gm, 0.31))) / sr
    if gm in (39, 38):
        x = _palmas(t, sr, rng, gm == 38)
    elif gm in (42, 46):
        x = _charles(t, sr, rng, gm == 46)
    elif gm == 82:
        x = _maraca(t, sr, rng)
    else:
        hz = 440 * 2 ** ((tono - 69) / 12) * rng.uniform(0.995, 1.005)
        x = _tabla(t, sr, hz, rng, gm == 75)
    # Igualar golpes de la misma articulación por energía antes de aplicar
    # la velocidad. Los niveles entre pistas se decidirán en la mezcla.
    x[-round(sr * 0.008) :] *= np.linspace(1, 0, round(sr * 0.008)) ** 2
    x *= (0.057 if gm == 38 else 0.076) / np.sqrt(np.mean(x * x))
    if gm in (39, 38, 42, 46, 82):
        # Contener los picos del ruido sin aplastar la dinámica de la frase.
        # La saturación se sobremuestrea y se filtra la intermodulación grave.
        caja = gm in (38, 39)
        impulso = 2.4 if caja else 1.75
        alta = signal.resample_poly(x, 3, 1)
        x = signal.resample_poly(np.tanh(impulso * alta), 1, 3) / impulso
        sos = signal.butter(2, 100 if caja else 2300, "highpass", fs=sr, output="sos")
        x = signal.sosfilt(sos, x)
    if gm == 39:
        # Reflexiones discretas de una sala pequeña, con el ataque al centro.
        estereo = np.column_stack((x, x))
        for tiempo, canal in ((0.013, 0), (0.017, 1), (0.027, 1), (0.031, 0)):
            d = round(tiempo * sr)
            estereo[d:, canal] += 0.14 * x[:-d]
        x = estereo
    return x.astype(np.float32)


def _redoble(golpe, b):
    """Acumular densidad durante la subida, dejando aire justo antes de caer."""
    energia = b["build"]
    if energia <= 0:
        return
    paso = 4 if energia < 0.35 else 2 if energia < 0.72 else 1
    for s in range(0, 16, paso):
        if s in (4, 12) and b["clap"] > 0.6:
            continue
        fuerza = energia**0.72 * (0.51 if s % 2 else 0.78)
        golpe(4, s, 38, fuerza, 0.05, swing=0)
        if energia >= 0.9 and 8 <= s <= 11:
            golpe(4, s + 0.5, 38, fuerza * 0.62, -0.07, swing=0)


def _bateria(golpe, b, i, rng):
    palmas, hats, relleno = b["clap"], b["hat"], b["fill"]
    for s in (4, 12):
        golpe(4, s, 39, palmas * (0.94 if s == 4 else 1), 0.0, ms=-4)
    if i % 4 == 2 and b["build"] <= 0:
        golpe(4, 11, 38, 0.26 * palmas, -0.07)
    if relleno > 0.25 and b["build"] <= 0:
        for s, intensidad in ((13, 0.34), (14, 0.57), (15, 0.42)):
            golpe(4, s, 38, intensidad * relleno * palmas, 0.08)
    _redoble(golpe, b)

    # El cierre del plato coincide con el golpe cerrado siguiente.
    for beat in range(4):
        s = 4 * beat
        corta = (i + beat) % 4 in (0, 3) or relleno > 0.5
        acento = (0.89, 0.75, 1, 0.85)[beat]
        golpe(6, s + 2, 46, hats * acento, 0.13, ms=-1, largo=0.25 if corta else 0.46)
        if corta:
            golpe(5, s + 3, 42, hats * 0.52, -0.19)
        if (beat + i) % 2 == 0:
            golpe(5, s, 42, hats * 0.65, -0.1)
        if rng.random() < 0.65:
            golpe(5, s + 1, 42, hats * 0.42, -0.15)

    # La ida y el retorno de la maraca tienen fuerzas y posiciones distintas.
    for s in range(16):
        if s in (0, 4, 12) or (s % 2 == 0 and rng.random() > 0.52):
            continue
        fuerza = (0.37, 0.86, 0.41, 0.6)[s % 4]
        golpe(
            7,
            s,
            82,
            fuerza * (b["perc"] * hats) ** 0.5,
            -0.36 if s % 4 == 1 else 0.33,
            ms=-11,
            swing=0.76,
        )


def _tambores(golpe, b, i):
    # Alternar una llamada sincopada y tres respuestas de conga y madera.
    base = b["root"] + 24
    patrones = [
        [(3, 64, 0.84), (6, 75, 0.50), (9, 63, 0.65), (14, 60, 0.57)],
        [(1, 60, 0.29), (3, 64, 0.76), (7, 63, 0.45), (10, 75, 0.57), (15, 63, 0.54)],
        [(3, 64, 0.86), (6, 75, 0.50), (11, 63, 0.53), (13, 60, 0.44)],
        [(2, 63, 0.55), (5, 60, 0.43), (9, 64, 0.73), (11, 75, 0.46), (14, 63, 0.62)],
    ]
    patron = patrones[(i + i // 8) % 4]
    notas = {
        64: (base, -0.14),
        63: (base + 7, 0.22),
        60: (base + 12, -0.27),
        75: (base + 12, 0.40),
    }
    for s, gm, intensidad in patron:
        if b["fill"] > 0.35 and s >= 12:
            continue
        tono, pan = notas[gm]
        golpe(8, s, gm, intensidad * b["perc"], pan, tono=tono, ms=3)
    if b["fill"] > 0.35:
        for s, gm in [(12, 60), (13, 63), (15, 64)]:
            tono, pan = notas[gm]
            golpe(8, s, gm, b["perc"] * b["fill"] * 0.89, pan, tono=tono)


def _compas(plan, i, eventos, rng, retraso):
    bars, beat, sr = plan["bars"], plan["beat"], plan["sr"]
    b = bars[i]
    antes_de_caida = i + 1 < len(bars) and bars[i + 1]["drop"]

    def golpe(pista, s, gm, fuerza, pan, *, ms=0, swing=1, largo=1.0, tono=0):
        if fuerza <= 0 or (antes_de_caida and s >= 12):
            return
        tiempo = i * 4 + s / 4
        if s % 2 == 1:
            tiempo += retraso * swing
        desfase = ms + rng.uniform(-2.2, 2.2)
        inicio = max(0, round(tiempo * beat + desfase * sr / 1000))
        largo = min(round(largo * beat), plan["n"] - inicio)
        velocidad = max(1, min(127, round(114 * fuerza * rng.uniform(0.92, 1.08))))
        variante = int(rng.integers(10))
        eventos[pista].append(
            (
                inicio,
                largo,
                gm,
                velocidad,
                tono,
                variante,
                pan + rng.uniform(-0.061, 0.061),
            )
        )

    _bateria(golpe, b, i, rng)
    _tambores(golpe, b, i)


def _render(plan, out, indice, eventos):
    sr, beat = plan["sr"], plan["beat"]
    caja = {}
    notas = []
    x = empty(plan)
    for inicio, largo, gm, vel, tono, variante, pan in sorted(eventos):
        clave = gm, tono, variante
        if clave not in caja:
            caja[clave] = _golpe(sr, gm, tono, variante, plan["seed"])
        voz = caja[clave]
        if len(voz) > largo:
            voz = voz[:largo].copy()
            n = min(largo, round(sr * 0.008))
            rampa = np.linspace(1, 0, n, dtype=np.float32)
            voz[-n:] *= rampa if voz.ndim == 1 else rampa[:, None]
        add(x, inicio, voz, vel / 127, pan)
        notas.append((inicio / beat, min(len(voz) / beat, 0.1), gm, vel))
    return emit(plan, out, indice, _PISTAS[indice], x, notas)


def producir(plan, out):
    """Generar cinco pistas deterministas de percusión y sus golpes para MIDI."""
    rng = np.random.default_rng([plan["seed"], 5])
    eventos = {k: [] for k in _PISTAS}
    swing = round(rng.uniform(53.8, 55.8), 2)
    retraso = (swing / 100 - 0.5) * 0.5
    for i in range(len(plan["bars"])):
        _compas(plan, i, eventos, rng, retraso)
    return {
        "decision": "Palmas ligeramente adelantadas. Semicorcheas retrasadas en los platos y la maraca. Congas por fundamental y quinta, con un pulso libre antes de las caídas.",
        "swing_porcentaje": swing,
        "retardo_semicorchea_ms": round(1000 * retraso * plan["beat"] / plan["sr"], 3),
        "golpes": sum(map(len, eventos.values())),
        "pistas": [_render(plan, out, k, v) for k, v in eventos.items()],
    }
