"""Verificaciones de señal, integración MIDI y ajustes del limitador."""

import json
import subprocess
import sys
from pathlib import Path

import master_local as master
import mido
import numpy as np
import pytest

SCRIPTS = Path(master.__file__).resolve().parent


@pytest.mark.parametrize("rate", [44100, 48000])
@pytest.mark.parametrize("freq", [60, 120, 240])
def test_mono(rate, freq):
    t = np.arange(rate * 3) / rate
    x = 0.06 * np.sin(t * np.pi * 2 * freq)
    stereo = np.repeat(x.astype("float32")[:, None], 2, axis=1)
    result = master.centralizar(stereo, rate, 120)
    assert np.array_equal(stereo, result)


@pytest.fixture
def midi_multicanal(tmp_path):
    source = tmp_path / "multicanal.mid"
    midi = mido.MidiFile(type=1, ticks_per_beat=480)
    conductor = midi.add_track()
    conductor.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(120)))
    conductor.append(mido.MetaMessage("time_signature", numerator=4, denominator=4))
    for canal, nota, cantidad in [(0, 60, 2), (1, 48, 4), (9, 36, 8)]:
        track = midi.add_track()
        for i in range(cantidad):
            track.append(
                mido.Message(
                    "note_on",
                    channel=canal,
                    note=nota,
                    velocity=100,
                    time=240 if i else 4 * 4 * 480,
                )
            )
            track.append(mido.Message("note_off", channel=canal, note=nota, time=240))
    midi.save(source)
    return source


def test_midi(tmp_path, midi_multicanal):
    subprocess.run(
        [
            sys.executable,
            str(SCRIPTS / "midi_fl.py"),
            str(midi_multicanal),
            str(tmp_path / "midi"),
            "--bpm",
            "128",
            "--semitonos",
            "2",
        ],
        check=True,
    )
    m = mido.MidiFile(tmp_path / "midi/Todo.mid")
    assert len(m.tracks) == 4
    stats = json.loads((tmp_path / "midi/midi.json").read_text(encoding="utf-8"))
    assert stats["bpm_original"] == 120 and stats["bpm"] == 128
    assert [a["notas"] for a in stats["pistas"]] == [2, 4, 8]
    assert [a["primer_compas"] for a in stats["pistas"]] == [5, 5, 5]
    assert m.tracks[0][1].tempo == mido.bpm2tempo(128)
    # La percusión del canal 10 conserva la afinación y las partes acaban juntas.
    fin = 4 * 4 * 480 + 8 * 480 - 240
    for i, nota in enumerate([62, 50, 36], start=1):
        parte = mido.MidiFile(tmp_path / f"midi/Parte_{i:02}.mid")
        assert parte.tracks == [m.tracks[0], m.tracks[i]]
        assert {e.note for e in parte.tracks[1] if hasattr(e, "note")} == {nota}
        assert all(sum(e.time for e in t) == fin for t in parte.tracks)


def test_gain(tmp_path):
    sr = 44100
    t = np.arange(sr) / sr
    x = (0.2 * np.sin(t * 2 * np.pi * 72)).astype("float32")
    master.wavfile.write(tmp_path / "a.wav", sr, x)
    master.wavfile.write(tmp_path / "b.wav", sr, x * 1.1)
    pf = tmp_path / "config.json"
    pf.write_text(
        json.dumps(
            {
                "pistas": {"a.wav": 0, "b.wav": -8},
                "ancla": "a.wav",
                "limite_db": 3,
                "inicio_s": 0,
                "duracion_s": 1,
            }
        )
    )
    subprocess.run(
        [
            sys.executable,
            str(SCRIPTS / "mezcla_fl.py"),
            str(tmp_path),
            str(pf),
            str(tmp_path / "out"),
        ],
        check=True,
    )
    d = json.loads((tmp_path / "out/mediciones.json").read_text(encoding="utf-8"))
    assert d["pistas"]["b.wav"]["ajuste_db"] == -3
    assert d["residuo_suma_pico_dbfs"] < -120


def test_peak():
    rng = np.random.default_rng(42)
    x = rng.uniform(-0.6, 0.6, (60000, 2)).astype("float32")
    y, data = master.preview(x, 44100)
    assert data["reduccion_max_db"] <= 2.01
    assert master.medir(y, 44100)["dbtp"] <= -1.0
