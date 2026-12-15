"""Panel de escucha local. La preescucha contiene PCM de 16 bits, sin red."""

import base64
import json
import wave
from pathlib import Path

import numpy as np
from medidor import medir
from scipy.io import wavfile


def guardar_panel(lote, sesion):
    sr = sesion["control"]["frecuencia"]
    n = sesion["control"]["muestras_por_canal"]
    inicio = round(sesion["inicio_s"] * sr)
    fin = min(n, inicio + round(min(24, sesion["duracion_s"]) * sr))
    if fin - inicio < sr:
        inicio = max(0, min(inicio, n - sr))
        fin = min(inicio + sr, n)

    def leer(nombre):
        tasa, x = wavfile.read(lote / nombre, mmap=True)
        if tasa != sr or len(x) != n:
            raise ValueError("El panel requiere pistas sincronizadas.")
        return np.array(x[inicio:fin], dtype=np.float32)

    a, b = (leer(f) for f in sesion["archivos"]["comparar"])
    par = sum(leer(Path("Balance/Aportes") / sesion[k]) for k in ("bombo", "bajo"))
    # Leer PCM24 de la alternativa D por tramos, evitando cargar toda la canción.
    canales = [a, b, par]
    comparar = [0, 1]
    if sesion["alternativa"]:
        with wave.open(str(lote / sesion["alternativa"]["archivo"]), "rb") as wav:
            wav.setpos(inicio)
            raw = np.frombuffer(wav.readframes(fin - inicio), dtype="u1").reshape(-1, 3)
            q = raw[:, 2].view("i1").astype("float32") * 65536.0
            q += raw[:, 1].astype("float32") * 256.0 + raw[:, 0]
            canales.append(q.reshape(-1, 2) / 8388608.0)
            comparar.append(3)
    # Las copias largas ya están igualadas. Ajustar también el tramo aislado.
    niveles = []
    for i in comparar:
        if np.max(np.abs(canales[i])) < 1e-5:
            niveles = []
            break
        niveles.append(medir(canales[i], sr)["lufs"])
    if niveles and min(niveles) > -60:
        for i, nivel in zip(comparar, niveles):
            canales[i] *= 10 ** ((min(niveles) - nivel) / 20)
    else:
        niveles = []
    comun = min(1.0, 0.83 / max(1e-9, float(max(np.abs(s).max() for s in canales))))
    sonidos = [np.rint(x * (32768 * comun)).astype("<i2") for x in canales]
    normalizados = (
        [medir(sonidos[i].astype("float32") / 32768, sr)["lufs"] for i in comparar]
        if niveles
        else []
    )
    escucha = {
        "inicio_s": inicio / sr,
        "fin_s": fin / sr,
        "lufs_ab": normalizados[:2],
        "lufs_d": normalizados[2] if len(normalizados) > 2 else None,
        "bits": 16,
    }
    ondas = [np.max(np.abs(s), axis=1) for s in canales]
    altura = max(0.0001, float(max(np.max(onda) for onda in ondas)))
    datos = {
        "monitor": escucha,
        "alternativa": sesion["alternativa"],
        "tasa": sr,
        "control": sesion["control"],
        "graves": sesion["analisis"]["graves"]["metricas"],
        "dinamica": sesion["analisis"]["dinamica"]["metricas"],
        "bandas": sesion["analisis"]["espectro"]["metricas"]["bandas"],
        "avisos": sesion["avisos"],
        "recomendaciones": sesion["recomendaciones"],
        "pistas": sesion["ajustes_db"],
        "reduccion": sesion["masterizacion"]["reduccion_max_db"],
        "ondas": [
            [round(float(z.max()) / altura, 4) for z in np.array_split(onda, 450)]
            for onda in ondas
        ],
        "audio": [base64.b64encode(s.tobytes()).decode("ascii") for s in sonidos],
    }
    plantilla = Path(__file__).with_name("escucha.html").read_text(encoding="utf-8")
    payload = json.dumps(
        datos, allow_nan=False, ensure_ascii=True, separators=(",", ":")
    ).replace("<", "\\u003c")
    (lote / "Escucha.html").write_text(
        plantilla.replace("@@DATOS@@", payload), encoding="utf-8"
    )
    return escucha
