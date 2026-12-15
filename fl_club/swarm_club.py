"""Una única entrega con comprobaciones independientes de música de club."""

import argparse
import hashlib
import json
import math
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from control_club import evaluar
from escucha_club import guardar_panel
from master_local import ejecutar as masterizar
from produccion import _exportar24, _huella, _perfil, producir
from swarm_dinamica import analizar as dinamica
from swarm_graves import analizar as graves
from swarm_referencia import analizar as espectro


def _sha(ruta):
    with ruta.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _fuentes(carpeta, perfil, bombo, bajo, referencia):
    conf = _perfil(perfil)
    if bombo == bajo or not {bombo, bajo}.issubset(conf["pistas"]):
        raise ValueError(
            "Indica dos nombres WAV distintos del perfil para bombo y bajo."
        )
    for clave in ("inicio_s", "duracion_s", "limite_db"):
        x = conf.get(clave)
        if type(x) not in (int, float) or not math.isfinite(x):
            raise ValueError(f"El perfil necesita un número válido en {clave}.")
    if conf["inicio_s"] < 0 or conf["duracion_s"] <= 0:
        raise ValueError("Revisa el inicio y la duración del tramo.")
    if conf.get("ancla") not in conf["pistas"]:
        raise ValueError("Selecciona como ancla una pista del perfil.")
    archivos = [carpeta / nombre for nombre in conf["pistas"]]
    if referencia:
        if referencia.suffix.lower() != ".wav":
            raise ValueError("La referencia debe ser WAV.")
        _huella(referencia)
        if any(f.exists() and f.samefile(referencia) for f in archivos):
            raise ValueError(
                "Usa una referencia independiente de las pistas de entrada."
            )
        archivos.append(referencia)
    archivos.append(perfil)
    return conf, archivos


def _paralelo(trabajos):
    with ThreadPoolExecutor(max_workers=3, thread_name_prefix="club") as pool:
        pendientes = {k: pool.submit(fn, *args) for k, (fn, args) in trabajos.items()}
        resultados = {}
        for nombre, futuro in pendientes.items():
            try:
                resultados[nombre] = futuro.result()
            except Exception as exc:
                raise RuntimeError(f"Fallo de análisis en {nombre}. {exc}") from exc
    return resultados


def _alternativa(lote, mezcla, partes, conf, nivel, medicion, corte_hz):
    """Prueba con el mismo premáster solo cuando la cresta sugiere escuchar menos limitación."""
    if medicion["peor_ataque_s"] is None or nivel["reduccion_max_db"] <= 1:
        return None
    nombre = "Master/Alternativa_24.wav"
    with tempfile.TemporaryDirectory(prefix="comparar-", dir=lote.parent) as tmp:
        carpeta = Path(tmp) / "master"
        datos = masterizar(
            mezcla,
            carpeta,
            nivel["objetivo_lufs"],
            corte_hz,
            True,
            max_reduccion_db=1.0,
        )
        _exportar24(carpeta / "Master_local.wav", lote / nombre)
    revision = evaluar(mezcla, lote / nombre, partes, list(conf["pistas"]), corte_hz)
    if not revision["correcto"]:
        raise ValueError(
            "La alternativa falló el control de audio. " + " ".join(revision["errores"])
        )
    medida = dinamica(mezcla, lote / nombre)
    return {
        "archivo": nombre,
        "control": revision,
        "reduccion_max_db": datos["reduccion_max_db"],
        "perdida_cresta_max_db": medida["metricas"]["perdida_cresta_max_db"],
        "avisos": revision["avisos"] + medida["avisos"],
    }


def ejecutar(
    pistas,
    perfil,
    destino,
    bombo,
    bajo,
    referencia=None,
    mantener=False,
    lufs=-12.0,
    corte_hz=120,
):
    """Publicar la carpeta solo después de comprobar entradas, audio, análisis e informe."""
    pistas, perfil, destino = map(Path, (pistas, perfil, destino))
    ref = Path(referencia) if referencia else None
    if os.path.lexists(destino):
        raise FileExistsError("El destino ya está ocupado. Elige una carpeta nueva.")
    version_perfil = _huella(perfil)
    conf, archivos = _fuentes(pistas, perfil, bombo, bajo, ref)
    huellas = [_huella(a) for a in archivos]
    if huellas[-1] != version_perfil:
        raise ValueError("El perfil cambió durante la lectura.")
    fuentes = {nombre: _sha(pistas / nombre) for nombre in conf["pistas"]}
    destino.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".swarm-", dir=destino.parent) as tmp:
        lote = Path(tmp) / "lote"
        base = producir(pistas, perfil, lote, mantener, lufs, corte_hz, adaptativo=True)
        rutas = dict(base["archivos"])
        master = lote / rutas["master"]
        mezcla = lote / rutas["mezcla"]
        partes = lote / rutas["pistas"]
        informe_master = json.loads(
            (lote / "Master/master.json").read_text(encoding="utf-8")
        )
        analisis = _paralelo(
            {
                "graves": (
                    graves,
                    (partes, bombo, bajo, conf["inicio_s"], conf["duracion_s"]),
                ),
                "dinamica": (dinamica, (mezcla, master)),
                "espectro": (espectro, (master, ref)),
            }
        )
        avisos = list(base["control"]["avisos"])
        sugerencias = []
        for resultado in analisis.values():
            avisos.extend(resultado["avisos"])
            sugerencias.extend(resultado["recomendaciones"])
        alternativa = _alternativa(
            lote,
            mezcla,
            partes,
            conf,
            informe_master,
            analisis["dinamica"]["metricas"],
            corte_hz,
        )
        if alternativa:
            rutas["alternativa"] = alternativa["archivo"]
            sugerencias.append(
                "Compara B y D en el mismo golpe. D limita la reducción a 1 dB y deja más espacio al ataque."
            )
            avisos.extend("Alternativa D · " + texto for texto in alternativa["avisos"])
        rutas.update(
            {
                "panel": "Escucha.html",
                "informe": "swarm.json",
                "integridad": "SHA256SUMS",
            }
        )
        sesion = {
            "version": "FL-Club 2.2",
            "estado": "REVISAR" if avisos else "SIN_AVISOS",
            "bombo": bombo,
            "bajo": bajo,
            "referencia": ref.name if ref else None,
            "inicio_s": conf["inicio_s"],
            "duracion_s": conf["duracion_s"],
            "control": base["control"],
            "ajustes_db": base["ajustes_db"],
            "ganancia_comun_db": base["ganancia_comun_db"],
            "balance": base["balance"],
            "masterizacion": informe_master,
            "archivos": rutas,
            "analisis": analisis,
            "alternativa": alternativa,
            "avisos": list(dict.fromkeys(avisos)),
            "recomendaciones": list(dict.fromkeys(sugerencias)),
            "sha256_pistas": fuentes,
            "sha256_referencia": _sha(ref) if ref else None,
        }
        if huellas != [_huella(a) for a in archivos]:
            raise ValueError(
                "Se modificó una entrada durante el proceso. Repite con las exportaciones finalizadas."
            )
        sesion["escucha"] = guardar_panel(lote, sesion)
        (lote / "swarm.json").write_text(
            json.dumps(sesion, ensure_ascii=False, indent=2, allow_nan=False),
            encoding="utf-8",
        )
        lineas = [
            f"{_sha(p)}  {p.relative_to(lote).as_posix()}\n"
            for p in sorted(lote.rglob("*"))
            if p.is_file()
        ]
        (lote / "SHA256SUMS").write_text("".join(lineas), encoding="utf-8")
        if os.path.lexists(destino):
            raise FileExistsError("El destino ya está ocupado.")
        lote.rename(destino)
    return sesion


def respuesta(sesion):
    """Respuesta compacta para el cliente. El informe íntegro va en swarm.json."""
    return {
        k: sesion[k]
        for k in (
            "version",
            "estado",
            "archivos",
            "control",
            "avisos",
            "recomendaciones",
            "escucha",
            "alternativa",
        )
    } | {
        "dinamica": {
            k: v
            for k, v in sesion["analisis"]["dinamica"]["metricas"].items()
            if k != "serie"
        },
        "bandas": [
            {k: b[k] for k in ("rango_hz", "delta_db")}
            | {"energia_pct": b["master"]["energia_pct"] if b["master"] else None}
            for b in sesion["analisis"]["espectro"]["metricas"]["bandas"]
        ],
        "analisis_completados": list(sesion["analisis"]),
        "graves": sesion["analisis"]["graves"]["metricas"],
        "reduccion_max_db": sesion["masterizacion"]["reduccion_max_db"],
        "ajustes_db": sesion["ajustes_db"],
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for nombre in ("pistas", "perfil", "destino"):
        p.add_argument(nombre, type=Path)
    p.add_argument("--bombo", required=True)
    p.add_argument("--bajo", required=True)
    p.add_argument("--referencia", type=Path)
    p.add_argument("--mantener", action="store_true")
    p.add_argument("--lufs", type=float, default=-12.0)
    p.add_argument("--corte", dest="corte_hz", type=int, default=120)
    resultado = ejecutar(**vars(p.parse_args()))
    print(json.dumps(respuesta(resultado), ensure_ascii=False, allow_nan=False))
