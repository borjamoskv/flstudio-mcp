"""Entrada aislada para el orquestador. Los modelos usan un segundo entorno Python."""

import argparse
import json
import os
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destino", type=Path)
    parser.add_argument("--semilla", type=int, default=1731)
    parser.add_argument("--pasos", type=int, default=256)
    parser.add_argument("--lufs", type=float, default=-10.5)
    parser.add_argument("--midi", type=Path)
    parser.add_argument("--repo-phrase", type=Path)
    parser.add_argument("--python-phrase", type=Path)
    args = parser.parse_args()
    for nombre in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
        os.environ[nombre] = "1"
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from fl_club.nueve.orquesta import ejecutar

    datos = ejecutar(**vars(args))
    print(json.dumps(datos, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
