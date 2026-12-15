"""Experimento local con ITO-Master de Sony Research, solo para uso no comercial.
Se prepara una copia de inference.py. El repositorio original se conserva intacto.
"""

import argparse
import ast
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SOURCE = "5754a466eb406ec950d11a5799c5617410344737275cc3ccbd86db01183eef4b"
PESOS = {
    "mastering_effects_encoder.pt": "5b61b6fa0e5f02ef24597509abde21ea97fcc46758a89f746abfabca48b82758",
    "white_box_converter.pt": "e6174cd398d250c5908a289673f53ee3e90e19cc20cffb683f151b28ee6a3294",
}
HF_REVISION = "fd91575be2432523fd8da7ef8a1e1983b46a32f8"


def verificar(repo, sin_red):
    from huggingface_hub import hf_hub_download

    fuentes = {}
    for nombre, esperada in PESOS.items():
        local = hf_hub_download(
            repo_id="jhtonyKoo/ITO-Master",
            repo_type="space",
            filename="models/" + nombre,
            revision=HF_REVISION,
            local_files_only=sin_red,
        )
        with open(local, "rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != esperada:
                raise ValueError(f"Pesos no verificados en {nombre}.")
        fuentes[nombre] = local
    if (
        hashlib.sha256((repo / "fxnorm_feat.npy").read_bytes()).hexdigest()
        != "37d432620d81d544407615d2a1f3d92756e424b7107f661cb84ee0f9ff430007"
    ):
        raise ValueError("Estadísticas de normalización desconocidas.")
    return fuentes


CREDIT = """# Adaptación local de ITO-Master de Sony Research, Koo et al., ISMIR 2025.
# https://github.com/SonyResearch/ITO-Master/tree/f8e7b819eca252a17825dc6ea9a15ff21f49b70f
# CC BY-NC 4.0 · https://creativecommons.org/licenses/by-nc/4.0/
# Cambios: WAV float32, normalización opcional y parámetros del mínimo de pérdida, carga estricta, CLAP diferido y registro de pérdidas.
"""


def prepare(path):
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(raw).hexdigest() != SOURCE:
        raise ValueError(
            "Versión no reconocida de inference.py. Consulta la revisión de la guía."
        )
    src = raw.decode()
    if src.count("sf.write(") != 3:
        raise ValueError("Escrituras inesperadas.")
    s = []
    for line in src.splitlines():
        if line.strip().startswith("sf.write("):
            line = line.rstrip()[:-1] + ", subtype='FLOAT')"
        if 'add_argument("--loudness_norm_output"' in line:
            line = line.replace(
                'action="store_true"', "action=argparse.BooleanOptionalAction"
            )
        s.append(line)
        if "best_output_audio = all_results[" in line:
            s.extend(
                [
                    '        if args.model_type == "white_box":',
                    '            best_text = mastering_style_transfer.get_param_output_string(all_results[min_loss_step]["params"])',
                    '            with open(os.path.join(args.output_dir_path,"predicted_params_best.txt"),"w",encoding="utf-8") as file:',
                    '                file.write("Step " + str(min_loss_step + 1) + chr(10) + best_text)',
                ]
            )
    code = CREDIT + "\n".join(s) + "\n"
    # No resolver de nuevo en el hub los pesos ya verificados.
    a = code.index("        self.args.encoder_path = hf_hub_download(")
    b = code.index("        # Load models", a)
    code = (
        code[:a]
        + '        self.args.encoder_path = os.environ["ITO_ENCODER"]\n        self.args.model_path = os.environ["ITO_CONVERTER"]\n'
        + code[b:]
    )
    code = code.replace(
        "torch.load(ckpt_path, map_location=device)",
        "torch.load(ckpt_path, map_location=device, weights_only=True)",
    )
    code = code.replace(
        "model.load_state_dict(new_state_dict, strict=False)",
        "model.load_state_dict(new_state_dict, strict=True)\n    model.requires_grad_(False)",
    )
    code = code.replace(
        "        plt.figure(figsize=(10, 5))",
        '        import json\n        with open(os.path.join(args.output_dir_path,"perdidas.json"),"w") as registro:\n            json.dump({"paso_minimo":min_loss_step+1, "perdidas":losses},registro,allow_nan=False)\n        plt.figure(figsize=(10, 5))',
    )
    ast.parse(code)
    return code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path, help="Copia de SonyResearch/ITO-Master")
    parser.add_argument("mezcla", type=Path)
    parser.add_argument("referencia", type=Path)
    parser.add_argument("salida", type=Path, help="Carpeta que aún no exista")
    parser.add_argument("--dispositivo", choices=["cpu", "cuda"], default="cpu")
    parser.add_argument(
        "--pasos",
        type=int,
        default=5,
        help="0 aplica solo transferencia. Para optimizar, usa 2 o más.",
    )
    parser.add_argument(
        "--ejecutar",
        action="store_true",
        help="Ejecutar en el entorno de Sony. Sin esta opción solo se prepara la copia.",
    )
    parser.add_argument(
        "--normalizar",
        action="store_true",
        help="Activa la normalización original a -14 LUFS.",
    )
    parser.add_argument("--sin-red", action="store_true")
    a = parser.parse_args()
    if a.pasos < 0 or a.pasos == 1:
        parser.error("Elige 0 o al menos 2 pasos.")
    repo = a.repo.resolve(strict=True)
    for f in [
        a.mezcla,
        a.referencia,
        repo / "inference.py",
        repo / "fxnorm_feat.npy",
        repo / "ito_master/networks/configs.yaml",
    ]:
        if not f.is_file():
            parser.error("Falta el archivo " + str(f))
    out = a.salida.resolve()
    text = prepare(repo / "inference.py")
    out.mkdir(parents=True, exist_ok=False)
    copy = out / "inference_fl.py"
    copy.write_text(text, encoding="utf-8")
    args = [
        sys.executable,
        str(copy),
        "--input_path",
        str(a.mezcla.resolve()),
        "--reference_path",
        str(a.referencia.resolve()),
        "--output_dir_path",
        str(out),
        "--output_wav_name",
        "club",
        "--model_type",
        "white_box",
        "--inference_device",
        a.dispositivo,
        "--sample_rate",
        "44100",
    ]
    if not a.normalizar:
        args += ["--no-loudness_norm_output"]
    if a.pasos:
        args += [
            "--perform_ito",
            "--ito_reference_path",
            str(a.referencia.resolve()),
            "--num_steps",
            str(a.pasos),
            "--ito_objective",
            "AudioFeatureLoss",
            "--ito_save_freq",
            "0",
            "--learning_rate",
            "0.01",
        ]
    (out / "argumentos.json").write_text(
        json.dumps(args, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    if not a.ejecutar:
        print(
            "Solo preparación. No se han cargado pesos ni procesado audio. Para ejecutar, usa --ejecutar y otro destino nuevo."
        )
        return
    env = os.environ.copy()
    pesos = verificar(repo, a.sin_red)
    env.update(
        ITO_ENCODER=pesos["mastering_effects_encoder.pt"],
        ITO_CONVERTER=pesos["white_box_converter.pt"],
        MPLBACKEND="Agg",
    )
    (out / "pesos.json").write_text(
        json.dumps({"revision": HF_REVISION, "sha256": PESOS}), encoding="utf-8"
    )
    with tempfile.TemporaryDirectory(prefix="ito-fl-") as tmp:
        paquete = Path(tmp) / "ito_master"
        shutil.copytree(
            repo / "ito_master", paquete, ignore=shutil.ignore_patterns("__pycache__")
        )
        loss = paquete / "modules/loss.py"
        codigo = loss.read_text(encoding="utf-8")
        if "\nimport laion_clap\n" in codigo:
            codigo = codigo.replace("\nimport laion_clap\n", "\n").replace(
                "        self.model = laion_clap.CLAP_Module",
                "        import laion_clap\n        self.model = laion_clap.CLAP_Module",
            )
            loss.write_text(CREDIT + codigo, encoding="utf-8")
        env["PYTHONPATH"] = tmp
        subprocess.run(args, cwd=repo, env=env, check=True)
    import numpy as np
    import soundfile as sf

    for name in ["club_init.wav"] + (["club_ito_best.wav"] if a.pasos else []):
        x, sr = sf.read(out / name, always_2d=True)
        if (
            sr != 44100
            or sf.info(out / name).subtype != "FLOAT"
            or x.shape[1] != 2
            or not np.isfinite(x).all()
        ):
            raise ValueError("Revisar el archivo " + name)
        print(name, len(x), "muestras por canal. Pico lineal", np.abs(x).max())
        if np.abs(x).max() >= 1:
            print(
                "El pico llega a 0 dBFS o lo supera. Atenúa antes de escuchar y comprueba el pico real."
            )


if __name__ == "__main__":
    main()
