"""Medición independiente de sonoridad y pico real."""

import re
import subprocess


def medir(x, sr):
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-nostats",
        "-f",
        "f32le",
        "-ar",
        str(sr),
        "-ac",
        "2",
        "-i",
        "pipe:0",
        "-af",
        "ebur128=peak=true:framelog=verbose",
        "-f",
        "null",
        "-",
    ]
    run = subprocess.run(
        cmd,
        input=x.astype("<f4", copy=False).tobytes(),
        capture_output=True,
        check=True,
    )
    summ = run.stderr.decode(errors="replace").split("Summary:")[-1]
    result = {}
    for k, out in [("I", "lufs"), ("Peak", "dbtp"), ("LRA", "lra_lu")]:
        found = re.search(r"\b" + k + r":\s*([-0-9.]+)", summ)
        if not found:
            raise ValueError(
                "FFmpeg no pudo medir el audio. Comprueba el nivel y el filtro ebur128."
            )
        result[out] = float(found[1])
    return result
