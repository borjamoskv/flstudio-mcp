"""Comparación espectral relativa de WAV sin alterar la ganancia ni el audio."""

from math import ceil, log10
from pathlib import Path

import numpy as np
from lectura_wav import leer_wav
from scipy import fft, signal

LIMITES_HZ = (20, 60, 120, 250, 500, 2000, 5000, 10000, 20000)
NOMBRES = (
    "Subgrave",
    "Grave",
    "Grave alto",
    "Medio bajo",
    "Medio",
    "Presencia",
    "Brillo",
    "Aire",
)
# Umbrales de medida, independientes del género.
MINIMO_RMS_DBFS = -80
PUERTA_DB = -40
MINIMO_BANDA_DB = -45


def _ventanas(ruta):
    """Potencia media de canales por banda. La separación entre bins es de 2 Hz."""
    try:
        sr, x = leer_wav(ruta, mmap=True)
    except ValueError:
        # El PCM de 24 bits se lee en enteros de 32 bits alineados a la izquierda.
        sr, x = leer_wav(ruta)
    if x.ndim == 1:
        x = x[:, None]
    if x.ndim != 2 or x.shape[1] not in (1, 2) or not 40000 < sr <= 384000:
        raise ValueError(
            f"{ruta.name} requiere WAV mono o estéreo a más de 40 y hasta 384 kHz."
        )
    if x.dtype.kind not in ("i", "f"):
        raise ValueError(f"{ruta.name} requiere WAV PCM de 16, 24 o 32 bits o float.")
    escala = 2.0 ** (8 * x.dtype.itemsize - 1) if x.dtype.kind == "i" else 1.0
    n = 2 * round(sr / 4)
    if len(x) < n:
        raise ValueError(f"{ruta.name} requiere al menos medio segundo de audio.")
    ventana = signal.windows.hann(n, sym=False)[:, None]
    # El factor 2 integra ambas mitades del espectro. DC y Nyquist quedan fuera.
    escala_fft = 2 / (n * np.sum(ventana**2))
    # Repartir los bins de frontera entre bandas. Los límites son físicos incluso
    # cuando los WAV tienen tasas de muestreo distintas.
    bordes = np.asarray(LIMITES_HZ) * (n / sr) + 0.5
    k = bordes.astype(int)
    fraccion = bordes - k
    potencias = []
    # Cubrir también la cola con una ventana completa, sin rellenar con ceros.
    saltos = ceil((len(x) - n) / (n // 2))
    for inicio in np.linspace(0, len(x) - n, saltos + 1, dtype=int):
        bloque = x[inicio : inicio + n].astype("float64") / escala
        if not np.isfinite(bloque).all():
            raise ValueError(f"{ruta.name} contiene muestras no finitas.")
        espectro = fft.rfft(bloque * ventana, axis=0)
        energia = np.mean(np.abs(espectro) ** 2, axis=1)
        acumulada = np.cumsum(energia)
        extremos = acumulada[k - 1] + fraccion * energia[k]
        potencias.append(np.diff(extremos) * escala_fft)
    if not np.isfinite(potencias).all():
        raise ValueError(f"{ruta.name} contiene audio fuera de rango.")
    return {
        "frecuencia_hz": int(sr),
        "canales": int(x.shape[1]),
        "duracion_s": round(len(x) / sr, 4),
        "ventanas": len(potencias),
    }, np.maximum(potencias, 0)


def _perfil(ruta, etiqueta, avisos):
    info, potencias = _ventanas(Path(ruta))
    total = potencias.sum(axis=1)
    maximo = total.max()
    if maximo < 10 ** (MINIMO_RMS_DBFS / 10):
        avisos.append(
            f"{etiqueta} sin señal suficiente entre 20 y 20 000 Hz. "
            f"Ninguna ventana alcanza {MINIMO_RMS_DBFS} dBFS RMS."
        )
        info["ventanas_activas"] = 0
        return info, None
    activas = total >= maximo * 10 ** (PUERTA_DB / 10)
    info["ventanas_activas"] = int(activas.sum())
    potencia = potencias[activas]
    partes = potencia.sum(axis=0) / potencia.sum()
    # La mediana y la dispersión describen los cambios a lo largo del tema.
    p10, p50, p90 = np.percentile(potencia / total[activas, None], [10, 50, 90], axis=0)
    return info, np.stack((partes, p10, p50, p90), axis=1)


def _distribucion(perfil, i):
    if perfil is None:
        return None
    return {
        nombre: round(100 * float(valor), 5)
        for nombre, valor in zip(
            ("energia_pct", "p10_pct", "mediana_pct", "p90_pct"), perfil[i]
        )
    }


def analizar(master: Path, referencia: Path | None = None) -> dict:
    """Diferencia en dB de la fracción de energía de cada banda, máster menos referencia.

    Se analiza cada archivo en su propia rejilla temporal sin emparejar muestras.
    Los percentiles usan el porcentaje de cada ventana activa. El reparto global
    integra la potencia de todas las ventanas activas antes de normalizar.
    """
    avisos, recomendaciones = [], []
    info, mezcla = _perfil(master, "Máster", avisos)
    ref_info, ref = None, None
    if referencia is not None:
        if Path(master).samefile(referencia):
            avisos.append(
                "La referencia es el propio máster. Usa un WAV independiente para contrastar."
            )
            ref_info, ref = info, mezcla
        else:
            ref_info, ref = _perfil(referencia, "Referencia", avisos)
    bandas, comparables = [], []
    for i, nombre in enumerate(NOMBRES):
        datos = {
            "nombre": nombre,
            "rango_hz": list(LIMITES_HZ[i : i + 2]),
            "master": _distribucion(mezcla, i),
            "referencia": _distribucion(ref, i),
            "delta_db": None,
        }
        if mezcla is not None and ref is not None:
            a, b = mezcla[i, 0], ref[i, 0]
            if min(a, b) >= 10 ** (MINIMO_BANDA_DB / 10):
                datos["delta_db"] = round(10 * log10(a / b), 3)
                comparables.append(datos)
        bandas.append(datos)
    if comparables:
        mayor = max(comparables, key=lambda banda: abs(banda["delta_db"]))
        delta = mayor["delta_db"]
        if abs(delta) >= 1:
            lo, hi = mayor["rango_hz"]
            recomendaciones.append(
                f"Escucha primero {lo}–{hi} Hz en pasajes equivalentes a sonoridad igualada. "
                f"La proporción de energía del máster difiere {delta:+.1f} dB de la referencia. "
                "Comprueba el arreglo y los niveles por pista antes de ecualizar."
            )
    elif mezcla is not None and ref is not None:
        avisos.append(
            "Sin bandas con energía suficiente en ambos archivos para calcular diferencias."
        )
    metricas = {
        "master": info,
        "referencia": ref_info,
        "ventana_s": 0.5,
        "paso_max_s": 0.25,
        "puerta_relativa_db": PUERTA_DB,
        "minimo_banda_db": MINIMO_BANDA_DB,
        "normalizacion": "Energía de cada banda respecto al total de 20 a 20 000 Hz en cada WAV.",
        "delta_db": "Máster menos referencia en dB relativos. Nulo si falta señal o referencia.",
        "bandas_comparadas": len(comparables),
        "bandas": bandas,
    }
    return {"avisos": avisos, "metricas": metricas, "recomendaciones": recomendaciones}
