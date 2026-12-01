"""Orfeo: composition IR, MIDI, key estimation and the offline acceptance gate.

Full 192-bar renders take minutes; CI renders a proportionally scaled 8-bar
version through the same pipeline. The 192-bar arrangement itself is checked
structurally (no audio).
"""

from __future__ import annotations

import json
from pathlib import Path

import mido
import numpy as np
import pytest
import soundfile as sf
from scipy.signal import sawtooth

import mcp_server
from scripts import orfeo_entropic_matter as orfeo


def test_euclid_counts_and_rotation():
    for k, n in ((5, 16), (7, 16), (3, 7), (16, 16), (0, 16)):
        p = orfeo.euclid(k, n)
        assert len(p) == n and sum(p) == k
    p = orfeo.euclid(5, 16)
    gaps = np.diff([i for i, v in enumerate(p + p) if v])[:5]
    assert set(gaps) <= {3, 4}  # "as evenly as possible"
    assert sum(orfeo.euclid(5, 16, 2)) == 5 and orfeo.euclid(5, 16, 2) != p
    with pytest.raises(ValueError):
        orfeo.euclid(17, 16)


def test_192_bar_plan_is_exact():
    secs = orfeo.arrangement(192)
    assert [s.bars for s in secs] == [b for _, b, *_ in orfeo.ARRANGEMENT_192]
    assert sum(s.bars for s in secs) == 192 and secs[0].start_bar == 0
    spec = orfeo.PieceSpec()
    assert spec.bpm == 122 and spec.key == "D minor" and spec.meter == (4, 4)
    assert abs(192 * spec.seconds_per_bar - 377.7049) < 1e-3
    assert spec.total_samples == 18129836


def test_composition_is_valid_deterministic_and_in_d_minor():
    a, b = orfeo.compose(orfeo.PieceSpec()), orfeo.compose(orfeo.PieceSpec())
    assert orfeo.validate(a) == []
    assert a.to_json()["ir_sha256"] == b.to_json()["ir_sha256"]
    assert orfeo.compose(orfeo.PieceSpec(seed=7)).to_json()["ir_sha256"] != a.to_json()["ir_sha256"]
    pitched = [e.pitch % 12 for e in a.events if e.instrument not in ("kick", "perc5", "hats", "poly7")]
    assert set(pitched) <= orfeo.D_MINOR_PCS
    assert orfeo.key_from_chroma(orfeo.symbolic_chroma(a))[0][0] == "D minor"
    # polymeter: the 7-step cycle is not aligned to the bar
    poly_first_steps = {min(e.step for e in a.events if e.instrument == "poly7" and e.bar == bar)
                        for bar in range(0, 7)}
    assert len(poly_first_steps) > 1


def test_microtiming_is_correlated_not_white():
    stats = orfeo.microtiming_stats(orfeo.compose(orfeo.PieceSpec()))
    assert "kick" not in stats and "pad" not in stats  # grid-locked by design
    for name, s in stats.items():
        if s["lag1_autocorrelation"] is not None:
            assert s["lag1_autocorrelation"] > 0.3, name


def test_midi_export(tmp_path):
    comp = orfeo.compose(orfeo.PieceSpec())
    info = orfeo.export_midi(comp, tmp_path / "x.mid")
    mid = mido.MidiFile(tmp_path / "x.mid")
    metas = [m for m in mid.tracks[0] if m.is_meta]
    assert any(m.type == "set_tempo" and round(mido.tempo2bpm(m.tempo), 3) == 122.0 for m in metas)
    assert any(m.type == "key_signature" and m.key == "Dm" for m in metas)
    assert sum(m.type == "marker" for m in metas) == len(comp.sections) == info["markers"]
    assert len(mid.tracks) == 1 + len(orfeo.INSTRUMENTS)
    assert abs(mid.length - 192 * comp.spec.seconds_per_bar) < 0.5
    cc74 = [m for t in mid.tracks for m in t if m.type == "control_change" and m.control == 74]
    assert len(cc74) == 3 * 192


def _saw(midis, sr=48000, dur=2.0):
    t = np.arange(int(sr * dur)) / sr
    return sum(sawtooth(2 * np.pi * 440 * 2 ** ((m - 69) / 12) * t) for m in midis) / len(midis) * 0.3


@pytest.mark.parametrize("expected,chords", [
    ("D minor", [[50, 53, 57], [43, 46, 50], [45, 49, 52], [50, 53, 57]]),
    ("C major", [[48, 52, 55], [53, 57, 60], [55, 59, 62], [48, 52, 55]]),
    ("B minor", [[47, 50, 54], [52, 55, 59], [54, 58, 61], [47, 50, 54]]),
])
def test_audio_key_estimator_handles_overtone_rich_material(expected, chords):
    # Sawtooth chords plus a sawtooth bass: plain spectral chroma reads the
    # 5th harmonic as a major third; the estimator must not.
    x = np.concatenate([_saw(c) + _saw([c[0] - 12]) for c in chords])
    assert orfeo.key_from_chroma(orfeo.audio_chroma(x, 48000))[0][0] == expected


def test_offline_acceptance_gate_on_scaled_render(tmp_path):
    spec = orfeo.PieceSpec(bars=8)
    rep = orfeo.produce(tmp_path / "out", spec)
    c = rep["criteria"]
    for k in ("ir_valid", "key_symbolic", "stems_aligned", "loudness", "true_peak", "flp_compiled"):
        assert c[k]["status"] == "PASS_VERIFIED", (k, c[k])
    assert c["fl_native_render"]["status"] == "NOT_TESTED"  # never claimed offline
    canonical = {"PASS_VERIFIED", "FAIL", "BLOCKED", "UNSUPPORTED", "SIMULATED", "NOT_TESTED"}
    assert {v["status"] for v in c.values()} <= canonical
    assert c["limiting_not_excessive"]["status"] == "PASS_VERIFIED", c["limiting_not_excessive"]
    assert set(rep["master_peak_reduction_db"]) == {sec.name for sec in orfeo.arrangement(8)}
    assert abs(c["loudness"]["integrated_lufs"] - spec.target_lufs) <= spec.lufs_tolerance
    assert c["true_peak"]["true_peak_dbtp"] <= spec.true_peak_ceiling_dbtp
    stems = sorted((tmp_path / "out" / "stems").glob("*.wav"))
    assert len(stems) == len(orfeo.STEM_ORDER)
    for p in stems + [tmp_path / "out" / "entropic_matter_master.wav"]:
        info = sf.info(str(p))
        assert (info.samplerate, info.subtype, info.frames) == (48000, "PCM_24", spec.total_samples)
    assert "NOT FL Studio" in rep["render_kind"]
    assert (tmp_path / "out" / "loudness.svg").read_text().startswith("<svg")
    assert json.loads((tmp_path / "out" / "report.json").read_text())["ir_sha256"] == rep["ir_sha256"]


def test_mcp_tool_writes_only_inside_bounces(tmp_path):
    res = mcp_server.fl_orfeo_compose_entropic_matter(bars=8, render_audio=False)
    out = Path(res["output_dir"])
    assert out.is_relative_to(mcp_server.MUSIC_BOUNCES_DIR.resolve())
    assert res["criteria"]["ir_valid"] == "PASS_VERIFIED" and res["criteria"]["loudness"] == "NOT_TESTED"
    assert (out / "entropic_matter.mid").exists()
    blocked = mcp_server.fl_orfeo_compose_entropic_matter(bars=8, output_dir=str(tmp_path / "x"), render_audio=False)
    assert blocked["status"] == "BLOCKED"
    assert mcp_server.fl_orfeo_compose_entropic_matter(bars=3)["status"] == "FAIL"


def test_bus_clipper_is_transparent_below_the_knee_and_bounded_above():
    x = np.linspace(-3, 3, 10001)[:, None].repeat(2, axis=1)
    y = orfeo._bus_clip(x, -1.0)
    knee = 10 ** (-4.0 / 20)
    below = np.abs(x[:, 0]) <= knee
    assert np.array_equal(y[below], x[below])
    assert np.all(np.abs(y) < 10 ** (-1.0 / 20) * 1.25 + 1e-9)
    assert np.all(np.diff(y[:, 0]) >= 0)  # monotonic: no fold-over


def test_energy_envelope_shapes_the_arrangement():
    comp = orfeo.compose(orfeo.PieceSpec())
    env_db = 20 * np.log10(orfeo.energy_envelope(comp))
    spb = comp.spec.seconds_per_bar * comp.spec.sample_rate

    def mid(name):
        sec = next(x for x in comp.sections if x.name == name)
        return env_db[int((sec.start_bar + sec.bars / 2) * spb)]
    riser = next(x for x in comp.sections if x.name.startswith("Build II"))
    a, b = int((riser.start_bar + 0.5) * spb), int((riser.start_bar + riser.bars - 0.5) * spb)
    assert env_db[b] > env_db[a]  # a riser rises
    assert mid("False drop (silence)") < mid("Breakdown") and abs(mid("Drop")) < 1e-6
