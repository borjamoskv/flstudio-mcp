"""Contraste y cresta local en dos WAV alineados. No modifica las señales.

Cada ventana mide el pico de muestra y el RMS de ambos canales. La cresta
es su cociente en dB. Al comparar crestas se cancela una ganancia constante.
Es una pista para escuchar el ataque, no una medida perceptual del transitorio.
"""

import math
import wave
from pathlib import Path

import numpy as np
from scipy.io import wavfile

VENTANAS_S = 10
UMBRAL_AVISO_DB = 1.5
MAX_PUNTOS = 60


def _bloques(path, sr, n, leer):
    if sr not in (44100, 48000) or n < sr:
        raise ValueError(f"{path.name} requiere 44,1 o 48 kHz y al menos un segundo.")
    paso = sr // VENTANAS_S
    cuenta = math.ceil(n / paso)
    energia = np.empty(cuenta)
    cresta = np.zeros(cuenta)
    indices = np.empty(cuenta, dtype=np.int64)
    for i, inicio in enumerate(range(0, n, paso)):
        longitud = min(paso, n - inicio)
        x = leer(inicio, longitud)
        if x.shape != (longitud, 2) or not np.isfinite(x).all():
            raise ValueError(f"{path.name} contiene muestras inválidas o incompletas.")
        indice = np.abs(x).argmax()
        indices[i] = inicio + indice // 2
        energia[i] = np.mean(x * x)
        if energia[i]:
            cresta[i] = 10 * math.log10(x.flat[indice] ** 2 / energia[i])
    return sr, n, energia, cresta, indices


def _medir(path):
    try:
        sr, x = wavfile.read(path, mmap=True)
    except ValueError:
        # SciPy no admite mmap para PCM24. Decodificar por bloques sin cargar el WAV.
        with wave.open(str(path), "rb") as wav:
            if wav.getnchannels() != 2 or wav.getsampwidth() != 3:
                raise ValueError(f"Se esperaba PCM24 estéreo en {path.name}.") from None

            def leer(_, cantidad):
                b = np.frombuffer(wav.readframes(cantidad), dtype="u1").reshape(-1, 3)
                entero = b[:, 2].view("i1").astype(float) * 65536
                entero += b[:, 1].astype(float) * 256 + b[:, 0]
                return entero.reshape(-1, 2) / 8388608.0

            return _bloques(path, wav.getframerate(), wav.getnframes(), leer)
    if x.ndim != 2 or x.shape[1] != 2 or x.dtype.kind not in "fi":
        raise ValueError(f"Se esperaba WAV estéreo en {path.name}.")
    escala = 2 ** (8 * x.dtype.itemsize - 1) if x.dtype.kind == "i" else 1.0
    return _bloques(path, sr, len(x), lambda i, k: x[i : i + k].astype(float) / escala)


def _db(energia):
    return round(10 * math.log10(energia), 3) if energia >= 1e-9 else None


def _intenso(energia, pesos, duracion):
    """Tramo de 3 s de máximo RMS con salto de 100 ms y extremo final incluido."""
    ancho = min(len(energia), 3 * VENTANAS_S)
    kernel = np.ones(ancho)
    promedio = np.convolve(energia * pesos, kernel, "valid") / np.convolve(
        pesos, kernel, "valid"
    )
    i = int(promedio.argmax())
    return {
        "inicio_s": i / VENTANAS_S,
        "fin_s": round(min((i + ancho) / VENTANAS_S, duracion), 6),
        "rms_dbfs": _db(promedio[i]),
    }


def _contraste(energia, comunes, segundos):
    # P90 − P10 de niveles RMS de segundos completos con señal común en al menos la mitad.
    completos = segundos * VENTANAS_S
    secciones = energia[:completos].reshape(-1, VENTANAS_S)
    validas = comunes[:completos].reshape(-1, VENTANAS_S).mean(axis=1) >= 0.5
    if validas.sum() < 2:
        return None
    niveles = 10 * np.log10(secciones[validas].mean(axis=1))
    return round(float(np.percentile(niveles, 90) - np.percentile(niveles, 10)), 3)


def _serie(x, y, perdida, comunes, pesos):
    """Máximo de 60 puntos. Cada punto conserva la mayor pérdida de su intervalo."""
    ancho = max(VENTANAS_S, math.ceil(len(x) / MAX_PUNTOS))
    serie = []
    for i in range(0, len(x), ancho):
        tramo = slice(i, i + ancho)
        cambios = perdida[tramo][comunes[tramo]]
        serie.append(
            {
                "inicio_s": i / VENTANAS_S,
                "mezcla_dbfs": _db(np.average(x[tramo], weights=pesos[tramo])),
                "master_dbfs": _db(np.average(y[tramo], weights=pesos[tramo])),
                "perdida_cresta_db": round(float(cambios.max()), 3)
                if cambios.size
                else None,
            }
        )
    return serie


def analizar(mezcla: Path, master: Path) -> dict:
    """Estima qué segundos conviene escuchar. Un valor positivo indica menos cresta."""
    sr, n, x, cx, picos = _medir(Path(mezcla))
    sr2, n2, y, cy, _ = _medir(Path(master))
    if (sr, n) != (sr2, n2):
        raise ValueError(
            "Alinea los WAV y usa igual frecuencia de muestreo y longitud."
        )
    # Descartar ruido de dither y colas más de 45 dB por debajo del mayor RMS local.
    activos_x = x >= max(1e-9, x.max() * 10**-4.5)
    activos_y = y >= max(1e-9, y.max() * 10**-4.5)
    comunes = activos_x & activos_y
    # Menos de 50 ms de cola no permite comparar un ciclo de 20 Hz.
    if 0 < n % (sr // VENTANAS_S) < sr // 20:
        comunes[-1] = False
    # La última ventana puede estar incompleta. Ponderar por su duración real.
    pesos = np.ones(len(x))
    paso = sr // VENTANAS_S
    pesos[-1] = (n - (len(x) - 1) * paso) / paso
    perdida = cx - cy
    avisos, recomendaciones = [], []
    m = {
        "duracion_s": round(n / sr, 6),
        "ventana_ms": 100,
        "ventanas_comparadas": int(comunes.sum()),
        "umbral_aviso_db": UMBRAL_AVISO_DB,
        "contraste_mezcla_db": _contraste(x, comunes, n // sr),
        "contraste_master_db": _contraste(y, comunes, n // sr),
        "tramo_intenso_mezcla": _intenso(x, pesos, n / sr) if activos_x.any() else None,
        "tramo_intenso_master": _intenso(y, pesos, n / sr) if activos_y.any() else None,
        "perdida_cresta_max_db": None,
        "perdida_cresta_mediana_db": None,
        "peor_ataque_s": None,
        "serie": _serie(x, y, perdida, comunes, pesos),
    }
    for nombre, activos in (("premáster", activos_x), ("máster", activos_y)):
        if not activos.any():
            avisos.append(
                f"El {nombre} está en silencio o bajo el umbral de −90 dBFS RMS."
            )
    if activos_x.any() and activos_y.any():
        distintas = np.flatnonzero((activos_x & (y < 1e-9)) | (activos_y & (x < 1e-9)))
        if distintas.size:
            avisos.append(
                f"Hay silencio en una sola versión desde {distintas[0] / VENTANAS_S:.1f} s."
            )
            recomendaciones.append(
                "Comprueba los cortes, los fundidos y la alineación de los WAV."
            )
    if comunes.any():
        i = int(np.argmax(np.where(comunes, perdida, -np.inf)))
        m["perdida_cresta_max_db"] = round(float(perdida[i]), 3)
        m["perdida_cresta_mediana_db"] = round(float(np.median(perdida[comunes])), 3)
        if perdida[i] >= UMBRAL_AVISO_DB:
            t = round(int(picos[i]) / sr, 6)
            m["peor_ataque_s"] = t
            avisos.append(
                f"Cerca de {t:.3f} s la cresta local cae {perdida[i]:.1f} dB."
            )
            recomendaciones.append(
                f"Alterna A y B a igual sonoridad en {t:.3f} s. Si el ataque pierde definición, prueba menos limitación."
            )
    else:
        recomendaciones.append(
            "Revisa las entradas. No hay señal común suficiente para comparar la cresta."
        )
    return {"avisos": avisos, "metricas": m, "recomendaciones": recomendaciones}
