#!/usr/bin/env python3
"""Re-render an audio file with true-peak headroom (AGENTS.md acoustic gate).

Keeps sample rate, channel count and subtype; only attenuates (never
amplifies) so the 4x-oversampled true peak is <= --target-dbtp. Writes a new
file; pass --replace to swap it over the input atomically.

    python scripts/apply_true_peak_headroom.py samples/orbital_kick.wav --replace
"""

import argparse
import os
import sys
from pathlib import Path

import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from antigravity_truth import audit_audio  # noqa: E402
from scripts.audio_headroom import limit_true_peak  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input")
    ap.add_argument("--target-dbtp", type=float, default=-1.0)
    ap.add_argument("--replace", action="store_true", help="atomically replace the input after the audit passes")
    args = ap.parse_args(argv)

    src = Path(args.input)
    info = sf.info(str(src))
    data, sr = sf.read(str(src), dtype="float64", always_2d=True)
    out = limit_true_peak(data, target_dbtp=args.target_dbtp)
    tmp = src.with_name(f".{src.stem}.headroom{src.suffix}")
    # true-peak: already limited above (limit_true_peak).
    sf.write(str(tmp), out if info.channels > 1 else out[:, 0], sr, subtype=info.subtype, format=info.format)

    before, after = audit_audio(src), audit_audio(tmp)
    print(f"before: TP {before.get('true_peak_dbtp')} dBTP, peak {before.get('sample_peak_dbfs')} dBFS ({before['status']})")
    print(f"after:  TP {after.get('true_peak_dbtp')} dBTP, peak {after.get('sample_peak_dbfs')} dBFS ({after['status']})")
    if after["status"] != "PASS_VERIFIED":
        os.unlink(tmp)
        print(f"audit failed: {after.get('reason')}", file=sys.stderr)
        return 1
    if args.replace:
        os.replace(tmp, src)
        print(f"replaced {src}")
    else:
        print(f"written {tmp}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
