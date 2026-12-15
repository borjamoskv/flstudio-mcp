"""Balance, máster y revisión técnica de una exportación de FL Studio."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np
from control_club import evaluar
from master_local import ejecutar as masterizar
from scipy.io import wavfile

TOOLS = Path(__file__).resolve().parent


def _sin_duplicados(pares):
    objeto = {}
    for clave, valor in pares:
        if clave in objeto:
            raise ValueError(f"El perfil contiene una clave repetida ({clave}).")
        objeto[clave] = valor
    return objeto


def _perfil(ruta):
    data = json.loads(
        ruta.read_text(encoding="utf-8-sig"), object_pairs_hook=_sin_duplicados
    )
    partes = data.get("pistas") if isinstance(data, dict) else None
    if not isinstance(partes, dict) or not partes:
        raise ValueError("El perfil debe incluir un diccionario de pistas.")
    for name in partes:
        if Path(name).name != name or Path(name).suffix.lower() != ".wav":
            raise ValueError("El perfil requiere nombres WAV sin subcarpetas.")
    return data


def _huella(ruta):
    if ruta.is_symlink() or not ruta.is_file():
        raise ValueError(f"Falta un archivo regular ({ruta.name}).")
    s = ruta.stat()
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns


def _exportar24(fuente, salida):
    """Cuantizar una sola vez con dither triangular reproducible, en bloques."""
    sr, datos = wavfile.read(fuente, mmap=True)
    escala = 2**23
    rng = np.random.default_rng(42)
    with wave.open(str(salida), "wb") as w:
        w.setparams((2, 3, sr, len(datos), "NONE", "not compressed"))
        for inicio in range(0, len(datos), 65536):
            x = datos[inicio : inicio + 65536].astype("float64")
            ruido = rng.random(x.shape) - rng.random(x.shape)
            q = np.rint(x * escala + ruido)
            if not np.isfinite(q).all() or q.min() < -escala or q.max() >= escala:
                raise ValueError(
                    "El máster no se puede convertir a 24 bits sin recorte."
                )
            pcm = q.astype("<i4").view("u1").reshape(-1, 4)
            w.writeframesraw(pcm[:, :3].tobytes())


def producir(
    pistas,
    perfil,
    destino,
    mantener=False,
    lufs=-12.0,
    corte_hz=120,
    *,
    adaptativo=False,
):
    """Preparar en una carpeta temporal y publicar tras verificar los WAV de disco."""
    pistas, perfil, destino = map(Path, (pistas, perfil, destino))
    if os.path.lexists(destino):
        raise FileExistsError("Elige otro destino. Se conserva la carpeta existente.")
    if not -24 <= lufs <= -7 or not (corte_hz == 0 or 30 <= corte_hz <= 180):
        raise ValueError("Usa de −24 a −7 LUFS y un corte de 0 o de 30 a 180 Hz.")
    if not shutil.which("ffmpeg"):
        raise RuntimeError("FFmpeg no está en la ruta del servidor MCP.")
    conf = _perfil(perfil)
    nombres = list(conf["pistas"])
    rutas = [pistas / nombre for nombre in nombres]
    inicio = [_huella(ruta) for ruta in rutas]
    if len({f[:2] for f in inicio}) != len(inicio):
        raise ValueError("Dos nombres de pista corresponden al mismo archivo.")
    extras = sorted(
        p.name
        for p in pistas.iterdir()
        if p.suffix.lower() == ".wav" and p.name not in nombres
    )
    destino.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".fl-club-", dir=destino.parent) as tmp:
        lote = Path(tmp) / "entrega"
        lote.mkdir()
        copia = lote / "perfil.json"
        copia.write_text(
            json.dumps(conf, ensure_ascii=False, indent=2, allow_nan=False),
            encoding="utf-8",
        )
        balance = lote / "Balance"
        master = lote / "Master"
        cmd = [
            sys.executable,
            str(TOOLS / "mezcla_fl.py"),
            str(pistas),
            str(copia),
            str(balance),
        ]
        if mantener:
            cmd.append("--mantener")
        res = subprocess.run(
            cmd, check=False, capture_output=True, text=True, errors="replace"
        )
        if res.returncode:
            raise ValueError(
                res.stderr.strip().splitlines()[-1]
                if res.stderr.strip()
                else "Fallo en el balance."
            )
        mezcla = json.loads(res.stdout)
        if inicio != [_huella(ruta) for ruta in rutas]:
            raise ValueError(
                "Los WAV cambiaron durante la mezcla. Espera al final de la exportación."
            )
        pre = balance / "Mezcla.wav"
        nivel = (
            masterizar(pre, master, lufs, corte_hz, adaptativo=True)
            if adaptativo
            else masterizar(pre, master, lufs, corte_hz)
        )
        entrega = master / "Master_24.wav"
        _exportar24(master / "Master_local.wav", entrega)
        control = evaluar(pre, entrega, balance / "Aportes", nombres, corte_hz)
        if not control["correcto"]:
            raise ValueError(
                "No se publicó la entrega. " + " ".join(control["errores"])
            )
        control["avisos"].extend(mezcla.get("avisos", []))
        if extras:
            control["avisos"].append(
                "WAV de entrada fuera del perfil y de la mezcla: " + ", ".join(extras)
            )
        if abs(control["master"]["lufs"] - lufs) > 0.5:
            control["avisos"].append(
                "El máster se aparta del objetivo de sonoridad para conservar el margen de pico."
            )
        for nombre, datos in mezcla["pistas"].items():
            if "aviso" in datos:
                control["avisos"].append(f"{nombre} — {datos['aviso']}")
        informe = {
            "version": "2.1" if adaptativo else "2.0",
            "balance": "conservar" if mantener else "RMS por reglas",
            "masterizacion": "DSP local, WAV PCM 24 bits con dither triangular",
            "objetivo_lufs": lufs,
            "reduccion_max_db": nivel["reduccion_max_db"],
            "ganancia_comun_db": mezcla["ajuste_comun_db"],
            "ajustes_db": {k: v["ajuste_db"] for k, v in mezcla["pistas"].items()},
            "archivos": {
                "pistas": "Balance/Aportes",
                "mezcla": "Balance/Mezcla.wav",
                "master": "Master/Master_24.wav",
                "master_float": "Master/Master_local.wav",
                "comparar": ["Master/A_mezcla.wav", "Master/B_master.wav"],
            },
            "control": control,
        }
        (lote / "informe.json").write_text(
            json.dumps(informe, ensure_ascii=False, indent=2, allow_nan=False),
            encoding="utf-8",
        )
        if os.path.lexists(destino):
            raise FileExistsError("El destino ya está ocupado.")
        lote.rename(destino)
    return informe


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    tareas = parser.add_subparsers(dest="tarea", required=True)
    produccion = tareas.add_parser("producir")
    for nombre in ("pistas", "perfil", "destino"):
        produccion.add_argument(nombre, type=Path)
    produccion.add_argument("--mantener", action="store_true")
    produccion.add_argument("--lufs", type=float, default=-12.0)
    revision = tareas.add_parser("control")
    for nombre in ("mezcla", "master", "aportes", "perfil"):
        revision.add_argument(nombre, type=Path)
    for sub in (produccion, revision):
        sub.add_argument("--corte", type=int, default=120)
    a = parser.parse_args()
    if a.tarea == "producir":
        out = producir(a.pistas, a.perfil, a.destino, a.mantener, a.lufs, a.corte)
    else:
        out = evaluar(
            a.mezcla, a.master, a.aportes, list(_perfil(a.perfil)["pistas"]), a.corte
        )
    print(json.dumps(out, ensure_ascii=False, allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
