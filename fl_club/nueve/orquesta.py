"""Coordinación de nueve agentes por dependencias, con salidas verificadas en disco."""

import hashlib
import json
import os
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import (
    arreglo,
    auditoria,
    bajo,
    bombo,
    direccion,
    groove,
    master,
    melodia,
    mezcla,
    partitura,
)
from .base import PISTAS, guardar

ROLES = (
    "Dirección artística",
    "Composición",
    "Bombo",
    "Subgrave y bajo",
    "Groove y percusión",
    "Arreglo y transiciones",
    "Mezcla",
    "Mastering",
    "Auditoría acústica",
)


def _origen(carpeta, plan, pasos, midi, python_phrase, repo_phrase):
    ruta = carpeta / "idea.mid"
    if midi is not None:
        if midi.stat().st_size > 2_000_000 or midi.suffix.lower() not in {
            ".mid",
            ".midi",
        }:
            raise ValueError("Se requiere una idea MIDI de hasta 2 MB.")
        carpeta.mkdir()
        ruta.write_bytes(midi.read_bytes())
        return {
            "modo": "MIDI aportado",
            "sha256_midi": hashlib.sha256(ruta.read_bytes()).hexdigest(),
        }
    # Aislar torch y sus dependencias del intérprete del servidor MCP.
    proc = subprocess.run(
        [
            str(python_phrase),
            str(Path(__file__).resolve().parents[1] / "generar_phrase.py"),
            str(repo_phrase),
            str(carpeta),
            "--semilla",
            str(plan["seed"]),
            "--bpm",
            "126",
            "--compases",
            "48",
            "--pasos",
            str(pasos),
            "--dispositivo",
            "cpu",
            "--sin-red",
        ],
        capture_output=True,
        check=False,
    )
    if proc.returncode:
        raise ValueError(
            "Falló PhraseLDM. Revisa el entorno, el código y los pesos locales."
        )
    ficha = json.loads((carpeta / "inferencia.json").read_text(encoding="utf-8"))
    if hashlib.sha256(ruta.read_bytes()).hexdigest() != ficha["sha256_midi"]:
        raise ValueError("La idea MIDI cambió tras la inferencia.")
    return {"modo": "PhraseLDM y PhraseVAE", **ficha}


def _registrar(inicio, numero, trabajo, *args):
    antes = time.monotonic()
    datos = trabajo(*args)
    return {
        "id": numero,
        "agente": ROLES[numero - 1],
        "inicio_s": round(antes - inicio, 3),
        "duracion_s": round(time.monotonic() - antes, 3),
        "resultado": datos,
    }


def ejecutar(
    destino,
    semilla=1731,
    pasos=256,
    lufs=-10.5,
    *,
    midi=None,
    python_phrase=None,
    repo_phrase=None,
):
    """Generar la edición extendida de Contraluz y publicarla en una sola operación."""
    destino = Path(destino)
    inicio = time.monotonic()
    if os.path.lexists(destino):
        raise FileExistsError("El destino ya está ocupado.")
    if not 2 <= pasos <= 1000 or not -18 <= lufs <= -9:
        raise ValueError("Revisa el número de pasos y la sonoridad solicitada.")
    if midi is None and (python_phrase is None or repo_phrase is None):
        raise ValueError("Configura el motor de PhraseLDM o indica un MIDI de entrada.")
    plan = direccion.crear(semilla)
    mapa = arreglo.estructurar(plan)
    destino.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destino.parent, prefix=".nueve-") as tmp:
        crudos = Path(tmp) / "crudos"
        lote = Path(tmp) / "entrega"
        crudos.mkdir()
        lote.mkdir()
        guardar(lote / "Plan.json", plan)

        def componer():
            origen = _origen(
                lote / "Fuente", plan, pasos, midi, python_phrase, repo_phrase
            )
            musica = melodia.producir(plan, crudos, lote / "Fuente" / "idea.mid")
            if musica["midi_sha256"] != origen["sha256_midi"]:
                raise ValueError("El motivo no corresponde a la idea de entrada.")
            return {"fuente": origen, **musica}

        def producir_capas():
            with ThreadPoolExecutor(
                max_workers=4, thread_name_prefix="contraluz"
            ) as pool:
                tareas = {2: pool.submit(_registrar, inicio, 2, componer)}
                for numero, modulo in [
                    (3, bombo),
                    (1, direccion),
                    (5, groove),
                    (6, arreglo),
                ]:
                    tareas[numero] = pool.submit(
                        _registrar, inicio, numero, modulo.producir, plan, crudos
                    )
                # El bajo necesita los ataques de la toma elegida.
                tareas[3].result()
                tareas[4] = pool.submit(
                    _registrar, inicio, 4, bajo.producir, plan, crudos
                )
                return [tareas[n].result() for n in range(1, 7)]

        agentes = producir_capas()
        agentes[0]["resultado"]["direccion"] = plan["direccion"]
        agentes[5]["resultado"]["estructura"] = mapa
        notas = partitura.exportar(plan, crudos, lote)
        agentes.append(_registrar(inicio, 7, mezcla.producir, plan, crudos, lote))
        agentes.append(_registrar(inicio, 8, master.producir, plan, lote, lufs))
        agentes.append(_registrar(inicio, 9, auditoria.evaluar, plan, lote))
        auditor = agentes[-1]["resultado"]
        if not auditor["correcto"]:
            raise ValueError(
                "Falló la verificación de audio. " + " ".join(auditor["errores"])[:310]
            )
        guardar(lote / "Auditoria.json", auditor)
        revision = auditor["audios"]["Master_24.wav"]
        resumen = {
            "titulo": plan["direccion"]["titulo"],
            "estado": "VERIFICADO_CON_AVISOS" if auditor["avisos"] else "VERIFICADO",
            "bpm": plan["bpm"],
            "tono": plan["direccion"]["tonalidad"],
            "semilla": semilla,
            "compases": len(plan["bars"]),
            "duracion_s": round(plan["n"] / plan["sr"], 4),
            "frecuencia": plan["sr"],
            "pistas": len(PISTAS),
            "notas": notas["total"],
            "fuente": agentes[1]["resultado"]["fuente"]["modo"],
            "agentes": [a["agente"] for a in agentes],
            "lufs": revision["lufs"],
            "dbtp": revision["dbtp"],
            "sha256_master": revision["sha256"],
            "avisos": auditor["avisos"],
            "escucha_fisica": False,
            "archivos": {
                "pistas": "Pistas",
                "mezcla": "Mezcla.wav",
                "master": "Master_24.wav",
                "midi": "Contraluz.mid",
                "por_pista": "MIDI",
                "registro": "SWARM.json",
                "control": "Auditoria.json",
            },
            "tiempo_calculo_s": round(time.monotonic() - inicio, 3),
        }
        guardar(
            lote / "SWARM.json",
            {"resumen": resumen, "trabajos": agentes, "partitura": notas},
        )
        if os.path.lexists(destino):
            raise FileExistsError("El destino se ocupó durante la producción.")
        lote.rename(destino)
    return resumen
