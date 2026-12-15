"""Verificación local de un WAV generado, antes de ofrecerlo para escucha."""

import hashlib
import itertools
import math
import subprocess
from pathlib import Path


def _bandas(x, sr):
    """Potencia media entre canales. FFT de un segundo, ventanas Hann al 50 %."""
    import numpy as np
    from scipy.fft import rfft

    # Solo se presentan bandas disponibles por debajo de Nyquist.
    fin = min(20_000, sr // 2)
    bordes = [f for f in (20, 60, 120, 250, 500, 2000, 5000, 10_000) if f < fin]
    bordes.append(fin)
    n = min(len(x), sr)
    ventana = np.hanning(n)[:, None]
    potencia = np.zeros(len(bordes) - 1)
    saltos = math.ceil((len(x) - n) / (n // 2))
    for inicio in np.linspace(0, len(x) - n, saltos + 1, dtype=int):
        # Al completar con ceros hasta sr muestras la rejilla tiene paso 1 Hz.
        z = rfft(x[inicio : inicio + n] * ventana, n=sr, axis=0)
        espectro = (np.abs(z) ** 2).mean(axis=1)
        potencia += [espectro[a:b].sum() for a, b in itertools.pairwise(bordes)]
    potencia *= 2 / (sr * np.sum(ventana**2) * (saltos + 1))
    total = float(potencia.sum())
    if not math.isfinite(total) or total < 1e-12:
        raise ValueError("No hay señal medible en la banda audible del WAV.")
    return [
        {
            "rango_hz": [a, b],
            "energia_pct": round(100 * float(p) / total, 5),
            "rms_dbfs": round(10 * math.log10(max(float(p), 1e-24)), 3),
        }
        for a, b, p in zip(bordes, bordes[1:], potencia)
    ]


def auditar(archivo: Path) -> dict:
    """Medir el archivo en disco sin cambiarlo. Una lectura fallida impide su entrega."""
    ruta = Path(archivo)
    errores, avisos = [], []
    resultado = {
        "archivo": ruta.name,
        "correcto": False,
        "errores": errores,
        "avisos": avisos,
        "sha256": None,
        "frecuencia": None,
        "canales": None,
        "muestras": None,
        "lufs": None,
        "dbtp": None,
        "pico_dbfs": None,
        "clipping": None,
        "bandas": [],
    }
    try:
        # El servidor también arranca en instalaciones sin las dependencias de audio.
        import numpy as np

        from .control_club import _extremos_4x
        from .lectura_wav import leer_wav
        from .medidor import medir

        if not ruta.is_file() or ruta.is_symlink() or ruta.suffix.lower() != ".wav":
            raise ValueError("Se requiere un archivo WAV regular.")
        antes = ruta.stat()
        with ruta.open("rb") as f:
            resultado["sha256"] = hashlib.file_digest(f, "sha256").hexdigest()
        sr, x = leer_wav(ruta)
        if x.ndim == 1:
            x = x[:, None]
        if x.ndim != 2 or x.shape[1] not in (1, 2):
            raise ValueError("Se requiere WAV mono o estéreo.")
        resultado.update(frecuencia=int(sr), muestras=len(x), canales=int(x.shape[1]))
        if not 8000 <= sr <= 384000 or len(x) < math.ceil(0.4 * sr):
            raise ValueError("Se requieren 400 ms de audio como mínimo a 8–384 kHz.")
        if x.dtype.kind == "i":
            # En SciPy el PCM24 ocupa los 24 bits más significativos de int32.
            limites = np.iinfo(x.dtype)
            positivo = limites.max - (255 if x.dtype.itemsize == 4 else 0)
            saturadas = np.count_nonzero((x == limites.min) | (x >= positivo))
            x = x.astype("float32") / float(-limites.min)
        elif x.dtype.kind == "f":
            if not np.isfinite(x).all():
                raise ValueError("El WAV contiene muestras no finitas.")
            saturadas = np.count_nonzero(np.abs(x) >= 1)
        else:
            raise ValueError("Usa WAV PCM de 16, 24 o 32 bits o en coma flotante.")
        pico = float(np.max(np.abs(x)))
        if not pico:
            raise ValueError("El WAV está en silencio.")
        resultado.update(
            pico_dbfs=20 * math.log10(pico),
            muestras_al_limite=int(saturadas),
            clipping=bool(saturadas),
        )
        if saturadas:
            errores.append("Se detectaron muestras al límite o fuera de escala.")
        if pico > np.finfo("float32").max:
            raise ValueError("La amplitud excede la capacidad del medidor.")
        resultado["bandas"] = _bandas(x, sr)
        # Una segunda vía en silencio conserva la energía integrada de una fuente mono.
        audio = x if x.shape[1] == 2 else np.pad(x, ((0, 0), (0, 1)))
        niveles = medir(audio, sr)
        borde = _extremos_4x(audio, sr)
        if not all(math.isfinite(v) for v in (*niveles.values(), borde)):
            raise ValueError("La medición de pico o sonoridad no es finita.")
        resultado.update(niveles, pico_extremos_4x_db=borde)
        if niveles["dbtp"] > 0 or borde > 0:
            resultado["clipping"] = True
            errores.append("El pico real o la estimación de los extremos supera 0 dB.")
        elif max(niveles["dbtp"], borde, resultado["pico_dbfs"]) > -1:
            avisos.append("Queda menos de 1 dB de margen de pico.")
        despues = ruta.stat()
        if (antes.st_ino, antes.st_size, antes.st_mtime_ns) != (
            despues.st_ino,
            despues.st_size,
            despues.st_mtime_ns,
        ):
            errores.append("El WAV cambió durante la comprobación.")
    except (
        ImportError,
        OSError,
        EOFError,
        ValueError,
        subprocess.SubprocessError,
    ) as exc:
        errores.append(str(exc) or "No se pudo auditar el WAV.")
    resultado["correcto"] = not errores
    return resultado
