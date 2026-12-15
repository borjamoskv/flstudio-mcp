"""Escucha local de un MIDI de piano. Sintetiza las notas originales sin arreglarlas."""

import argparse
import hashlib
import json
import math
import re
import subprocess
import tempfile
import wave
from bisect import bisect_right
from collections import defaultdict, deque
from itertools import pairwise
from pathlib import Path

import mido
import numpy as np
from scipy import signal

SR = 44100


def leer(path):
    midi = mido.MidiFile(path)
    ppq = midi.ticks_per_beat
    if midi.type not in (0, 1) or ppq <= 0:
        raise ValueError("Se necesita MIDI de tipo 0 o 1 con resolución PPQ.")
    tempos = {0: 500000}
    metros = {0: (4, 4)}
    notas, invalidas, pendientes, canales = [], 0, 0, set()
    ignorados = set()
    for tr in midi.tracks:
        tick = 0
        activas = defaultdict(deque)
        for msg in tr:
            tick += msg.time
            if msg.type == "set_tempo":
                if msg.tempo <= 0:
                    raise ValueError("Tempo MIDI inválido.")
                tempos[tick] = msg.tempo
            elif msg.type == "time_signature":
                metros[tick] = (msg.numerator, msg.denominator)
            elif msg.type == "note_on" and msg.velocity:
                activas[(msg.channel, msg.note)].append((tick, msg.velocity))
            elif msg.type in ("note_off", "note_on"):
                cola = activas[(msg.channel, msg.note)]
                if not cola:
                    invalidas += 1
                    continue
                onset, vel = cola.popleft()
                if tick <= onset:
                    invalidas += 1
                    continue
                canales.add(msg.channel + 1)
                notas.append((onset, tick, msg.note, vel))
            elif not msg.is_meta:
                ignorados.add(msg.type)
        pendientes += sum(map(len, activas.values()))
    if not notas:
        raise ValueError("Sin pares de notas MIDI audibles.")
    finales = max(n[1] for n in notas)
    tempos = sorted(tempos.items())
    ticks = [t for t, _ in tempos]
    segundos = [0.0]
    for (a, tempo), (b, _) in pairwise(tempos):
        segundos.append(segundos[-1] + mido.tick2second(b - a, ppq, tempo))

    def muestra(t):
        k = bisect_right(ticks, t) - 1
        return round(
            (segundos[k] + mido.tick2second(t - ticks[k], ppq, tempos[k][1])) * SR
        )

    rejilla = [0]
    metros = [(t, metros[t]) for t in sorted(metros) if t < finales]
    for k, (t, (n, d)) in enumerate(metros):
        siguiente = metros[k + 1][0] if k + 1 < len(metros) else None
        largo = 4 * ppq * n / d
        if largo < 1:
            raise ValueError("Compás MIDI inválido.")
        i = 1
        while rejilla[-1] < (siguiente or finales):
            x = round(t + largo * i)
            rejilla.append(min(siguiente, x) if siguiente else x)
            i += 1
    tocadas = np.zeros(len(rejilla) - 1)
    for ini, fin, _, _ in notas:
        i = bisect_right(rejilla, ini) - 1
        j = bisect_right(rejilla, fin - 1)
        tocadas[i:j] += 1
    # Favorecer frases completas, sin huecos largos, y comienzos en bloques de cuatro.
    duraciones = [k for k in (16, 12, 8) if k <= len(tocadas)] or [len(tocadas)]
    candidatos = []
    for largo in duraciones:
        for i in range(len(tocadas) - largo + 1):
            grupo = tocadas[i : i + largo]
            score = (
                np.count_nonzero(grupo) / largo
                + 0.025 * np.mean(np.log1p(grupo))
                + 0.003 * largo
                + 0.018 * (i % 4 == 0)
            )
            candidatos.append((score, -i, largo))
    _, neg, largo = max(candidatos)
    i = -neg
    desde, hasta = rejilla[i], rejilla[i + largo]
    base = muestra(desde)
    render = [
        (muestra(a) - base, muestra(b) - base, pitch, vel)
        for a, b, pitch, vel in sorted(notas)
        if a < hasta and b > desde
    ]
    info = {
        "midi": path.name,
        "sha256_midi": hashlib.sha256(path.read_bytes()).hexdigest(),
        "ppq": ppq,
        "canales_con_notas": sorted(canales),
        "tempos_bpm": [round(mido.tempo2bpm(tempo), 4) for _, tempo in tempos],
        "compases_hasta_ultima_nota": len(tocadas),
        "duracion_midi_s": midi.length,
        "notas_validas_midi": len(notas),
        "cierres_irregulares": invalidas,
        "sin_cierre": pendientes,
        "eventos_no_interpretados": sorted(ignorados),
        "primer_compas": i + 1,
        "compases": largo,
        "inicio_s": base / SR,
        "fin_s": muestra(hasta) / SR,
        "notas_audicion": len(render),
        "notas_sostenidas_desde_antes": sum(a < 0 for a, *_ in render),
        "timbre": "Piano eléctrico por síntesis aditiva. Las alturas, velocidades y tiempos proceden del MIDI.",
    }
    return render, muestra(hasta) - base, info


def sintetizar(notas, longitud):
    """Parciales ligeramente inarmónicos y amortiguación dependiente de la tecla."""
    audio = np.zeros((longitud, 2), dtype="float64")
    for a, b, tecla, fuerza in notas:
        f = 440 * 2 ** ((tecla - 69) / 12)
        v = fuerza / 127
        tau = np.clip(0.82 * (300 / f) ** 0.32, 0.27, 1.65)
        release = 0.069 + 0.035 * tau
        n0, n1 = max(0, a), min(longitud, b + round(7 * release * SR))
        if n1 <= n0:
            continue
        t = np.arange(n0 - a, n1 - a) / SR
        env = -np.expm1(-t / 0.0025) * np.exp(-t / tau)
        env *= np.exp(-np.maximum(t - (b - a) / SR, 0) / release)
        phi = 2 * np.pi * f * t
        tone = np.sin(phi)
        for ratio, amp, decay in (
            (2.0007, 0.25 + 0.12 * v, 0.62),
            (3.0019, 0.16 * v, 0.34),
            (4.009, 0.13 * v**2, 0.18),
            (5.025, 0.077 * v, 0.1),
            (7.071, 0.12 * v**2, 0.055),
            (11.185, 0.093 * v**2, 0.021),
        ):
            if ratio * f <= 18000:
                tone += amp * np.sin(phi * ratio) * np.exp(-t / decay)
        tone *= env * v**1.25 * np.clip((350 / f) ** 0.12, 0.65, 1.18)
        pan = np.clip((tecla - 60) * 0.013, -0.34, 0.34) * min(f / 200, 1)
        audio[n0:n1, 0] += tone * math.sqrt(1 - pan)
        audio[n0:n1, 1] += tone * math.sqrt(1 + pan)

    # Cola difusa corta, determinista, con graves centrados.
    rng = np.random.default_rng(1525)
    mono = audio.mean(axis=1)
    t = np.arange(int(SR * 0.92)) / SR
    filtro = signal.butter(2, (260, 7300), btype="bandpass", fs=SR, output="sos")
    for ch in range(2):
        ir = signal.sosfilt(filtro, rng.normal(size=t.size)) * np.exp(-t / 0.147)
        ir[t < 0.022] = 0
        ir *= 0.11 / np.linalg.norm(ir)
        audio[:, ch] += signal.oaconvolve(mono, ir)[:longitud]
    audio = signal.sosfilt(
        signal.butter(2, 22, btype="high", fs=SR, output="sos"), audio, axis=0
    )
    fundido = min(round(0.008 * SR), longitud // 2)
    salida = min(round(0.27 * SR), longitud // 2)
    audio[:fundido] *= np.linspace(0, 1, fundido)[:, None]
    audio[-salida:] *= np.linspace(1, 0, salida)[:, None]
    if not np.isfinite(audio).all() or np.max(np.abs(audio)) <= 1e-8:
        raise ValueError("La síntesis no produjo señal válida.")
    audio *= 0.65 / np.max(np.abs(audio))
    return audio


def medir(entrada, raw=None):
    comando = ["ffmpeg", "-hide_banner", "-nostats", "-nostdin"]
    if raw is not None:
        comando += ["-f", "f32le", "-ar", str(SR), "-ac", "2"]
    comando += [
        "-i",
        str(entrada),
        "-af",
        "ebur128=peak=true:framelog=verbose",
        "-f",
        "null",
        "-",
    ]
    res = subprocess.run(comando, check=True, input=raw, capture_output=True)
    bloque = res.stderr.decode(errors="replace").split("Summary:")[-1]
    datos = {}
    for clave, etiqueta in (
        ("lufs", "I"),
        ("pico_real_dbtp", "Peak"),
        ("lra_lu", "LRA"),
    ):
        m = re.search(r"\b" + etiqueta + r":\s*(-?[0-9.]+)", bloque)
        if not m:
            raise ValueError("Fallo en el medidor EBU R128.")
        datos[clave] = float(m[1])
    return datos


def escribir(path, x):
    m = medir("pipe:0", x.astype("<f4").tobytes())
    ajuste = min(-17.0 - m["lufs"], -1.8 - m["pico_real_dbtp"])
    x *= 10 ** (ajuste / 20)
    rng = np.random.default_rng(92)
    with wave.open(str(path), "wb") as w:
        w.setparams((2, 3, SR, len(x), "NONE", "not compressed"))
        for i in range(0, len(x), 65536):
            z = x[i : i + 65536]
            entero = np.rint(z * 8388608 + rng.random(z.shape) - rng.random(z.shape))
            if np.max(abs(entero)) >= 8388607:
                raise ValueError("PCM fuera de margen.")
            w.writeframesraw(
                np.ascontiguousarray(entero, dtype="<i4")
                .view("u1")
                .reshape(-1, 4)[:, :3]
                .tobytes()
            )


def verificar(path):
    m = medir(path)
    with wave.open(str(path), "rb") as w:
        if (w.getframerate(), w.getsampwidth(), w.getnchannels()) != (SR, 3, 2):
            raise ValueError("Entrega con formato inesperado.")
        n = w.getnframes()
        raw = np.frombuffer(w.readframes(n), dtype="u1").reshape(-1, 3)
    q = raw[:, 2].view("i1").astype("int32") * 65536
    q += raw[:, 1].astype("int32") * 256 + raw[:, 0]
    clips = int(((q >= 8388607) | (q <= -8388608)).sum())
    audio = q.reshape(-1, 2).astype("float32") / 8388608
    if (
        len(audio) != n
        or clips
        or m["pico_real_dbtp"] > -1.0
        or not np.isfinite(audio).all()
    ):
        raise ValueError("El archivo guardado no supera la validación de picos.")
    hz, p = signal.welch(audio, SR, nperseg=8192, axis=0)
    espectro = p.mean(axis=1)
    limites = (20, 60, 120, 250, 500, 2000, 5000, 10000, 20000)
    pesos = [float(espectro[(hz >= a) & (hz < b)].sum()) for a, b in pairwise(limites)]
    if not all(math.isfinite(z) for z in pesos) or sum(pesos) < 1e-12:
        raise ValueError("Sin energía espectral útil.")
    m.update(
        duracion_s=n / SR,
        frecuencia_hz=SR,
        muestras_por_canal=n,
        bits_pcm=24,
        canales=2,
        muestras_saturadas=clips,
        pico_muestra_dbfs=20 * math.log10(float(np.max(abs(audio)))),
        energia_bandas_pct={
            f"{a}–{b} Hz": round(100 * e / sum(pesos), 6)
            for a, b, e in zip(limites, limites[1:], pesos)
        },
        sha256_wav=hashlib.sha256(path.read_bytes()).hexdigest(),
        audio_valido=True,
    )
    return m


def ejecutar(entrada, destino):
    if destino.exists() or destino.is_symlink():
        raise FileExistsError("Usa una carpeta de destino nueva.")
    notas, n, info = leer(entrada)
    if n < SR:
        raise ValueError("Se necesita al menos un segundo de música para medir.")
    x = sintetizar(notas, n)
    destino.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destino.parent) as tmp:
        carpeta = Path(tmp) / "entrega"
        carpeta.mkdir()
        wav = carpeta / "Audicion.wav"
        escribir(wav, x)
        info.update(verificar(wav))
        (carpeta / "audicion.json").write_text(
            json.dumps(info, ensure_ascii=False, indent=2, allow_nan=False),
            encoding="utf-8",
        )
        if destino.exists() or destino.is_symlink():
            raise FileExistsError("El destino se ocupó durante la ejecución.")
        carpeta.rename(destino)
    return info


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("entrada", type=Path)
    p.add_argument("destino", type=Path)
    args = p.parse_args()
    print(
        json.dumps(ejecutar(args.entrada, args.destino), ensure_ascii=False, indent=2)
    )
