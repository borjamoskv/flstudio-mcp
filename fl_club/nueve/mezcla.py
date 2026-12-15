"""Balance por función musical. Las ganancias y filtros quedan impresos por pista."""

from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from scipy import signal
from scipy.io import wavfile

from .base import archivo

# RMS relativo al bombo y techo de pico relativo al pico del bombo.
_PERFIL = (
    (0, 0),
    (-2.9, -1.0),
    (-7.6, -2.0),
    (-12.7, -1.9),
    (-19.4, -5.0),
    (-16.1, -3.8),
    (-21.0, -7.0),
    (-13.6, -2.2),
    (-9.3, -4.8),
    (-12.2, -4.0),
    (-7.2, -2.7),
    (-14.6, -4.8),
    (-16.7, -9.0),
    (-13.1, -4.5),
)
# Los sintetizadores ya filtran el subgrave en las voces de armonía y bajo medio.
_CORTES = {4: 115, 8: 78, 14: 97}


def _db(v):
    return float(20 * np.log10(max(v, 1e-12)))


def _pico(x):
    return max(float(x.max()), -float(x.min()))


def _rms(x):
    return float(np.sqrt(np.mean(np.square(x), dtype=np.float64)))


def _polaridad(kick, sub, sr):
    """Medir las dos polaridades en la banda común del fragmento de máxima actividad."""
    filtro = signal.butter(3, [30, 120], fs=sr, btype="bandpass", output="sos")
    k, s = (signal.sosfilt(filtro, x.mean(axis=1)) for x in (kick, sub))
    cambio = _db(_rms(k - s)) - _db(_rms(k + s))
    # Mantener la forma original si no hay una ventaja medible.
    invertir = cambio > 0.2
    return {
        "banda_hz": [30, 120],
        "diferencia_invertida_menos_directa_db": round(cambio, 4),
        "sub_invertido": invertir,
    }


def _procesar(x, indice, sr):
    """Impedir que las colas de percusión y efectos ocupen el centro del bajo."""
    if indice in _CORTES:
        sos = signal.butter(2, _CORTES[indice], fs=sr, btype="highpass", output="sos")
        x = signal.sosfilt(sos.astype(np.float32), x, axis=0)
    if indice in (1, 2):
        x[:] = ((x[:, 0] + x[:, 1]) * 0.5)[:, None]
    elif indice in (3, 8, 9, 10, 11, 12, 13, 14):
        # Recortar solo S. M se conserva al pasar el tema a mono.
        filtro = signal.butter(2, 120, fs=sr, btype="highpass", output="sos")
        side = 0.5 * (x[:, 0] - x[:, 1])
        delta = signal.sosfilt(filtro.astype(np.float32), side) - side
        x[:, 0] += delta
        x[:, 1] -= delta
    return x


def producir(plan, crudos: Path, destino: Path):
    sr, n, compas = plan["sr"], plan["n"], 4 * plan["beat"]
    inicio = min(80, max(0, n // compas - 8))
    tramo = slice(inicio * compas, min((inicio + 8) * compas, n))
    if n < compas or n % compas:
        raise ValueError("Se necesita un número entero de compases.")
    suma = np.zeros((n, 2), dtype=np.float64)
    medidas = {}
    pico_mayor = 0.0
    destino.mkdir(exist_ok=True, parents=True)
    carpeta = destino / "Pistas"
    carpeta.mkdir()
    with TemporaryDirectory(dir=destino) as tmp:
        for i, (objetivo, tope) in enumerate(_PERFIL, 1):
            nombre = archivo(i)
            hz, x = wavfile.read(crudos / nombre, mmap=True)
            if (
                hz != sr
                or x.shape != (n, 2)
                or x.dtype != np.float32
                or not np.isfinite(x).all()
            ):
                raise ValueError(f"Formato o muestras incompatibles en {nombre}.")
            x = _procesar(x, i, sr)
            pico = _pico(x)
            if pico < 1e-8:
                raise ValueError(f"Pista vacía tras procesar {nombre}.")
            # Limitar el realce de instrumentos que callan en una sección del drop.
            barras = np.mean(
                np.square(x.reshape(-1, compas, 2)), axis=(1, 2), dtype=np.float64
            )
            fuerte = float(np.sqrt(barras.max()))
            drop = _rms(x[tramo])
            referencia = max(drop, fuerte * (0.78 if i == 14 else 0.58))
            if i == 1:
                ancla = referencia
                pico_ancla = pico
            ajuste = min(
                objetivo + _db(ancla) - _db(referencia),
                tope + _db(pico_ancla) - _db(pico),
            )
            x *= 10 ** (ajuste / 20)
            if i == 2:
                fase = _polaridad(suma[tramo], x[tramo], sr)
                if fase["sub_invertido"]:
                    x *= -1
            pico_aporte = _pico(x)
            pico_mayor = max(pico_aporte, pico_mayor)
            medidas[nombre] = {
                "objetivo_relativo_db": objetivo,
                "ganancia_db": round(ajuste, 3),
                "rms_relativo_drop_db": round(_db(drop) + ajuste - _db(ancla), 3)
                if drop
                else None,
                "compas_mas_fuerte": int(barras.argmax()) + 1,
                "pasa_altos_hz": _CORTES.get(i),
            }
            suma += x
            np.save(Path(tmp) / nombre, x)
            del x

        # Segunda suma sobre los mismos float32 que recibe FL Studio.
        comun = min(-5 - _db(_pico(suma)), -2 - _db(pico_mayor))
        suma.fill(0)
        for nombre, medida in medidas.items():
            x = np.load(
                Path(tmp) / (nombre + ".npy"), mmap_mode="c", allow_pickle=False
            )
            x *= 10 ** (comun / 20)
            suma += x
            medida["pico_aporte_dbfs"] = round(_db(_pico(x)), 3)
            wavfile.write(carpeta / nombre, sr, x)
            del x
    with (destino / "Mezcla.wav").open("xb") as f:
        wavfile.write(f, sr, suma.astype(np.float32))
    return {
        "decision": "Balance RMS relativo al bombo con protección de picos. Bombo y subgrave al centro. Recorte lateral a 120 Hz en instrumentos y efectos.",
        "ventana_compases": [inicio + 1, tramo.stop // compas],
        "polaridad": fase,
        "ganancia_comun_db": round(comun, 4),
        "pico_mezcla_dbfs": round(_db(_pico(suma)), 4),
        "pistas": medidas,
    }
