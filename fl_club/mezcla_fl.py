"""Balance de prueba por niveles relativos. Sin modelos de IA ni conexiones externas."""

import argparse
import hashlib
import json
import math
import shutil
from pathlib import Path

import numpy as np
from lectura_wav import leer_wav
from medidor import medir
from scipy import ndimage, signal
from scipy.io import wavfile


def db(amp):
    return float(20 * np.log10(max(1e-12, float(amp))))


def gain(d):
    return 10 ** (d / 20)


def rms(x):
    return np.sqrt(np.mean(np.square(x, dtype="float64")))


def peak(x):
    return float(np.max(np.abs(x)))


_BLOQUE = 262144


def _posible_recorte_pcm(x):
    """Tres muestras seguidas en el mismo extremo de un canal sugieren recorte."""
    limites = np.iinfo(x.dtype)
    # SciPy entrega el PCM24 alineado a la izquierda en int32.
    positivo = limites.max - (255 if x.dtype.itemsize == 4 else 0)
    for i in range(0, len(x), _BLOQUE):
        z = x[i : i + _BLOQUE + 2]
        for extremo in (z == limites.min, z >= positivo):
            if (extremo[:-2] & extremo[1:-1] & extremo[2:]).any():
                return True
    return False


def _huella_audio(x):
    """Comparar muestras decodificadas sin incluir nombres ni metadatos de FL."""
    firma = hashlib.blake2b(digest_size=16)
    for i in range(0, len(x), _BLOQUE):
        # Normalizar ceros negativos, dejando intactas las muestras originales.
        firma.update(np.ascontiguousarray(x[i : i + _BLOQUE] + np.float32(0)))
    return firma.digest()


def _es_suma(x, suma, pico_dbfs):
    """Una pista es la suma de las demás si 2 × pista coincide con la suma total."""
    tolerancia = gain(pico_dbfs - 80)
    for i in range(0, len(x), _BLOQUE):
        tramo = slice(i, i + _BLOQUE)
        if peak(suma[tramo] - 2.0 * x[tramo].astype("float64")) > tolerancia:
            return False
    return True


def read(path, *, avisos=None):
    sr, x = leer_wav(path)
    if (
        sr not in (44100, 48000)
        or x.ndim > 2
        or (x.ndim == 2 and x.shape[1] not in (1, 2))
    ):
        raise ValueError(f"{path} debe ser WAV mono o estéreo a 44,1 o 48 kHz")
    if x.dtype.kind == "i":
        if avisos is not None and _posible_recorte_pcm(x):
            avisos.append(
                f"{Path(path).name} — Posible recorte PCM. Hay tres o más muestras "
                "seguidas al límite. Escucha el original antes de ajustar la ganancia."
            )
        x = x.astype("float32") / (2.0 ** (8 * x.dtype.itemsize - 1))
    elif x.dtype.kind == "f":
        x = x.astype("float32", copy=False)
    else:
        raise ValueError("Usa PCM de 16/24/32 bits o float.")
    if x.ndim == 1:
        x = x[:, None]
    if x.shape[1] == 1:
        x = np.repeat(x, 2, axis=1)
    if not len(x) or not np.isfinite(x).all():
        raise ValueError(f"Audio vacío o inválido en {path}")
    return sr, x


def peaks4(x):
    # Se solapan las entradas del filtro FIR entre bloques.
    y = np.empty(len(x), "float32")
    for a in range(0, len(x), 262144):
        z = min(a + 262144, len(x))
        start = max(a - 40, 0)
        hi = signal.resample_poly(
            x[start : z + 40], 4, 1, axis=0, window=("kaiser", 9.0)
        )
        y[a:z] = np.max(
            abs(hi[(a - start) * 4 : (z - start) * 4]).reshape(-1, 8), axis=1
        )
    return y


def preview(x, sr):
    # Variante de escucha. Hasta 2 dB de limitación estéreo para conservar el golpe.
    # Medida a 4x aproximada. Comprobar el resultado con medidor externo.
    ceiling = -1.2
    pk = peaks4(x)
    drive = ceiling - db(pk.max()) + 2
    need = np.maximum(0, 20 * np.log10(np.maximum(pk, 1.0e-10)) + drive - ceiling)
    ahead = round(0.003 * sr)
    rel = round(0.046 * sr)
    # Envolvente aplicada de forma idéntica a izquierda y derecha.
    width = 2 * ahead + 1
    front = ndimage.maximum_filter1d(need, width)
    hold = ndimage.maximum_filter1d(front, rel, origin=(rel - 1) // 2)
    reduction = ndimage.uniform_filter1d(hold, width)
    reduction = np.maximum(need, reduction)
    result = x * 10 ** ((drive - reduction[:, None]) / 20)
    measured = db(peaks4(result).max())
    check_tp = (
        medir(result, sr)["dbtp"]
        if shutil.which("ffmpeg") and len(x) >= sr
        else measured
    )
    correct = min(0, ceiling - max(measured, check_tp))
    result *= gain(correct)
    return result, {
        "ganancia_db": drive + correct,
        "reduccion_max_db": float(reduction.max()),
        "pico_estimado_4x_db": measured + correct,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pistas", type=Path)
    parser.add_argument(
        "perfil", type=Path, help="JSON con rutas relativas y objetivos de nivel"
    )
    parser.add_argument("destino", type=Path, help="Carpeta nueva")
    parser.add_argument(
        "--previa",
        action="store_true",
        help="Obtener también una versión limitada de escucha",
    )
    parser.add_argument(
        "--mantener",
        action="store_true",
        help="Mantener el balance y ajustar solo el margen común",
    )
    args = parser.parse_args()
    conf = json.loads(args.perfil.read_text(encoding="utf-8-sig"))
    if args.destino.exists():
        parser.error("Elige un destino nuevo.")
    config = conf["pistas"]
    ref = conf["ancla"]
    if not config or ref not in config or config[ref] != 0:
        parser.error("El ancla debe estar en el perfil con objetivo 0 dB.")
    limit = float(conf["limite_db"])
    if not 0 <= limit <= 6:
        parser.error("El límite permitido es 0 a 6 dB por pista.")
    sr, n = None, None
    stats = {}
    seen = set()
    avisos = []
    huellas = {}
    suma = None
    for name, target in config.items():
        path = args.pistas / name
        if (
            not math.isfinite(float(target))
            or Path(name).name != name
            or path.suffix.lower() != ".wav"
            or path.resolve() in seen
        ):
            parser.error("Usa nombres WAV únicos y objetivos en dB válidos.")
        seen.add(path.resolve())
        rate, x = read(path, avisos=avisos)
        if sr is None:
            sr = rate
            n = len(x)
            start = round(float(conf["inicio_s"]) * sr)
            stop = start + round(float(conf["duracion_s"]) * sr)
            if not 0 <= start < stop <= n:
                parser.error("Intervalo de medida fuera de la canción.")
            if len(config) > 2:
                suma = np.zeros((n, 2), "float64")
        if rate != sr or len(x) != n:
            parser.error(
                f"Longitud o frecuencia incompatible en {name}. Reexporta alineado."
            )
        r = db(rms(x[start:stop]))
        stats[name] = {"rms_tramo_dbfs": r, "pico_dbfs": db(peak(x))}
        if suma is not None:
            suma += x
        if stats[name]["pico_dbfs"] > -75:
            primera = huellas.setdefault(_huella_audio(x), name)
            if primera != name:
                avisos.append(
                    f"{name} y {primera} contienen audio idéntico. Comprueba si la duplicación es intencional."
                )
        if r < -75:
            stats[name]["aviso"] = "Nivel muy bajo en el tramo. Sin ajuste individual."
        del x
    if stats[ref]["rms_tramo_dbfs"] < -75:
        parser.error("Ancla sin señal útil. Elige otro tramo.")
    activas = {nombre for nombre, datos in stats.items() if datos["pico_dbfs"] > -75}
    mix = np.zeros((n, 2), "float64")
    for name, target in config.items():
        diff = (
            stats[ref]["rms_tramo_dbfs"] + float(target) - stats[name]["rms_tramo_dbfs"]
        )
        delta = (
            0.0
            if args.mantener or "aviso" in stats[name]
            else float(np.clip(diff, -limit, limit))
        )
        stats[name]["ajuste_db"] = delta
        x = read(args.pistas / name)[1]
        if (
            len(activas) >= 3
            and name in activas
            and _es_suma(x, suma, stats[name]["pico_dbfs"])
        ):
            avisos.append(
                f"{name} coincide con la suma de las demás pistas antes del balance. "
                "Comprueba si has incluido el bus máster junto a sus fuentes."
            )
        mix += x * gain(delta)
        del x
    del suma
    if db(peak(mix)) < -75:
        parser.error("Suma casi nula. Comprueba fase y polaridad.")
    common = -5.0 - db(peak(mix))
    if common > 18:
        parser.error("Suma inusualmente baja. Revisa las pistas de entrada.")
    folder = args.destino
    (folder / "Aportes").mkdir(parents=True, exist_ok=False)
    mix.fill(0.0)
    for name in config:
        y = (
            read(args.pistas / name)[1] * gain(stats[name]["ajuste_db"] + common)
        ).astype("float32")
        pico = db(peak(y))
        stats[name]["pico_aporte_dbfs"] = pico
        if pico > 0:
            avisos.append(
                f"{name} supera 0 dBFS tras el ajuste ({pico:+.2f} dBFS). "
                "Conserva el WAV flotante y baja el nivel antes de convertirlo a PCM."
            )
        wavfile.write(folder / "Aportes" / name, sr, y)
        mix += y
    mix = mix.astype("float32")
    wavfile.write(folder / "Mezcla.wav", sr, mix)
    diff = mix.astype("float64")
    for name in config:
        diff -= read(folder / "Aportes" / name)[1]
    err = db(peak(diff))
    if err > -120:
        raise RuntimeError("Fallo en la reconstrucción de la mezcla.")
    del diff
    low = signal.sosfilt(
        signal.butter(4, 120, btype="lowpass", fs=sr, output="sos"),
        mix[start:stop],
        axis=0,
    )
    report = {
        "motor": "Balance RMS por reglas. No usa Diff2Mix ni ITO-Master.",
        "avisos": avisos,
        "frecuencia": sr,
        "muestras_por_canal": n,
        "inicio_tramo": start,
        "fin_exclusivo": stop,
        "ajuste_comun_db": common,
        "pistas": stats,
        "pico_mezcla_dbfs": db(peak(mix)),
        "residuo_suma_pico_dbfs": err,
        "cambio_grave_mono_db": db(rms(low.mean(axis=1))) - db(rms(low))
        if rms(low) > 1.0e-7
        else None,
    }
    if args.previa:
        out, report["previa"] = preview(mix, sr)
        wavfile.write(folder / "Previa_limitada.wav", sr, out.astype("float32"))
    txt = json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False)
    (folder / "mediciones.json").write_text(txt, encoding="utf-8")
    print(txt)


if __name__ == "__main__":
    main()
