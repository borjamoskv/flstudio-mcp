"""Reabre la exportación y verifica la suma de las pistas y la escucha en mono."""

import math
import subprocess
from pathlib import Path

import numpy as np
from scipy import signal

if __package__:
    from .lectura_wav import leer_wav
    from .medidor import medir
else:
    from lectura_wav import leer_wav
    from medidor import medir


def _abrir(path, formato=None, entrega=False):
    """Los archivos de trabajo son float32. El máster puede llegar en PCM."""
    try:
        sr, x = leer_wav(path, mmap=True)
    except ValueError:
        if not entrega:
            raise
        # Los WAV de 24 bits no admiten mmap en SciPy.
        sr, x = leer_wav(path)
    if x.ndim != 2 or x.shape[1] != 2 or sr not in (44100, 48000) or len(x) < sr:
        raise ValueError(
            f"{path.name} debe ser estéreo a 44,1 o 48 kHz y durar al menos 1 s."
        )
    if formato is not None and (sr, len(x)) != formato:
        raise ValueError(f"{path.name} difiere en frecuencia o longitud del premáster.")
    if entrega and x.dtype.kind == "i":
        x = x.astype("float32") / (2 ** (8 * x.dtype.itemsize - 1))
    if x.dtype != np.float32:
        raise ValueError(f"Se esperaba WAV float32 en {path.name}.")
    return sr, x


def _db(pico):
    return 20 * math.log10(max(float(pico), 1e-12))


def _corr(energia):
    den = math.sqrt(energia[0, 0] * energia[1, 1])
    return float(np.clip(energia[0, 1] / den, -1, 1)) if den > 0 else None


def _mono(energia):
    # El nivel de (L+R)/2 se compara con el RMS estéreo. Un dual mono da 0 dB.
    ratio = energia.sum() / (2 * energia.trace())
    return 10 * math.log10(max(float(ratio), 1e-24))


def _extremos_4x(x, sr):
    """Comprobar el primer y último décimo, incluidos los transitorios al cortar."""
    # Ciertos medidores pierden picos al vaciar el filtro al final del WAV.
    # Se descarta el borde artificial de cada segmento.
    n = sr // 10
    bordes = [x[: n + 40], x[-n - 40 :][::-1]]
    maximo = 0.0
    for borde in bordes:
        z = np.pad(borde.astype("float64"), ((40, 0), (0, 0)))
        interpolado = signal.resample_poly(z, 4, 1, axis=0, window=("kaiser", 9.0))
        maximo = max(maximo, np.abs(interpolado[:-160]).max())
    return _db(maximo)


def _estereo(x, sr, hz, nombre, avisos):
    filt = signal.butter(4, [20, hz], fs=sr, btype="bandpass", output="sos")
    estado = np.zeros((len(filt), 2, 2))
    total, graves = np.zeros((2, 2)), np.zeros((2, 2))
    instantes = []
    pico = 0.0
    for i in range(0, len(x), sr):
        bloque = x[i : i + sr].astype("float64")
        if not np.isfinite(bloque).all():
            raise ValueError(f"{nombre} contiene muestras no finitas.")
        pico = max(pico, float(np.max(np.abs(bloque))))
        total += bloque.T @ bloque
        bajos, estado = signal.sosfilt(filt, bloque, axis=0, zi=estado)
        energia = bajos.T @ bajos
        graves += energia
        if len(bloque) == sr:
            instantes.append((energia, i // sr))
    if not pico:
        raise ValueError(f"{nombre} está en silencio.")
    # Ignorar fondos silenciosos y colas más de 12 dB por debajo del RMS global.
    umbral = max(1e-6, graves.trace() / (2 * len(x)) / 16)
    peor = min(
        ((_mono(e), t) for e, t in instantes if e.trace() / (2 * sr) >= umbral),
        default=None,
    )
    hay_graves = graves.trace() / (2 * len(x)) > 1e-7
    cambio = _mono(graves) if hay_graves else None
    correlacion = _corr(total)
    if correlacion is not None and correlacion < 0:
        avisos.append(f"{nombre} tiene correlación L/R negativa. Revisa la suma mono.")
    if peor and peor[0] < -1:
        avisos.append(
            f"{nombre} pierde {-peor[0]:.1f} dB en mono entre 20 y {hz} Hz "
            f"en el segundo que empieza en {peor[1]} s. Escucha el bombo y el bajo juntos."
        )
    elif cambio is not None and cambio < -1:
        avisos.append(f"{nombre} pierde {-cambio:.1f} dB en graves al pasar a mono.")
    return {
        "pico_dbfs": _db(pico),
        "correlacion_lr": correlacion,
        "correlacion_grave_lr": _corr(graves) if hay_graves else None,
        "cambio_grave_mono_db": cambio,
        "peor_cambio_grave_mono_db": peor[0] if peor else None,
        "inicio_peor_tramo_s": peor[1] if peor else None,
    }


def evaluar(
    mix: Path, master: Path, aportes: Path, originales: list[str], corte_hz: int = 120
) -> dict:
    """Mide los WAV guardados. Las alertas musicales no invalidan la exportación."""
    errores, avisos = [], []
    info = {"correcto": False, "errores": errores, "avisos": avisos}
    try:
        hz = 120 if corte_hz == 0 else corte_hz
        if not 30 <= hz <= 180:
            raise ValueError("El corte de diagnóstico debe ser 0 o de 30 a 180 Hz.")
        carpeta = Path(aportes).resolve(strict=True)
        if not originales or len(set(originales)) != len(originales):
            raise ValueError("Indica los nombres de las pistas sin duplicados.")
        for nombre in originales:
            path = carpeta / nombre
            if (
                path.name != nombre
                or path.suffix.lower() != ".wav"
                or path.is_symlink()
                or not path.is_file()
            ):
                raise ValueError(
                    f"Aporte ausente o inválido en la carpeta de pistas ({nombre})."
                )
        extras = [
            p.name
            for p in carpeta.iterdir()
            if p.suffix.lower() == ".wav" and p.name not in originales
        ]
        if extras:
            avisos.append(
                "WAV ajenos al perfil excluidos de la suma: "
                + ", ".join(sorted(extras))
            )
        sr, x = _abrir(Path(mix))
        formato = (sr, len(x))
        _, y = _abrir(Path(master), formato, entrega=True)
        info.update(
            frecuencia=sr,
            muestras_por_canal=len(x),
            pistas=len(originales),
            banda_grave_hz=[20, hz],
        )
        info["mezcla"] = _estereo(x, sr, hz, "El premáster", avisos)
        info["master"] = _estereo(y, sr, hz, "El máster", avisos)

        # Comparación a ganancia unitaria desde la primera hasta la última muestra.
        partes = [_abrir(carpeta / nombre, formato)[1] for nombre in originales]
        pico_error = 0.0
        centros = np.zeros((2, 2))
        for i in range(0, len(x), sr):
            tramo = slice(i, i + sr)
            resta = x[tramo].astype("float64")
            mono = np.column_stack(
                (resta.mean(axis=1), y[tramo].mean(axis=1, dtype="float64"))
            )
            centros += mono.T @ mono
            for nombre, parte in zip(originales, partes):
                if not np.isfinite(parte[tramo]).all():
                    raise ValueError(f"{nombre} contiene muestras no finitas.")
                resta -= parte[tramo]
            pico_error = max(pico_error, float(np.max(np.abs(resta))))
        del partes
        info["residuo_suma_pico_dbfs"] = _db(pico_error)
        if pico_error > 1e-6:
            errores.append(
                "El residuo supera −120 dBFS. Revisa la alineación, los niveles y las pistas duplicadas."
            )
        sim = _corr(centros)
        info["correlacion_mono_mezcla_master"] = sim
        if sim is not None and sim < 0.9:
            avisos.append(
                "El centro cambia entre premáster y máster. Comprueba el inicio, la fase y el procesamiento."
            )

        niveles = medir(y, sr)
        if not all(math.isfinite(valor) for valor in niveles.values()):
            raise ValueError("Medición de sonoridad o de pico real inválida.")
        info["master"].update(niveles)
        borde = _extremos_4x(y, sr)
        info["master"]["pico_extremos_4x_db"] = borde
        if info["master"]["pico_dbfs"] >= 0:
            errores.append("El máster alcanza o supera 0 dBFS de pico de muestra.")
        elif niveles["dbtp"] > 0:
            errores.append("El pico real del máster supera 0 dBTP.")
        elif borde > 0:
            errores.append(
                "El pico estimado a 4× en los extremos del máster supera 0 dB."
            )
        elif max(niveles["dbtp"], borde, info["master"]["pico_dbfs"]) > -1:
            avisos.append("Queda menos de 1 dB de margen de pico real en el máster.")
    except (OSError, EOFError, ValueError, subprocess.SubprocessError) as exc:
        errores.append(str(exc) or "No se pudo leer o medir la exportación.")
    info["correcto"] = not errores
    return info
