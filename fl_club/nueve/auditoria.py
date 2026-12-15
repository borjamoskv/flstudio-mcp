"""Revisión independiente de los WAV entregados y del arreglo por secciones."""

import math
import wave
from concurrent.futures import ThreadPoolExecutor
from itertools import groupby
from pathlib import Path

import numpy as np
from scipy import signal

from ..auditar import auditar
from ..control_club import evaluar as comprobar_suma
from ..lectura_wav import leer_wav
from .base import PISTAS, archivo


def _db(potencia):
    return round(10 * math.log10(max(1e-24, float(potencia))), 4)


def _potencia(x):
    return np.mean(np.square(x, dtype=np.float64))


def _graves(x, filtro):
    return signal.sosfilt(filtro, x.mean(axis=1, dtype=np.float64))


def _drops(kick, sub, sr, beat, filtro, avisos, nombre):
    bombo = _graves(kick, filtro)
    bajo = _graves(sub, filtro)
    a, b = _potencia(bombo), _potencia(bajo)
    suma = _potencia(bombo + bajo)
    fase = _db(suma / max(a + b, 1e-24))
    # Integra por pulso y evita sobreponderar pulsos sin nota de bajo.
    pulsos = bajo.reshape(-1, beat)
    ataque = _potencia(pulsos[:, : round(0.085 * sr)])
    cuerpo = _potencia(pulsos[:, round(0.135 * sr) : round(0.350 * sr)])
    contraste = _db(cuerpo) - _db(ataque)
    if min(a, b) < 1e-8:
        avisos.append(f"{nombre} tiene muy poca energía de bombo o subgrave.")
    elif fase < -1:
        avisos.append(f"Revisa la fase de bombo y subgrave en {nombre}.")
    elif contraste < 1:
        avisos.append(
            f"Comprueba el espacio del subgrave durante el ataque del bombo en {nombre}."
        )
    return {
        "banda_hz": [25, 120],
        "bombo_rms_dbfs": _db(a),
        "sub_rms_dbfs": _db(b),
        "suma_mono_rms_dbfs": _db(suma),
        "suma_frente_a_potencias_independientes_db": fase,
        "sub_135_350_ms_menos_0_85_ms_db": round(contraste, 4),
    }


def _secciones(plan, pistas, master, avisos):
    sr, beat = plan["sr"], plan["beat"]
    _, pcm = leer_wav(master)
    bombo, sub = [leer_wav(pistas / archivo(i), mmap=True)[1] for i in (1, 2)]
    filtro = signal.butter(4, [25, 120], fs=sr, btype="bandpass", output="sos")
    secciones = []
    inicio = 0
    for nombre, grupo in groupby(plan["bars"], key=lambda b: b["section"]):
        fin = inicio + sum(1 for _ in grupo)
        tramo = slice(inicio * 4 * beat, fin * 4 * beat)
        # SciPy entrega los 24 bits PCM alineados a la izquierda en int32.
        x = pcm[tramo].astype(np.float64) / 2**31
        potencia = _potencia(x)
        mono = _potencia(x.mean(axis=1))
        nivel = _db(potencia)
        datos = {
            "seccion": nombre,
            "compases": [inicio + 1, fin],
            "inicio_s": round(inicio * 4 * beat / sr, 4),
            "rms_dbfs": nivel,
            "cresta_db": round(_db(np.max(np.abs(x)) ** 2) - nivel, 4),
            "cambio_mono_db": round(_db(mono) - nivel, 4),
        }
        if nombre.startswith("drop"):
            datos["bombo_y_sub"] = _drops(
                bombo[tramo], sub[tramo], sr, beat, filtro, avisos, nombre
            )
        secciones.append(datos)
        inicio = fin
    niveles = {s["seccion"]: s["rms_dbfs"] for s in secciones}
    if (
        "break" in niveles
        and "drop2" in niveles
        and niveles["drop2"] - niveles["break"] < 1
    ):
        avisos.append(
            "Revisa el contraste de nivel entre el descanso y la segunda entrada."
        )
    return secciones


def evaluar(plan, destino: Path) -> dict:
    """Verificar el audio de disco antes de entregar el trabajo."""
    pistas = destino / "Pistas"
    mezcla, master = destino / "Mezcla.wav", destino / "Master_24.wav"
    nombres = [archivo(i) for i in range(1, len(PISTAS) + 1)]
    rutas = [pistas / n for n in nombres] + [mezcla, master]
    errores, avisos = [], []
    with ThreadPoolExecutor(max_workers=2) as pool:
        audios = {a["archivo"]: a for a in pool.map(auditar, rutas)}
    for nombre, datos in audios.items():
        avisos.extend(f"{nombre} · {a}" for a in datos["avisos"])
        if not datos["correcto"]:
            errores.extend(f"{nombre} · {e}" for e in datos["errores"])
            if not datos["errores"]:
                errores.append(f"No se pudo validar {nombre}.")
            continue
        if datos["clipping"] is not False or not datos["bandas"]:
            errores.append(f"Falta espectro o hay recorte en {nombre}.")
        if (datos["frecuencia"], datos["canales"], datos["muestras"]) != (
            plan["sr"],
            2,
            plan["n"],
        ):
            errores.append(f"Formato o duración incorrecta en {nombre}.")
    control = comprobar_suma(mezcla, master, pistas, nombres)
    errores.extend(control["errores"])
    avisos.extend(control["avisos"])
    secciones = []
    if audios[master.name]["correcto"]:
        picos = audios[master.name]
        if max(picos["dbtp"], picos["pico_dbfs"], picos["pico_extremos_4x_db"]) > -1:
            errores.append("El máster supera el techo de −1 dBTP.")
        try:
            with wave.open(str(master), "rb") as wav:
                if wav.getsampwidth() != 3 or wav.getcomptype() != "NONE":
                    errores.append("El máster debe ser PCM de 24 bits.")
        except (wave.Error, OSError, EOFError):
            errores.append("No se pudo confirmar el formato PCM de 24 bits.")
    if plan["n"] != len(plan["bars"]) * plan["beat"] * 4:
        errores.append("La longitud del plan difiere de su rejilla.")
    if not errores and control["correcto"]:
        secciones = _secciones(plan, pistas, master, avisos)
    return {
        "correcto": control["correcto"] and not errores,
        "errores": errores,
        "avisos": avisos,
        "control": control,
        "audios": audios,
        "secciones": secciones,
        "alcance": "Control técnico de archivos. Queda pendiente la escucha física en sala.",
    }
