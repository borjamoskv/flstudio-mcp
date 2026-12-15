"""Prepara MIDI de PhraseLDM en formato 1 conservando ticks y silencios."""

import argparse
import json
from pathlib import Path

import mido


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("midi", type=Path)
    parser.add_argument("salida", type=Path, help="Carpeta nueva")
    parser.add_argument("--bpm", type=float, required=True)
    parser.add_argument(
        "--semitonos", type=int, default=0, help="Solo instrumentos melódicos"
    )
    args = parser.parse_args()
    if not 30 <= args.bpm <= 300:
        parser.error("Tempo fuera de rango (30–300)")
    raw = mido.MidiFile(args.midi)
    if raw.type != 1 or raw.ticks_per_beat <= 0:
        parser.error("Preparado para MIDI tipo 1 en PPQ.")
    # Esta herramienta se limita deliberadamente a archivos como los de PhraseLDM.
    # No combinar dos instrumentos que usen el mismo canal.
    report = []
    seen = set()
    ticks = raw.ticks_per_beat
    end = 0
    tempos = []
    meters = []
    parts = []
    for tr in raw.tracks:
        pos = 0
        starts = []
        channels = set()
        programs = []
        track = mido.MidiTrack()
        last = 0
        for e in tr:
            pos += e.time
            if e.type == "set_tempo":
                tempos.append(e.tempo)
            if e.type == "time_signature":
                meters.append((e.numerator, e.denominator))
            if e.is_meta and e.type not in ("track_name", "instrument_name"):
                continue
            if hasattr(e, "channel"):
                channels.add(e.channel)
                if e.type == "program_change":
                    programs.append(e.program)
                if e.type == "note_on" and e.velocity > 0:
                    starts.append(pos)
                if hasattr(e, "note") and e.channel != 9:
                    pitch = e.note + args.semitonos
                    if not 0 <= pitch <= 127:
                        parser.error("La transposición excede el rango MIDI.")
                    e = e.copy(note=pitch)
            elif not e.is_meta:
                parser.error("El archivo incluye mensajes de sistema no compatibles.")
            track.append(e.copy(time=pos - last))
            last = pos
        end = max(pos, end)
        if not starts:
            if channels:
                parser.error(
                    "Pista de control independiente. Revisa antes de importar."
                )
            continue
        if len(channels) != 1 or seen.intersection(channels):
            parser.error("Se necesita un canal MIDI exclusivo por pista de notas.")
        seen.update(channels)
        ch = next(iter(channels))
        parts.append((track, last))
        report.append(
            {
                "nombre": tr.name,
                "canal": ch + 1,
                "programa_base_0": programs,
                "notas": len(starts),
                "primer_tick": starts[0],
                "primer_compas": 1 + starts[0] / (4 * ticks),
            }
        )
    if not parts or len(set(tempos)) > 1 or set(meters) - {(4, 4)}:
        parser.error("Se requiere MIDI con notas, 4/4 y tempo constante.")
    meta = mido.MidiTrack(
        [
            mido.MetaMessage("time_signature", numerator=4, denominator=4),
            mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(args.bpm)),
            mido.MetaMessage("end_of_track", time=end),
        ]
    )
    tracks = [meta]
    for part, last in parts:
        part.append(mido.MetaMessage("end_of_track", time=end - last))
        tracks.append(part)
    args.salida.mkdir(parents=True, exist_ok=False)
    for name, group in [("Todo", tracks)] + [
        (f"Parte_{i:02}", [meta, tr]) for i, tr in enumerate(tracks[1:], 1)
    ]:
        path = args.salida / (name + ".mid")
        mido.MidiFile(type=1, ticks_per_beat=ticks, tracks=group).save(path)
        check = mido.MidiFile(path)
        if any(sum(e.time for e in tr) != end for tr in check.tracks):
            raise RuntimeError("No se ha conservado la duración común.")
    info = {
        "bpm_original": round(mido.tempo2bpm(tempos[0] if tempos else 500000), 4),
        "bpm": args.bpm,
        "ppq": ticks,
        "ultimo_tick": end,
        "transposicion": args.semitonos,
        "pistas": report,
    }
    txt = json.dumps(info, ensure_ascii=False, indent=2)
    (args.salida / "midi.json").write_text(txt, encoding="utf-8")
    print(txt)


if __name__ == "__main__":
    main()
