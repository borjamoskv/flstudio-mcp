"""Rechazar entregas parciales sin descartar metadatos de otros DAW."""

import struct
import warnings
from pathlib import Path

from scipy.io import wavfile


def leer_wav(ruta, *, mmap=False):
    """SciPy puede devolver solo el audio disponible si se corta la exportación."""
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "error",
            message=r"Reached EOF prematurely|Incomplete chunk ID",
            category=wavfile.WavFileWarning,
        )
        try:
            return wavfile.read(ruta, mmap=mmap)
        except (wavfile.WavFileWarning, struct.error, ValueError) as exc:
            if isinstance(exc, ValueError) and not str(exc).startswith(
                (
                    "Unexpected end of file",
                    "Incomplete chunk ID",
                    "mmap length is greater",
                )
            ):
                raise
            raise ValueError(
                f"WAV incompleto en {Path(ruta).name}. Espera a que termine la exportación y vuelve a probar."
            ) from exc
