"""Alternativa de DSP local para flstudio-mcp. No usa modelos ni requiere FL abierto."""

import argparse
import json
from pathlib import Path

import numpy as np
from medidor import medir
from mezcla_fl import db, gain, peaks4, preview, read
from scipy import ndimage, signal
from scipy.io import wavfile


def centralizar(x, sr, hz):
    """Filtrar solo la componente lateral. Conserva M en la banda de cruce."""
    if hz == 0:
        return x.copy()
    if not 30 <= hz <= 180:
        raise ValueError("El cruce debe ser 0 o de 30 a 180 Hz.")
    mono = (x[:, 0].astype("float64") + x[:, 1]) / 2
    lado = (x[:, 0].astype("float64") - x[:, 1]) / 2
    hp = signal.butter(2, hz, fs=sr, btype="high", output="sos")
    nuevo_lado = signal.sosfiltfilt(hp, lado)
    return np.column_stack((mono + nuevo_lado, mono - nuevo_lado)).astype("float32")


TECHO_DBTP = -1.2
LIMITE_DB = 2.0


def _bordes(x, muestras=1):
    """Incluir la respuesta del interpolador antes y después del WAV."""
    for lado in (x[:256], x[-256:][::-1]):
        borde = np.pad(lado, ((40, 0), (0, 0)))
        yield float(peaks4(borde)[: 40 + muestras].max())


def _detector(x):
    p = peaks4(x)
    a, b = _bordes(x)
    p[0] = max(p[0], a)
    p[-1] = max(p[-1], b)
    return p


def _envolvente(p, sr):
    """Anticipación y recuperación enlazadas, en dB relativos al máximo."""
    np.maximum(p, 1e-12, out=p)
    np.log10(p, out=p)
    p -= p.max()
    p *= 20
    radio = 2 * round(0.0015 * sr)
    # La dilatación cubre los dos filtros centrados que suavizan el ataque.
    ndimage.maximum_filter1d(p, 2 * radio + 1, output=p, mode="nearest")
    # Recuperar 2 dB en 50 ms como máximo. La rampa se reinicia por bloques
    # para mantener la precisión en temas largos, conservando el último valor.
    pendiente = LIMITE_DB / (0.050 * sr)
    rampa = np.arange(262144, dtype="float64") * pendiente
    ultimo = -np.inf
    for inicio in range(0, len(p), len(rampa)):
        tramo = p[inicio : inicio + len(rampa)]
        tramo[0] = max(ultimo - pendiente, tramo[0])
        t = rampa[: len(tramo)]
        tramo[:] = np.maximum.accumulate(tramo + t) - t
        ultimo = float(tramo[-1])
    return radio + 1


def _aplicar(z, control, ancho, ganancia, reduccion):
    if reduccion == 0:
        return z * gain(ganancia)
    curva = np.clip(control + reduccion, 0.0, reduccion)
    for _ in range(2):
        ndimage.uniform_filter1d(curva, ancho, output=curva, mode="nearest")
    curva[:] = 10 ** ((ganancia - curva) / 20)
    return z * curva[:, None]


def _adaptar(z, sr, objetivo, mc, max_reduccion_db=LIMITE_DB):
    """Empezar con la reducción indispensable y corregir el déficit medido."""
    p = _detector(z)
    pico = db(p.max())
    # Margen ante el redondeo a décimas del informe de FFmpeg.
    libre = TECHO_DBTP - 0.01 - max(pico, mc["dbtp"] + 0.05)
    deseada = objetivo - mc["lufs"]
    reduccion = min(max_reduccion_db, max(0.0, deseada - libre))
    ancho = _envolvente(p, sr) if reduccion else 0
    ganancia = min(deseada, libre + reduccion)
    y = _aplicar(z, p, ancho, ganancia, reduccion)
    medida = medir(y, sr)
    deficit = objetivo - medida["lufs"]
    if 0 < reduccion < max_reduccion_db and deficit > 0.05:
        # La limitación también quita algo de sonoridad. Hacer una segunda
        # pasada desde el original, sin encadenar dos limitadores.
        reduccion = min(max_reduccion_db, reduccion + deficit)
        ganancia = libre + reduccion
        y = _aplicar(z, p, ancho, ganancia, reduccion)
        medida = medir(y, sr)
    del p
    pico_salida = db(_detector(y).max()) if reduccion else pico + ganancia
    ajuste = min(
        objetivo - medida["lufs"],
        TECHO_DBTP - 0.01 - max(pico_salida, medida["dbtp"] + 0.05),
    )
    if abs(ajuste) > 1e-6:
        y *= gain(ajuste)
        medida = medir(y, sr)
    if medida["dbtp"] > TECHO_DBTP:
        raise ValueError("El pico real supera el techo del máster adaptativo.")
    if not reduccion:
        decision = "Solo ganancia fija."
    elif reduccion >= max_reduccion_db:
        decision = "Se alcanzó el límite de reducción para proteger los transitorios."
    else:
        decision = "Reducción ajustada al objetivo de sonoridad."
    datos = {
        "adaptativo": True,
        "decision": decision,
        "ganancia_db": ganancia + ajuste,
        "correccion_final_db": ajuste,
        "limite_reduccion_db": max_reduccion_db,
        "techo_dbtp": TECHO_DBTP,
        "pico_estimado_4x_db": pico_salida + ajuste,
    }
    return y, medida, reduccion, datos


def ejecutar(
    source,
    out,
    objetivo=-12.0,
    corte=100,
    adaptativo: bool = False,
    *,
    max_reduccion_db=LIMITE_DB,
):
    if not 0 < max_reduccion_db <= LIMITE_DB:
        raise ValueError("El límite de reducción debe ser positivo y como máximo 2 dB.")
    if not -24 <= objetivo <= -7:
        raise ValueError("Objetivo fuera del intervalo práctico de este prototipo.")
    if out.exists():
        raise FileExistsError("Usa un destino nuevo.")
    sr, x = read(source)
    if len(x) < sr:
        raise ValueError("Usa al menos un segundo.")
    antes = medir(x, sr)
    if antes["lufs"] < -55:
        raise ValueError("Revisa la entrada, nivel muy bajo.")
    z = centralizar(x, sr, corte)
    # Primero agotar el margen de ganancia fija. Si no basta, limitar como máximo 2 dB.
    mc = antes if adaptativo and corte == 0 else medir(z, sr)
    desired = objetivo - mc["lufs"]
    extra = {}
    if adaptativo:
        y, despues, reduction, extra = _adaptar(z, sr, objetivo, mc, max_reduccion_db)
    else:
        if desired + mc["dbtp"] <= -1.3:
            y = z * gain(desired)
            reduction = 0.0
        else:
            y, info = preview(z, sr)
            reduction = info["reduccion_max_db"]
        medida = medir(y, sr)
        y *= gain(min(0.0, objetivo - medida["lufs"], -1.2 - medida["dbtp"]))
        despues = medir(y, sr)
    if not np.isfinite(y).all() or despues["dbtp"] > -1.0 or np.max(abs(y)) >= 1:
        raise ValueError("Salida fuera de margen.")
    del z
    delta = min(antes["lufs"], despues["lufs"])
    delta -= max(0, antes["dbtp"] + delta - antes["lufs"] + 1.2)
    if adaptativo:
        # Comprobar la cola que algunos filtros de FFmpeg dejan sin evaluar.
        pico_a = max(
            antes["dbtp"] + 0.05, db(max(_bordes(x, 128))), db(np.abs(x).max())
        )
        delta = min(delta, antes["lufs"] + TECHO_DBTP - 0.01 - pico_a)
    a = (x * gain(delta - antes["lufs"])).astype("float32", copy=False)
    b = (y * gain(delta - despues["lufs"])).astype("float32", copy=False)
    if adaptativo:
        ma = antes if delta == antes["lufs"] else medir(a, sr)
        mb = despues if delta == despues["lufs"] else medir(b, sr)
        extra["comparacion"] = {
            "a_mezcla": ma,
            "b_master": mb,
            "diferencia_lu": round(mb["lufs"] - ma["lufs"], 2),
        }
    out.mkdir(parents=True, exist_ok=False)
    wavfile.write(out / "Master_local.wav", sr, y.astype("float32"))
    wavfile.write(out / "A_mezcla.wav", sr, a)
    wavfile.write(out / "B_master.wav", sr, b)
    report = {
        "motor": "DSP local M/S y limitador con medición FFmpeg. Sin ITO-Master.",
        "frecuencia": sr,
        "cruce_lateral_hz": corte,
        "antes": antes,
        "despues": despues,
        "objetivo_lufs": objetivo,
        "diferencia_objetivo_lu": round(despues["lufs"] - objetivo, 2),
        "reduccion_max_db": reduction,
        "comparacion_lufs": delta,
        "margen_prioritario": True,
        **extra,
    }
    (out / "master.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mezcla", type=Path)
    p.add_argument("destino", type=Path)
    p.add_argument("--lufs", type=float, default=-12.0)
    p.add_argument("--corte", type=int, default=100)
    p.add_argument("--adaptativo", action="store_true")
    a = p.parse_args()
    print(
        json.dumps(
            ejecutar(a.mezcla, a.destino, a.lufs, a.corte, a.adaptativo), indent=2
        )
    )
