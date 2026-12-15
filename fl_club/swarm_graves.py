"""Interacción de bombo y bajo en mono durante los ataques del bombo.

En 20–120 Hz, la referencia sin interferencia es la suma de las energías
individuales. El cambio en dB compara la energía de la suma real con esa
referencia, con suelo de −120 dB. La correlación es el producto escalar
normalizado sin retardo. El solapamiento mide el porcentaje de bloques de
10 ms con bombo activo en los que el bajo alcanza −65 dBFS RMS y queda
como mínimo a −15 dB respecto al bombo. Los tres golpes con mayor pérdida
se muestran aunque no superen el umbral orientativo de alerta de 1,5 dB.
"""

import math
from pathlib import Path

import numpy as np
from scipy import signal
from scipy.io import wavfile

# Cada fila de energía representa 10 ms. Se analizan hasta 180 ms por ataque.
VENTANA = 18
MINIMO = 8
RMS_MIN = 10 ** (-65 / 20)
UMBRAL_DB = -1.5


def _abrir(carpeta, nombre):
    ruta = carpeta / nombre
    if (
        ruta.name != nombre
        or ruta.suffix.lower() != ".wav"
        or ruta.is_symlink()
        or not ruta.is_file()
    ):
        raise ValueError(f"Aporte de graves ausente o inválido ({nombre}).")
    sr, audio = wavfile.read(ruta, mmap=True)
    if (
        sr not in (44100, 48000)
        or audio.dtype != np.float32
        or audio.ndim != 2
        or audio.shape[1] != 2
    ):
        raise ValueError("Usa los aportes estéreo float32 a 44,1 o 48 kHz.")
    return sr, audio


def _potencias(kick, bass, sr, inicio, fin):
    """Filtrado continuo por bloques con hasta 0,5 s de historia del archivo."""
    paso = sr // 100
    previos = min(50, inicio // paso)
    filtro = signal.butter(4, [20, 120], fs=sr, btype="bandpass", output="sos")
    estado = np.zeros((len(filtro), 2, 2))
    cuadros = []
    for i in range(inicio - previos * paso, fin - paso + 1, paso * 500):
        n = min(500, (fin - i) // paso)
        tramo = slice(i, i + n * paso)
        mono = np.column_stack(
            [x[tramo].mean(axis=1, dtype="float64") for x in (kick, bass)]
        )
        if not np.isfinite(mono).all():
            raise ValueError("Se encontraron muestras de audio no finitas en graves.")
        filtrado, estado = signal.sosfilt(filtro, mono, axis=0, zi=estado)
        k, b = filtrado.T
        # La suma directa conserva precisión incluso al acercarse a un nulo.
        energia = np.column_stack((mono[:, 0] ** 2, k * k, b * b, k * b, (k + b) ** 2))
        cuadros.append(energia.reshape(n, paso, 5).mean(axis=1))
    datos = np.vstack(cuadros)
    # Detectar con el bombo de banda completa antes del retardo del filtro.
    pico = datos[previos:, 0].max()
    anterior = np.convolve(datos[:, 0], np.ones(5) / 5)[: len(datos)]
    anterior = np.r_[0, anterior[:-1]]
    umbral = max(RMS_MIN**2, pico * 0.02)
    candidatos = np.flatnonzero((datos[:, 0] >= umbral) & (datos[:, 0] > anterior * 5))
    golpes = []
    for indice in candidatos:
        if not golpes or indice - golpes[-1] >= 12:
            golpes.append(int(indice))
    return datos[previos:, 1:], [i - previos for i in golpes if i >= previos]


def _medir(filas, umbral_k):
    k, b, producto, suma = filas.sum(axis=0)
    activos = filas[:, 0] >= umbral_k
    # Coincidencia cuando el bajo no queda más de 15 dB por debajo del bombo.
    coincide = (filas[:, 1] >= RMS_MIN**2) & (filas[:, 1] >= filas[:, 0] * 10**-1.5)
    porcentaje = (
        100.0 * np.count_nonzero(activos & coincide) / max(1, np.count_nonzero(activos))
    )
    hay_bajo = b >= len(filas) * RMS_MIN**2
    return {
        "solapamiento_pct": round(float(porcentaje), 1),
        "correlacion": round(float(np.clip(producto / math.sqrt(k * b), -1, 1)), 4)
        if hay_bajo
        else None,
        "cambio_suma_db": round(10 * math.log10(max(suma / (k + b), 1e-12)), 3)
        if hay_bajo
        else None,
    }


def analizar(
    aportes: Path, bombo: str, bajo: str, inicio_s: float, duracion_s: float
) -> dict:
    """Medir en el tramo indicado y devolver tiempos absolutos de escucha."""
    carpeta = Path(aportes)
    sr, kick = _abrir(carpeta, bombo)
    sr_b, bass = _abrir(carpeta, bajo)
    if (carpeta / bombo).samefile(carpeta / bajo):
        raise ValueError("Selecciona dos pistas distintas para bombo y bajo.")
    if sr != sr_b or len(kick) != len(bass):
        raise ValueError("El bombo y el bajo difieren en frecuencia o longitud.")
    if not (
        math.isfinite(inicio_s)
        and math.isfinite(duracion_s)
        and inicio_s >= 0
        and duracion_s > 0
    ):
        raise ValueError("Intervalo de escucha inválido.")
    if max(inicio_s, duracion_s) > (len(kick) + 1) / sr:
        raise ValueError("Intervalo de escucha fuera de los aportes.")
    inicio = round(inicio_s * sr)
    fin = inicio + round(duracion_s * sr)
    if fin > len(kick):
        raise ValueError("Intervalo de escucha fuera de los aportes.")
    avisos, recomendaciones = [], []
    m = {
        "banda_hz": [20, 120],
        "ventana_max_ms": 10 * VENTANA,
        "umbral_perdida_db": UMBRAL_DB,
        "golpes_detectados": 0,
        "golpes_analizados": 0,
        "golpes_con_perdida": 0,
        "solapamiento_pct": None,
        "correlacion": None,
        "cambio_suma_db": None,
        "peores_golpes": [],
    }
    informe = {"avisos": avisos, "metricas": m, "recomendaciones": recomendaciones}
    if fin - inicio < MINIMO * (sr // 100):
        avisos.append(
            "El fragmento no llega a 80 ms. Amplía el intervalo para medir graves."
        )
        return informe
    energia, golpes = _potencias(kick, bass, sr, inicio, fin)
    m["golpes_detectados"] = len(golpes)
    umbral_k = max(RMS_MIN**2, energia[:, 0].max() * 0.004)
    tramos, perdidas = [], []
    for i, siguiente in zip(golpes, golpes[1:] + [len(energia)]):
        tramo = energia[i : min(i + VENTANA, siguiente)]
        if len(tramo) < MINIMO or tramo[:, 0].max() < umbral_k:
            continue
        tramos.append(tramo)
        detalle = _medir(tramo, umbral_k)
        delta = detalle["cambio_suma_db"]
        if delta is not None and delta < 0:
            perdidas.append({"inicio_s": round(inicio / sr + i / 100, 4), **detalle})
    if not tramos:
        avisos.append(
            "No se detectaron ataques de bombo con graves suficientes en el tramo."
        )
        recomendaciones.append(
            "Comprueba las pistas elegidas y selecciona varios compases con bombo y bajo."
        )
        return informe
    m.update(_medir(np.vstack(tramos), umbral_k))
    m["golpes_analizados"] = len(tramos)
    m["golpes_con_perdida"] = sum(x["cambio_suma_db"] <= UMBRAL_DB for x in perdidas)
    m["peores_golpes"] = sorted(perdidas, key=lambda x: x["cambio_suma_db"])[:3]
    if len(tramos) < 3:
        avisos.append(
            "Hay menos de tres ataques medibles. Amplía el tramo antes de generalizar."
        )
    if m["correlacion"] is None:
        recomendaciones.append(
            "El bajo apenas suena durante los ataques. Comprueba su entrada entre golpes antes de añadir sidechain."
        )
    if m["golpes_con_perdida"]:
        peor = m["peores_golpes"][0]
        avisos.append(
            f"La suma pierde al menos 1,5 dB en graves respecto a la suma de energías "
            f"({m['golpes_con_perdida']} de {len(tramos)} golpes)."
        )
        recomendaciones.append(
            f"Escucha bombo y bajo juntos en mono en {peor['inicio_s']:.2f} s. Compara la duración de la cola del bombo y la entrada del bajo con el resto de golpes."
        )
    return informe
