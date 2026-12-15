"""PhraseLDM condicionado por longitud y PhraseVAE. Usa pesos oficiales safetensors.

Uso: python generar_phrase.py REPO SALIDA --bpm 126 --compases 48 --semilla 42
Adapta temporalmente dos líneas de la implementación de Ou y Wang (Apache-2.0).
El código y los archivos originales del repositorio se conservan.
"""

import argparse
import contextlib
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.request
from importlib.metadata import version
from pathlib import Path

REVISION = "6f4696ae3ee11d58d3ce45e338eabf3a47dd1450"
CODIGO = {
    "diffusion_prior.py": "c641a61861a8c6e1f7a07f3a2414040fab418e480a01cfa1f69a427cf18eeb51",
    "ldm_inference.py": "9af4a9a9d16af0999c752d8119e17857575de20bfefcb0a318d515385fbc960f",
    "phrase_vae.py": "4a8ab70d68302c2d48ba8817d04ed296c8db8517dc3829c25ae2b29b244c96a6",
    "vae_inference.py": "1789bd06b2b75ebd7ae57047704faebe136c36d3be51523c9b4ff5aa50e092ff",
}
MODELOS = {
    "phrase-vae": "1ff2701fd91f93cd8905598656775d47436a2abd",
    "phrase-ldm-lencond": "5ef0e473dfd37b65bcd3894a84f132bb80359912",
    "phrase-vae-tokenizer": "4c8a20b2998b8a32008b546e6afb1a9becd5810c",
}
ARCHIVOS = {
    "phrase-ldm-lencond/model.safetensors": "5a095e4a6b20f783f7e5061c42785162994a117e5d41d62d289531a3f2b2e822",
    "phrase-vae/model.safetensors": "c77888c80649a3ec756cb8d2ecf4d8b7a7c72bee09d646953a52f6b417bec2df",
    "phrase-vae-tokenizer/special_tokens_map.json": "c4aaf0e2527a536f058920464d8925e112fa0f06e68261f56772a4c0de74b4db",
    "phrase-vae-tokenizer/tokenizer.json": "b048be40dd123d9c44d65c5ad0164ba8b61980bf5922e4baa3fc5d29ceb83615",
    "phrase-vae-tokenizer/tokenizer_config.json": "adeb73618373167a57521de8a663bb2e1859fd571091cdbf4fe9bd7ddb915a71",
}


def sha(ruta):
    with ruta.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def verificar_pesos(carpeta, sin_red):
    for nombre, esperada in ARCHIVOS.items():
        local = carpeta / nombre
        if not local.exists() and not sin_red:
            repo, fichero = nombre.split("/")
            url = f"https://huggingface.co/LongshenOu/{repo}/resolve/{MODELOS[repo]}/{fichero}"
            local.parent.mkdir(exist_ok=True, parents=True)
            with tempfile.TemporaryDirectory(dir=local.parent) as tmp:
                parte = Path(tmp) / fichero
                with (
                    urllib.request.urlopen(url, timeout=120) as entrada,
                    parte.open("wb") as s,
                ):
                    shutil.copyfileobj(entrada, s)
                if sha(parte) != esperada:
                    raise ValueError(
                        f"Descarga diferente de la revisión probada en {nombre}."
                    )
                if not local.exists():
                    parte.rename(local)
        if not local.is_file():
            raise FileNotFoundError(f"Falta {nombre} en el directorio de modelos.")
        if sha(local) != esperada:
            raise ValueError(f"Huella no reconocida en {nombre}.")


def preparar_codigo(repo, temporal):
    modelos = temporal / "models"
    modelos.mkdir()
    (modelos / "__init__.py").touch()
    for nombre, revision in CODIGO.items():
        texto = (repo / "models" / nombre).read_text(encoding="utf-8")
        if hashlib.sha256(texto.encode("utf-8")).hexdigest() != revision:
            raise ValueError(
                f"Versión no reconocida de {nombre}. Usa la revisión {REVISION}."
            )
        if nombre == "vae_inference.py":
            texto = texto.replace(", S2SVAE, S2SVAE2, S2SVAE3", ", S2SVAE3")
        if nombre == "ldm_inference.py":
            texto = texto.replace(
                "n_bar=torch.tensor([n_bars] * n_sample).cuda()",
                "n_bar=torch.tensor([n_bars] * n_sample,device=next(self.parameters()).device)",
            )
        (modelos / nombre).write_text(texto, encoding="utf-8")


def generar(args, carpeta, out):
    import torch
    from mido import MidiFile
    from models.ldm_inference import PhraseLDM
    from models.vae_inference import PhraseVAE
    from remi_z import MultiTrack
    from safetensors.torch import load_model

    torch.set_num_threads(2)
    torch.manual_seed(args.semilla)
    if args.dispositivo == "cuda" and not torch.cuda.is_available():
        raise ValueError("No hay CUDA disponible. Usa --dispositivo cpu.")
    vae = PhraseVAE(tokenizer_repo_id=str(carpeta / "phrase-vae-tokenizer"))
    ldm = PhraseLDM(length_control=True, sec_control=False)
    for modelo, nombre in [(vae, "phrase-vae"), (ldm, "phrase-ldm-lencond")]:
        load_model(modelo, str(carpeta / nombre / "model.safetensors"), strict=True)
        modelo.float().to(args.dispositivo).eval()
    if args.pasos != ldm.diffusion_steps:
        ldm.noise_scheduler.set_timesteps(
            timesteps=torch.linspace(ldm.diffusion_steps - 1, 0, args.pasos)
            .round()
            .int()
            .tolist()
        )
    with torch.no_grad():
        decoded, latente = ldm.generate(
            n_sample=1, vae=vae, n_bars=args.compases, verbose=False
        )
    if not torch.isfinite(latente).all() or not decoded[0].strip():
        raise RuntimeError("La generación no produjo una secuencia válida.")
    texto = decoded[0]
    song = MultiTrack.from_remiz_str(texto, verbose=False)
    song.set_tempo(args.bpm)
    destino = out / "idea.mid"
    song.to_midi(str(destino), verbose=False)
    (out / "idea.remiz.txt").write_text(texto, encoding="utf-8")
    midi = MidiFile(destino)
    partes = []
    for track in midi.tracks:
        notas = [m for m in track if m.type == "note_on" and m.velocity]
        if notas:
            partes.append(
                {
                    "canal": notas[0].channel + 1,
                    "notas": len(notas),
                    "programas_base_0": [
                        m.program for m in track if m.type == "program_change"
                    ],
                    "altura_midi": [
                        min(m.note for m in notas),
                        max(m.note for m in notas),
                    ],
                }
            )
    if not partes:
        raise RuntimeError("El MIDI generado no contiene notas. Prueba otra semilla.")
    return {
        "modelo": "LongshenOu/phrase-ldm-lencond + LongshenOu/phrase-vae",
        "fuente": f"https://github.com/Sonata165/PhraseLDM_code/tree/{REVISION}",
        "revisiones_hf": MODELOS,
        "sha256_pesos": ARCHIVOS,
        "ajustes": "Se omiten importaciones de clases ausentes S2SVAE y S2SVAE2. Se coloca el tensor de longitud en el dispositivo del modelo.",
        "dispositivo": args.dispositivo,
        "semilla": args.semilla,
        "pasos": len(ldm.noise_scheduler.timesteps),
        "compases_objetivo": args.compases,
        "compases_remiz": len(song.bars),
        "bpm": args.bpm,
        "ppq": midi.ticks_per_beat,
        "duracion_midi_s": round(midi.length, 4),
        "pistas": partes,
        "notas": sum(p["notas"] for p in partes),
        "forma_latente": list(latente.shape),
        "sha256_latente": hashlib.sha256(latente.cpu().numpy().tobytes()).hexdigest(),
        "sha256_midi": sha(destino),
        "sha256_remiz": sha(out / "idea.remiz.txt"),
        "versiones": {
            k: version(k)
            for k in (
                "torch",
                "transformers",
                "diffusers",
                "remi-z",
                "mido",
                "safetensors",
            )
        },
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repo", type=Path)
    p.add_argument("salida", type=Path)
    p.add_argument("--bpm", type=int, default=126)
    p.add_argument("--semilla", type=int, default=42)
    p.add_argument("--compases", type=int, default=48)
    p.add_argument("--pasos", type=int, default=1000)
    p.add_argument("--dispositivo", choices=["cpu", "cuda"], default="cpu")
    p.add_argument("--pesos", type=Path, default=os.environ.get("CLUB_PHRASE_WEIGHTS"))
    p.add_argument(
        "--sin-red",
        action="store_true",
        help="Requiere los pesos completos en el directorio local.",
    )
    a = p.parse_args()
    if not (20 <= a.bpm <= 300 and 10 <= a.compases <= 128 and 2 <= a.pasos <= 1000):
        p.error("Usa 20–300 BPM, 10–128 compases y 2–1000 pasos.")
    if os.path.lexists(a.salida):
        p.error("Usa un destino nuevo, se conserva la carpeta existente.")
    directorio = (a.pesos or a.repo.resolve().parent / "weights").expanduser().resolve()
    for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ[k] = "2"
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    os.environ["HF_HUB_OFFLINE"] = "1"
    inicio = time.monotonic()
    a.salida.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(prefix=".phrase-", dir=a.salida.parent) as tmp:
        base = Path(tmp).resolve()
        preparar_codigo(a.repo, base)
        verificar_pesos(directorio, a.sin_red)
        sys.path.insert(0, str(base))
        out = base / "resultado"
        out.mkdir()
        with contextlib.redirect_stdout(sys.stderr):
            info = generar(a, directorio, out)
        info["tiempo_s"] = round(time.monotonic() - inicio, 3)
        (out / "inferencia.json").write_text(
            json.dumps(info, ensure_ascii=False, indent=2, allow_nan=False),
            encoding="utf-8",
        )
        if os.path.lexists(a.salida):
            raise FileExistsError("El destino ya está ocupado.")
        out.rename(a.salida)
    print(json.dumps(info, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
