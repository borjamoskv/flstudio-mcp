#!/usr/bin/env python3
"""
Orfeo — "Entropic Matter": deterministic composition, MIDI, reference render
and acoustic acceptance evidence.

Spec (defaults): 122 BPM, D minor, 4/4, 192 bars (377.7 s), 48 kHz / 24-bit,
master at -9 LUFS +/- 0.5 LU integrated and <= -1 dBTP true peak.

What this produces (all in one fresh output directory):
  ir.json                 the intermediate representation (tempo, sections,
                          instruments -> FL native plugin, every note event)
  entropic_matter.mid     type-1 MIDI: tempo, 4/4, D minor key signature,
                          section markers, one track per instrument, CC74
                          filter automation per bar
  stems/NN_<name>.wav     48 kHz / 24-bit stems, sample-identical length
  entropic_matter_master.wav   mastered reference render
  entropic_matter_stems.flp    FLP linking the stems (audio clips)
  loudness.svg            short-term loudness vs time, section markers
  report.json             metrics + acceptance criteria with canonical status

IMPORTANT: the audio here is an OFFLINE REFERENCE RENDER made with simple
numpy synthesis, not FL Studio's native synths. The IR names the FL plugin
for each part (FLEX / 3xOSC / Harmor / FPC); the production render happens
inside FL from the MIDI (acceptance gate P4). Nothing here claims otherwise.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

PITCH_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
# D natural minor + C# (harmonic minor leading tone for the V chord)
D_MINOR_PCS = {2, 4, 5, 7, 9, 10, 0, 1}
STEPS_PER_BAR = 16


# ─────────────────────────────────────────────────────────────────────
# Intermediate representation
# ─────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class PieceSpec:
    title: str = "Entropic Matter"
    bpm: float = 122.0
    key: str = "D minor"
    meter: tuple[int, int] = (4, 4)
    bars: int = 192
    sample_rate: int = 48000
    bit_depth: int = 24
    target_lufs: float = -9.0
    lufs_tolerance: float = 0.5
    true_peak_ceiling_dbtp: float = -1.0
    seed: int = 122

    @property
    def seconds_per_bar(self) -> float:
        return self.meter[0] * 60.0 / self.bpm

    @property
    def total_samples(self) -> int:
        return int(round(self.bars * self.seconds_per_bar * self.sample_rate))


@dataclass
class Section:
    name: str
    start_bar: int
    bars: int
    layers: list[str]
    cutoff_start_hz: float
    cutoff_end_hz: float
    energy_start_db: float = 0.0
    energy_end_db: float = 0.0


@dataclass
class Instrument:
    name: str
    fl_plugin: str          # FL Studio native generator to load for this part
    fl_patch_hint: str      # how to set it up natively (no third-party content)
    midi_channel: int
    rhythm: str             # human-readable rhythm rule
    timing_sigma_ms: float  # micro-timing spread (AR(1) process)


@dataclass
class NoteEvent:
    instrument: str
    bar: int
    step: float             # 16th-note grid position inside the bar (may be fractional: swing)
    offset_ms: float        # micro-timing deviation applied on top of the grid
    pitch: int
    velocity: int
    length_steps: float


@dataclass
class Composition:
    spec: PieceSpec
    sections: list[Section]
    instruments: list[Instrument]
    events: list[NoteEvent] = field(default_factory=list)
    automation: dict[str, list[float]] = field(default_factory=dict)  # per-bar cutoff Hz

    def to_json(self) -> dict[str, Any]:
        d = {
            "spec": asdict(self.spec),
            "derived": {"seconds_per_bar": self.spec.seconds_per_bar,
                        "duration_sec": round(self.spec.bars * self.spec.seconds_per_bar, 4),
                        "total_samples": self.spec.total_samples},
            "sections": [asdict(s) for s in self.sections],
            "instruments": [asdict(i) for i in self.instruments],
            "automation_cc74_cutoff_hz_per_bar": self.automation,
            "events": [asdict(e) for e in self.events],
        }
        d["ir_sha256"] = hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()
        return d


# ─────────────────────────────────────────────────────────────────────
# Rhythm, harmony, arrangement
# ─────────────────────────────────────────────────────────────────────
def euclid(k: int, n: int, rotate: int = 0) -> list[int]:
    """Euclidean rhythm E(k, n): k onsets spread as evenly as possible over n steps."""
    if not 0 <= k <= n or n <= 0:
        raise ValueError(f"invalid euclid({k}, {n})")
    pattern = [1 if (i * k) % n < k else 0 for i in range(n)]  # Bresenham form, onset at step 0
    rotate %= n
    return pattern[-rotate:] + pattern[:-rotate] if rotate else pattern


# Mix energy per section (dB at section start, dB at section end), applied as a
# smooth gain envelope before mastering, so the limiter cannot flatten the
# arrangement's macro-dynamics (drop vs breakdown).
SECTION_ENERGY_DB = {
    # Trims measured against the mastered result: sections without kick/bass are
    # not touched by the limiter, so they need positive trims to stay audible.
    "Intro (hypnotic)": (1.0, 3.0), "Build I": (-5.0, -2.0), "Groove A": (-1.5, -1.5),
    "False drop (silence)": (-9.0, -12.0), "Groove B": (-1.5, -1.0), "Breakdown": (3.5, 3.5),
    "Build II (riser)": (-3.0, 2.0), "Drop": (0.0, 0.0), "Outro (deconstruct)": (-2.0, -14.0),
}

# (name, bars at 192, layers, cutoff start, cutoff end)
ARRANGEMENT_192 = [
    ("Intro (hypnotic)", 16, ["perc5", "poly7", "pad"], 300, 900),
    ("Build I", 16, ["kick", "perc5", "poly7", "hats", "bass", "pad"], 900, 2000),
    ("Groove A", 32, ["kick", "perc5", "poly7", "hats", "bass", "pad", "arp"], 2000, 3500),
    ("False drop (silence)", 4, ["pad"], 3500, 400),
    ("Groove B", 32, ["kick", "perc5", "poly7", "hats", "bass", "arp"], 2500, 4500),
    ("Breakdown", 24, ["pad", "lead", "poly7"], 600, 1800),
    ("Build II (riser)", 12, ["perc5", "poly7", "hats", "bass", "pad", "arp"], 800, 8000),
    ("Drop", 32, ["kick", "perc5", "poly7", "hats", "bass", "pad", "arp", "lead"], 5000, 6000),
    ("Outro (deconstruct)", 24, ["kick", "poly7", "pad"], 3000, 300),
]

INSTRUMENTS = [
    Instrument("kick", "FPC", "FPC pad with an FL Sine/Kick sample; or 3xOSC sine with pitch envelope", 9, "four-on-the-floor", 0.0),
    Instrument("perc5", "FPC", "rim/clap kit piece", 9, "E(5,16) rotated 2", 5.0),
    Instrument("poly7", "3xOSC", "noise osc, short decay, band-passed in the channel", 9, "E(3,7) cycling across barlines (polymeter 7:16)", 6.0),
    Instrument("hats", "FPC", "closed hat", 9, "E(7,16) with 54% swing on off-16ths", 4.0),
    Instrument("bass", "FLEX", "FLEX Analog/Mono bass preset, filter on CC74", 1, "root on E(5,16), octave 2", 2.0),
    Instrument("pad", "Harmor", "Harmor warm pad (detuned saws), cutoff on CC74", 2, "sustained triads, one bar per chord", 0.0),
    Instrument("arp", "3xOSC", "square/saw pluck, short decay, cutoff on CC74", 3, "chord tones on E(7,16)", 3.0),
    Instrument("lead", "FLEX", "FLEX Lead preset", 4, "motif on beats, breakdown and drop only", 2.0),
]

# 8-bar cycle, one chord per bar, tonic-centred: i i VI iv i i iv V (D minor; V = A major).
_DM, _BB, _GM, _A = [50, 53, 57], [46, 50, 53], [43, 46, 50], [45, 49, 52]
PROGRESSION = [("Dm", _DM), ("Dm", _DM), ("Bb", _BB), ("Gm", _GM), ("Dm", _DM), ("Dm", _DM), ("Gm", _GM), ("A", _A)]
LEAD_MOTIF = [74, 69, 72, 74, 69, 65, 69, 62]  # D5 A4 C5 D5 A4 F4 A4 D4: gravitates to D and A


def arrangement(bars: int) -> list[Section]:
    """The 192-bar plan, scaled proportionally (>=1 bar each) for shorter test renders."""
    total = sum(b for _, b, *_ in ARRANGEMENT_192)
    lengths = [max(1, round(b * bars / total)) for _, b, *_ in ARRANGEMENT_192]
    while sum(lengths) > bars:
        lengths[lengths.index(max(lengths))] -= 1
    while sum(lengths) < bars:
        lengths[lengths.index(max(lengths))] += 1
    out, start = [], 0
    for (name, _, layers, c0, c1), n in zip(ARRANGEMENT_192, lengths):
        if n > 0:
            e0, e1 = SECTION_ENERGY_DB[name]
            out.append(Section(name, start, n, list(layers), float(c0), float(c1), e0, e1))
            start += n
    return out


def _ar1(rng: np.random.Generator, n: int, sigma: float, rho: float = 0.6) -> np.ndarray:
    """Correlated micro-timing (participatory discrepancies): AR(1) with stationary std = sigma."""
    out = np.zeros(n)
    if sigma <= 0 or n == 0:
        return out
    z = rng.standard_normal(n) * sigma * math.sqrt(1 - rho * rho)
    out[0] = rng.standard_normal() * sigma
    for i in range(1, n):
        out[i] = rho * out[i - 1] + z[i]
    return np.clip(out, -3 * sigma, 3 * sigma)


def compose(spec: PieceSpec | None = None) -> Composition:
    spec = spec or PieceSpec()
    if spec.meter != (4, 4):
        raise ValueError("only 4/4 is implemented")
    rng = np.random.default_rng(spec.seed)
    sections = arrangement(spec.bars)
    comp = Composition(spec, sections, list(INSTRUMENTS))
    by_name = {i.name: i for i in INSTRUMENTS}
    layer_at = {}
    for s in sections:
        for b in range(s.start_bar, s.start_bar + s.bars):
            layer_at[b] = (s, set(s.layers))

    raw: list[NoteEvent] = []
    e5, e7 = euclid(5, 16, 2), euclid(7, 16)
    poly7 = euclid(3, 7)
    for bar in range(spec.bars):
        sec, layers = layer_at[bar]
        chord_name, chord = PROGRESSION[bar % len(PROGRESSION)]
        phrase_pos = bar - sec.start_bar
        silent_bar = sec.name.startswith("False drop") and phrase_pos == sec.bars - 1  # dramatic silence
        if silent_bar:
            continue
        if "kick" in layers:
            for beat in range(4):
                raw.append(NoteEvent("kick", bar, beat * 4, 0.0, 36, 118, 2))
        if "perc5" in layers:
            raw += [NoteEvent("perc5", bar, s, 0.0, 39, 96 if s % 4 else 108, 1) for s in range(16) if e5[s]]
        if "hats" in layers:
            for s in range(16):
                if e7[s]:
                    swing = 0.08 if s % 2 else 0.0  # 54% swing: off-16ths pushed 0.08 of a step
                    raw.append(NoteEvent("hats", bar, s + swing, 0.0, 42, 84 if s % 4 else 100, 0.5))
        if "poly7" in layers:
            # 7-step cycle running continuously across bars: true polymeter against the 16-step bar
            for s in range(16):
                if poly7[(bar * 16 + s) % 7]:
                    raw.append(NoteEvent("poly7", bar, s, 0.0, 37, 90, 0.5))
        if "bass" in layers:
            root = chord[0] - 12
            raw += [NoteEvent("bass", bar, s, 0.0, root + (12 if s == 14 else 0), 104, 1.5) for s in range(16) if e5[s]]
        if "pad" in layers:
            raw += [NoteEvent("pad", bar, 0, 0.0, p + 12, 72, 16) for p in chord]
        if "arp" in layers:
            tones = [p + 24 for p in chord] + [chord[0] + 36]
            idx = 0
            for s in range(16):
                if e7[s]:
                    raw.append(NoteEvent("arp", bar, s, 0.0, tones[idx % len(tones)], 88, 1))
                    idx += 1
        if "lead" in layers:
            for beat in range(4):
                if (bar + beat) % 3 != 2:  # leave space: phrasing
                    raw.append(NoteEvent("lead", bar, beat * 4, 0.0, LEAD_MOTIF[(bar * 4 + beat) % 8], 96, 3))

    # Micro-timing per instrument (AR(1), seeded). Kick stays on the grid as the anchor.
    for name in by_name:
        idxs = [i for i, e in enumerate(raw) if e.instrument == name]
        dev = _ar1(rng, len(idxs), by_name[name].timing_sigma_ms)
        vel_jitter = rng.integers(-6, 7, len(idxs)) if by_name[name].timing_sigma_ms > 0 else np.zeros(len(idxs), int)
        for k, i in enumerate(idxs):
            raw[i].offset_ms = round(float(dev[k]), 3)
            raw[i].velocity = int(np.clip(raw[i].velocity + vel_jitter[k], 1, 127))
    comp.events = raw

    # Per-bar filter automation (CC74), linear ramp per section
    cut = []
    for s in sections:
        for j in range(s.bars):
            f = s.cutoff_start_hz * (s.cutoff_end_hz / s.cutoff_start_hz) ** (j / max(1, s.bars - 1))
            cut.append(round(f, 2))
    comp.automation = {"pad": cut, "arp": cut, "bass": [min(c, 1200.0) for c in cut]}
    return comp


def validate(comp: Composition) -> list[str]:
    """Structural checks on the IR; returns a list of problems (empty == valid)."""
    s = comp.spec
    problems = []
    if sum(x.bars for x in comp.sections) != s.bars:
        problems.append("sections do not cover the piece exactly")
    starts = [x.start_bar for x in comp.sections]
    if starts != sorted(starts) or (starts and starts[0] != 0):
        problems.append("sections out of order")
    for e in comp.events:
        if not 0 <= e.bar < s.bars or not 0 <= e.step < STEPS_PER_BAR:
            problems.append(f"event outside the grid: {e}")
            break
        if e.instrument not in ("kick", "perc5", "hats", "poly7") and e.pitch % 12 not in D_MINOR_PCS:
            problems.append(f"{e.instrument} pitch {e.pitch} outside D minor")
            break
    for name, curve in comp.automation.items():
        if len(curve) != s.bars:
            problems.append(f"automation {name} has {len(curve)} points for {s.bars} bars")
    return problems


# ─────────────────────────────────────────────────────────────────────
# MIDI export
# ─────────────────────────────────────────────────────────────────────
def export_midi(comp: Composition, path: Path, ppq: int = 960) -> dict[str, Any]:
    import mido

    s = comp.spec
    ticks_per_step = ppq // 4
    ms_to_ticks = ppq * s.bpm / 60000.0
    mid = mido.MidiFile(type=1, ticks_per_beat=ppq)
    meta = mido.MidiTrack()
    mid.tracks.append(meta)
    meta.append(mido.MetaMessage("track_name", name=s.title, time=0))
    meta.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(s.bpm), time=0))
    meta.append(mido.MetaMessage("time_signature", numerator=4, denominator=4, time=0))
    meta.append(mido.MetaMessage("key_signature", key="Dm", time=0))
    last = 0
    for sec in comp.sections:
        t = sec.start_bar * 16 * ticks_per_step
        meta.append(mido.MetaMessage("marker", text=sec.name, time=t - last))
        last = t
    meta.append(mido.MetaMessage("end_of_track", time=s.bars * 16 * ticks_per_step - last))

    counts = {}
    for inst in comp.instruments:
        evs = []
        for e in (x for x in comp.events if x.instrument == inst.name):
            on = int(round((e.bar * 16 + e.step) * ticks_per_step + e.offset_ms * ms_to_ticks))
            on = max(0, on)
            off = on + max(1, int(round(e.length_steps * ticks_per_step)))
            evs.append((on, 1, mido.Message("note_on", channel=inst.midi_channel, note=e.pitch, velocity=e.velocity)))
            evs.append((off, 0, mido.Message("note_off", channel=inst.midi_channel, note=e.pitch, velocity=0)))
        curve = comp.automation.get(inst.name)
        if curve:
            for bar, hz in enumerate(curve):
                val = int(np.clip(round(127 * math.log(hz / 100.0) / math.log(12000 / 100.0)), 0, 127))
                evs.append((bar * 16 * ticks_per_step, 0,
                            mido.Message("control_change", channel=inst.midi_channel, control=74, value=val)))
        evs.sort(key=lambda x: (x[0], x[1]))
        tr = mido.MidiTrack()
        tr.append(mido.MetaMessage("track_name", name=f"{inst.name} -> {inst.fl_plugin}", time=0))
        t_prev = 0
        for t, _, msg in evs:
            tr.append(msg.copy(time=t - t_prev))
            t_prev = t
        mid.tracks.append(tr)
        counts[inst.name] = sum(1 for x in evs if x[2].type == "note_on")
    mid.save(str(path))
    return {"file": str(path), "ppq": ppq, "tracks": len(mid.tracks), "notes_per_instrument": counts,
            "markers": len(comp.sections)}


# ─────────────────────────────────────────────────────────────────────
# Reference render (numpy synthesis; NOT FL Studio's engines)
# ─────────────────────────────────────────────────────────────────────
STEM_ORDER = ["kick", "perc5", "poly7", "hats", "bass", "pad", "arp", "lead"]
STEM_GAIN_DB = {"kick": -4, "perc5": -14, "poly7": -16, "hats": -18, "bass": -8, "pad": -16, "arp": -17, "lead": -15}


def _midi_hz(p: float) -> float:
    return 440.0 * 2 ** ((p - 69) / 12.0)


def _voice(name: str, pitch: int, vel: int, n: int, sr: int, rng: np.random.Generator) -> np.ndarray:
    t = np.arange(n) / sr
    a = vel / 127.0
    if name == "kick":
        f = 45 + 105 * np.exp(-t * 38)
        k = np.sin(2 * np.pi * np.cumsum(f) / sr) * np.exp(-t * 7)
        return a * np.tanh(3.0 * k) / np.tanh(3.0)  # soft clip: lowers the kick's peak-to-loudness ratio
    if name in ("perc5", "poly7", "hats"):
        noise = rng.standard_normal(n)
        decay = {"perc5": 30, "poly7": 45, "hats": 90}[name]
        tone = np.sin(2 * np.pi * {"perc5": 900, "poly7": 1700, "hats": 7000}[name] * t)
        return a * (0.6 * noise + 0.4 * tone) * np.exp(-t * decay)
    f = _midi_hz(pitch)
    if name == "bass":
        x = sum(np.sin(2 * np.pi * f * h * t) / h for h in range(1, 7))
        return a * 0.6 * x * np.exp(-t * 3.5)
    if name == "pad":
        x = sum(np.sin(2 * np.pi * f * d * h * t) / h for d in (0.997, 1.0, 1.003) for h in range(1, 6))
        env = np.minimum(1.0, t / 0.6) * np.minimum(1.0, (t[-1] - t + 1e-9) / 0.8)
        return a * 0.12 * x * env
    if name == "arp":
        x = sum(np.sin(2 * np.pi * f * h * t) / h for h in (1, 3, 5, 7))
        return a * 0.5 * x * np.exp(-t * 9)
    x = np.sin(2 * np.pi * f * t) + 0.3 * np.sin(2 * np.pi * 2 * f * t)
    vib = 1 + 0.002 * np.sin(2 * np.pi * 5.5 * t)
    return a * 0.5 * x * vib * np.minimum(1.0, t / 0.02) * np.exp(-t * 1.2)


def _lowpass_by_bar(x: np.ndarray, curve: list[float], spec: PieceSpec) -> np.ndarray:
    from scipy.signal import butter, sosfilt

    out = np.empty_like(x)
    spb = spec.seconds_per_bar * spec.sample_rate
    zi = None
    for bar, hz in enumerate(curve):
        a, b = int(round(bar * spb)), int(round((bar + 1) * spb))
        sos = butter(2, min(hz, spec.sample_rate * 0.45), btype="low", fs=spec.sample_rate, output="sos")
        if zi is None:
            zi = np.zeros((sos.shape[0], 2))
        out[a:b], zi = sosfilt(sos, x[a:b], zi=zi)
    return out


def energy_envelope(comp: Composition) -> np.ndarray:
    """Per-sample linear gain from the sections' energy ramps (dB, linear in dB per section)."""
    s = comp.spec
    env = np.empty(s.total_samples)
    spb = s.seconds_per_bar * s.sample_rate
    for sec in comp.sections:
        a, b = int(round(sec.start_bar * spb)), int(round((sec.start_bar + sec.bars) * spb))
        b = min(b, s.total_samples)
        env[a:b] = np.linspace(sec.energy_start_db, sec.energy_end_db, b - a, endpoint=False)
    # 50 ms crossfade between sections (no gain steps)
    from scipy.ndimage import uniform_filter1d
    env = uniform_filter1d(env, size=int(0.05 * s.sample_rate), mode="nearest")
    return 10 ** (env / 20)


def render_stems(comp: Composition) -> dict[str, np.ndarray]:
    s = comp.spec
    sr, n_total = s.sample_rate, s.total_samples
    rng = np.random.default_rng(s.seed + 1)
    step_sec = s.seconds_per_bar / 16
    stems = {name: np.zeros(n_total) for name in STEM_ORDER}
    for e in comp.events:
        start = int(round(((e.bar * 16 + e.step) * step_sec + e.offset_ms / 1000.0) * sr))
        start = max(0, start)
        length = int((e.length_steps * step_sec + (0.25 if e.instrument in ("kick", "bass") else 0.1)) * sr)
        length = max(1, min(length, n_total - start))
        if length <= 1:
            continue
        stems[e.instrument][start:start + length] += _voice(e.instrument, e.pitch, e.velocity, length, sr, rng)
    for name, curve in comp.automation.items():
        stems[name] = _lowpass_by_bar(stems[name], curve, s)
    env = energy_envelope(comp)
    pans = {"perc5": -0.35, "poly7": 0.35, "hats": 0.2, "arp": -0.15}
    for name in list(stems):
        mono = stems.pop(name)
        mono *= 10 ** (STEM_GAIN_DB[name] / 20)
        mono *= env  # in place: the full-length mono buffers dominate memory
        theta = (pans.get(name, 0.0) + 1) * math.pi / 4  # constant-power pan; centre = equal L/R
        lr = np.empty((n_total, 2), dtype=np.float32)
        lr[:, 0] = mono * (math.cos(theta) * math.sqrt(2))
        lr[:, 1] = mono * (math.sin(theta) * math.sqrt(2))
        del mono
        stems[name] = lr
    return stems


# ─────────────────────────────────────────────────────────────────────
# Mastering to the acoustic targets
# ─────────────────────────────────────────────────────────────────────
def _tp_limiter(x: np.ndarray, sr: int, ceiling_db: float, oversample: int = 4, gains: list | None = None) -> np.ndarray:
    """Look-ahead brickwall limiter with inter-sample (true-peak) detection."""
    from scipy.ndimage import minimum_filter1d, uniform_filter1d
    from scipy.signal import resample_poly

    lim = 10 ** (ceiling_db / 20) * 0.995
    # Oversampled peak per output sample, computed in overlapping blocks to bound memory.
    peak = np.abs(x).max(axis=1).astype(np.float64)
    block, guard = 10 * sr, 256
    for a in range(0, len(x), block):
        lo, hi = max(0, a - guard), min(len(x), a + block + guard)
        up = np.abs(resample_poly(x[lo:hi].astype(np.float64), oversample, 1, axis=0)).max(axis=1)
        seg = up[: (hi - lo) * oversample].reshape(hi - lo, oversample).max(axis=1)
        b = min(len(x), a + block)
        np.maximum(peak[a:b], seg[a - lo: b - lo], out=peak[a:b])
    need = np.minimum(1.0, lim / np.maximum(peak, 1e-12))
    la = max(1, int(0.0015 * sr))       # 1.5 ms look-ahead
    rel = max(1, int(0.060 * sr))       # 60 ms release smoothing
    g = minimum_filter1d(need, size=2 * la + 1, mode="nearest")
    g = minimum_filter1d(g, size=rel, origin=-(rel // 2) + 1 if rel > 1 else 0, mode="nearest")
    g = uniform_filter1d(g, size=la, mode="nearest")
    g = np.minimum(g, minimum_filter1d(need, size=2 * la + 1, mode="nearest"))
    if gains is not None:
        gains.append(g.astype(np.float32))
    return (x * g[:, None].astype(x.dtype)).astype(x.dtype, copy=False)


def _bus_clip(x: np.ndarray, ceiling_db: float, knee_db: float = 3.0) -> np.ndarray:
    """Soft clipper before the limiter: linear below (ceiling - knee), tanh-rounded above.

    Takes the shortest peaks (kick transients) so the look-ahead limiter does
    not have to pull whole bars down; the limiter still guarantees true peak.
    """
    t = 10 ** ((ceiling_db - knee_db) / 20)
    span = 10 ** (ceiling_db / 20) * 1.25 - t
    a = np.abs(x)
    over = a > t
    y = x.copy()
    y[over] = np.sign(x[over]) * (t + span * np.tanh((a[over] - t) / span))
    return y


def master(mix: np.ndarray, spec: PieceSpec) -> tuple[np.ndarray, dict[str, Any]]:
    import pyloudnorm as pyln

    from scripts.audio_headroom import true_peak

    meter = pyln.Meter(spec.sample_rate)
    pre = float(meter.integrated_loudness(mix))
    gain_db = spec.target_lufs - pre
    out, lufs, history = mix, pre, []
    gains: list = []
    for _ in range(16):
        gains.clear()
        out = _tp_limiter(_bus_clip(mix * 10 ** (gain_db / 20), spec.true_peak_ceiling_dbtp),
                          spec.sample_rate, spec.true_peak_ceiling_dbtp, gains=gains)
        lufs = float(meter.integrated_loudness(out))
        history.append({"gain_db": round(gain_db, 3), "lufs": round(lufs, 3)})
        if abs(lufs - spec.target_lufs) <= 0.1:
            break
        gain_db += 1.5 * (spec.target_lufs - lufs)  # limiting eats part of each step
    tp = true_peak(out)
    ceiling = 10 ** (spec.true_peak_ceiling_dbtp / 20)
    if tp > ceiling:  # last-resort static trim; recorded, never hidden
        out = out * (ceiling / tp)
        lufs = float(meter.integrated_loudness(out))
        history.append({"static_trim_db": round(20 * math.log10(ceiling / tp), 3), "lufs": round(lufs, 3)})
    # Total peak reduction of the whole stage (clipper + limiter + any trim), measured
    # on 10 ms peak envelopes of the gained input vs the output -- not just the limiter.
    from scipy.ndimage import maximum_filter1d
    w = max(1, int(0.010 * spec.sample_rate))
    pre_env = maximum_filter1d(np.abs(mix * 10 ** (gain_db / 20)).max(axis=1), size=w)
    post_env = maximum_filter1d(np.abs(out).max(axis=1), size=w)
    audible = pre_env > 10 ** (-60 / 20)
    gr_db = np.where(audible, 20 * np.log10(np.maximum(pre_env, 1e-9) / np.maximum(post_env, 1e-9)), 0.0)
    gr_db = np.maximum(gr_db, 0.0).astype(np.float32)
    return out, {"pre_master_lufs": round(pre, 2), "iterations": history, "_gain_reduction_db": gr_db}


def short_term_loudness(x: np.ndarray, sr: int, win_s: float = 3.0, hop_s: float = 1.0) -> list[float]:
    import pyloudnorm as pyln

    meter = pyln.Meter(sr, block_size=0.4)
    w, h = int(win_s * sr), int(hop_s * sr)
    out = []
    for a in range(0, max(1, len(x) - w + 1), h):
        v = meter.integrated_loudness(x[a:a + w])
        out.append(round(float(v), 2) if math.isfinite(v) else -70.0)
    return out


def loudness_svg(curve: list[float], comp: Composition, target: float, path: Path) -> None:
    W, H, pad = 960, 300, 40
    lo, hi = -40.0, 0.0
    n = max(1, len(curve) - 1)

    def xy(i, v):
        return pad + (W - 2 * pad) * i / n, pad + (H - 2 * pad) * (hi - max(lo, min(hi, v))) / (hi - lo)

    pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in (xy(i, v) for i, v in enumerate(curve)))
    _, ty = xy(0, target)
    total_s = comp.spec.bars * comp.spec.seconds_per_bar
    marks = []
    for k, sec in enumerate(comp.sections):
        x = pad + (W - 2 * pad) * (sec.start_bar * comp.spec.seconds_per_bar) / total_s
        ly = pad + 12 + 12 * (k % 2)  # alternate rows so short sections do not overlap
        marks.append(f'<line x1="{x:.1f}" y1="{pad}" x2="{x:.1f}" y2="{H - pad}" stroke="#999" stroke-dasharray="3,3"/>'
                     f'<text x="{x + 3:.1f}" y="{ly}" font-size="10" fill="#555">{sec.name}</text>')
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" font-family="sans-serif">
<rect width="{W}" height="{H}" fill="#fff"/>
<text x="{pad}" y="20" font-size="13">{comp.spec.title}: short-term loudness (3 s window, 1 s hop), LUFS</text>
{"".join(marks)}
<line x1="{pad}" y1="{ty:.1f}" x2="{W - pad}" y2="{ty:.1f}" stroke="#c33"/>
<text x="{W - pad - 90}" y="{ty - 4:.1f}" font-size="10" fill="#c33">target {target} LUFS</text>
<polyline points="{pts}" fill="none" stroke="#236" stroke-width="1.5"/>
<text x="{pad}" y="{H - 10}" font-size="10">0 s</text><text x="{W - pad - 40}" y="{H - 10}" font-size="10">{total_s:.1f} s</text>
<text x="6" y="{pad + 4}" font-size="10">0</text><text x="6" y="{H - pad}" font-size="10">-40</text>
</svg>'''
    path.write_text(svg, encoding="utf-8")


def microtiming_stats(comp: Composition) -> dict[str, Any]:
    """Per humanised instrument (sigma > 0): spread and lag-1 autocorrelation of
    its timing deviations. Grid-locked parts (kick, pad) are excluded by design.
    """
    out = {}
    for inst in comp.instruments:
        if inst.timing_sigma_ms <= 0:
            continue
        dev = np.array([e.offset_ms for e in comp.events if e.instrument == inst.name])
        if len(dev) < 30:  # too few onsets for a meaningful autocorrelation estimate
            out[inst.name] = {"events": int(len(dev)), "lag1_autocorrelation": None, "note": "too few events"}
            continue
        r1 = float(np.corrcoef(dev[:-1], dev[1:])[0, 1]) if dev.std() > 0 else 0.0
        out[inst.name] = {"events": int(len(dev)), "mean_abs_ms": round(float(np.mean(np.abs(dev))), 3),
                          "std_ms": round(float(dev.std()), 3), "lag1_autocorrelation": round(r1, 3)}
    return out


# ─────────────────────────────────────────────────────────────────────
# Key estimation (symbolic and audio)
# ─────────────────────────────────────────────────────────────────────
# Krumhansl-Kessler key profiles (major, minor), tonic first.
KK_MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
KK_MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def key_from_chroma(chroma: np.ndarray) -> list[tuple[str, float]]:
    """Pearson correlation of a 12-bin pitch-class profile with all 24 KK keys, best first."""
    c = np.asarray(chroma, dtype=float)
    scores = []
    for tonic in range(12):
        rolled = np.roll(c, -tonic)
        for mode, prof in (("major", KK_MAJOR), ("minor", KK_MINOR)):
            r = float(np.corrcoef(rolled, prof)[0, 1]) if rolled.std() > 0 else 0.0
            scores.append((f"{PITCH_NAMES[tonic]} {mode}", round(r, 4)))
    return sorted(scores, key=lambda kv: kv[1], reverse=True)


def symbolic_chroma(comp: Composition) -> np.ndarray:
    """Duration x velocity weighted pitch classes of the pitched parts (percussion excluded)."""
    c = np.zeros(12)
    for e in comp.events:
        if e.instrument in ("kick", "perc5", "hats", "poly7"):
            continue
        c[e.pitch % 12] += e.length_steps * e.velocity
    return c


def audio_chroma(x: np.ndarray, sr: int, frame_s: float = 0.5, harmonics: int = 8, voices: int = 6) -> np.ndarray:
    """Pitch-class profile with harmonic suppression (iterative estimate-and-cancel).

    Per frame: magnitude spectrum; then `voices` times: pitch salience of every
    semitone candidate (MIDI 28..96) by weighted harmonic summation
    (0.8^(h-1)), take the strongest, credit its pitch class, and cancel its
    harmonic series from the spectrum before the next pick (Klapuri 2006).
    Plain spectral chroma credits each overtone as a note -- the 5th harmonic
    is a major third -- and mis-reads harmonically rich material.
    """
    mono = x.mean(axis=1) if x.ndim == 2 else x
    n = int(frame_s * sr)
    win = np.hanning(n)
    freqs = np.fft.rfftfreq(n, 1 / sr)
    cands = np.arange(28, 97)
    f0 = 440.0 * 2 ** ((cands - 69) / 12.0)
    weights = 0.8 ** np.arange(harmonics)
    hidx = [np.clip(np.searchsorted(freqs, f0 * h), 1, len(freqs) - 2) for h in range(1, harmonics + 1)]
    chroma = np.zeros(12)
    for a in range(0, len(mono) - n + 1, n):
        mag = np.abs(np.fft.rfft(mono[a:a + n] * win))
        floor = mag.max() * 1e-3
        if mag.max() <= 0:
            continue
        for _ in range(voices):
            sal = sum(w * np.maximum(mag[i], mag[i - 1]) for w, i in zip(weights, hidx))
            best = int(np.argmax(sal))
            if sal[best] <= floor:
                break
            chroma[cands[best] % 12] += sal[best]
            for i in (ix[best] for ix in hidx):  # cancel the chosen note's partials (+/- 2 bins)
                mag[max(0, i - 2): i + 3] = 0.0
    return chroma


# ─────────────────────────────────────────────────────────────────────
# Orchestration + acceptance gate
# ─────────────────────────────────────────────────────────────────────
def produce(out_dir: Path, spec: PieceSpec | None = None, render_audio: bool = True,
            compile_flp: bool = True, detect_key: bool = True) -> dict[str, Any]:
    import soundfile as sf

    from antigravity_truth import audit_audio

    spec = spec or PieceSpec()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    comp = compose(spec)
    problems = validate(comp)
    ir = comp.to_json()
    (out_dir / "ir.json").write_text(json.dumps(ir, indent=1), encoding="utf-8")
    midi = export_midi(comp, out_dir / "entropic_matter.mid")
    report: dict[str, Any] = {"title": spec.title, "spec": asdict(spec), "ir_sha256": ir["ir_sha256"],
                              "ir_problems": problems, "midi": midi, "microtiming": microtiming_stats(comp),
                              "render_kind": "offline reference render (numpy synthesis), NOT FL Studio native synths",
                              "criteria": {}}
    crit = report["criteria"]
    crit["ir_valid"] = {"status": "PASS_VERIFIED" if not problems else "FAIL", "problems": problems}
    sym = key_from_chroma(symbolic_chroma(comp))
    crit["key_symbolic"] = {"status": "PASS_VERIFIED" if sym[0][0].lower() == spec.key.lower() else "FAIL",
                            "expected": spec.key, "detected": sym[0][0], "top3": sym[:3],
                            "method": "Krumhansl-Kessler on duration x velocity weighted pitch classes of the notes"}
    groove = [v["lag1_autocorrelation"] for v in report["microtiming"].values() if v["lag1_autocorrelation"] is not None]
    crit["microtiming_correlated"] = {
        "status": ("PASS_VERIFIED" if min(groove) > 0.3 else "FAIL") if groove else "NOT_TESTED",
        "min_lag1_autocorrelation": min(groove) if groove else None,
        "rule": "AR(1) deviations (rho 0.6): structured, not white, micro-timing"}

    if not render_audio:
        for k in ("stems_aligned", "loudness", "true_peak", "key_audio"):
            crit[k] = {"status": "NOT_TESTED"}
    else:
        stems = render_stems(comp)
        stem_dir = out_dir / "stems"
        stem_dir.mkdir(exist_ok=True)
        # Stems are the pre-master mix; one shared gain keeps them <= ceiling and summing to the mix.
        from scripts.audio_headroom import shared_headroom_gain
        g = shared_headroom_gain(stems.values(), spec.true_peak_ceiling_dbtp)
        stem_files = []
        for i, name in enumerate(STEM_ORDER, 1):
            p = stem_dir / f"{i:02d}_{name}.wav"
            # true-peak: shared gain — limited above with shared_headroom_gain.
            sf.write(str(p), stems[name] * g, spec.sample_rate, subtype="PCM_24")
            stem_files.append(p)
        mix = sum(stems.values())
        mastered, mreport = master(mix, spec)
        gr = mreport.pop("_gain_reduction_db")
        spb_s = spec.seconds_per_bar * spec.sample_rate
        limiter_gr = {}
        for sec in comp.sections:
            seg = gr[int(sec.start_bar * spb_s): int((sec.start_bar + sec.bars) * spb_s)]
            if len(seg):
                limiter_gr[sec.name] = {"mean_db": round(float(seg.mean()), 2),
                                        "p95_db": round(float(np.percentile(seg, 95)), 2)}
        report["master_peak_reduction_db"] = limiter_gr
        master_path = out_dir / "entropic_matter_master.wav"
        # true-peak: mastered by master() with an oversampled true-peak limiter.
        sf.write(str(master_path), mastered, spec.sample_rate, subtype="PCM_24")

        lengths = {p.name: sf.info(str(p)).frames for p in stem_files + [master_path]}
        fmt = {p.name: (sf.info(str(p)).samplerate, sf.info(str(p)).subtype) for p in stem_files + [master_path]}
        aligned = set(lengths.values()) == {spec.total_samples} and set(fmt.values()) == {(spec.sample_rate, "PCM_24")}
        crit["stems_aligned"] = {"status": "PASS_VERIFIED" if aligned else "FAIL",
                                 "expected_samples": spec.total_samples, "frames": lengths,
                                 "format": {k: list(v) for k, v in fmt.items()}, "stem_shared_gain": round(g, 6)}
        audit = audit_audio(master_path)
        lufs = audit.get("integrated_lufs")
        crit["loudness"] = {"status": "PASS_VERIFIED" if lufs is not None and abs(lufs - spec.target_lufs) <= spec.lufs_tolerance else "FAIL",
                            "integrated_lufs": lufs, "target": spec.target_lufs, "tolerance": spec.lufs_tolerance,
                            "mastering": mreport}
        tp = audit.get("true_peak_dbtp")
        crit["true_peak"] = {"status": "PASS_VERIFIED" if tp is not None and tp <= spec.true_peak_ceiling_dbtp + 1e-6 and audit["status"] == "PASS_VERIFIED" else "FAIL",
                             "true_peak_dbtp": tp, "ceiling": spec.true_peak_ceiling_dbtp,
                             "sample_peak_dbfs": audit.get("sample_peak_dbfs"), "clipped_samples": audit.get("clipped_samples")}
        rms = audit.get("rms_dbfs")
        report["dynamics"] = {"crest_factor_db": round(audit["sample_peak_dbfs"] - rms, 2) if rms is not None else None,
                              "duration_sec": audit.get("duration_sec")}
        st = short_term_loudness(mastered, spec.sample_rate)
        finite = [v for v in st if v > -69]
        report["short_term_loudness"] = {"hop_s": 1.0, "window_s": 3.0, "values": st,
                                         "range_lu": round(max(finite) - min(finite), 2) if finite else None}
        loudness_svg(st, comp, spec.target_lufs, out_dir / "loudness.svg")

        def section_median(name: str) -> float | None:
            sec = next((x for x in comp.sections if x.name == name), None)
            if sec is None:
                return None
            a = int(sec.start_bar * spec.seconds_per_bar)
            b = max(a + 1, int((sec.start_bar + sec.bars) * spec.seconds_per_bar) - 3)  # 3 s window, 1 s hop
            vals = [v for v in st[a:b] if v > -69]
            return float(np.median(vals)) if vals else None

        drop, brk = section_median("Drop"), section_median("Breakdown")
        contrast = None if drop is None or brk is None else round(drop - brk, 2)
        crit["macro_dynamics"] = {
            "status": ("NOT_TESTED" if contrast is None else "PASS_VERIFIED" if 2.0 <= contrast <= 10.0 else "FAIL"),
            "drop_minus_breakdown_lu": contrast,
            "rule": "Drop median short-term loudness 2..10 LU above Breakdown (contrast, yet audible)"}
        worst = max(limiter_gr.items(), key=lambda kv: kv[1]["mean_db"]) if limiter_gr else None
        crit["limiting_not_excessive"] = {
            "status": ("NOT_TESTED" if worst is None else
                       "PASS_VERIFIED" if worst[1]["mean_db"] <= 6.0 and worst[1]["p95_db"] <= 12.0 else "FAIL"),
            "worst_section": worst[0] if worst else None, **(worst[1] if worst else {}),
            "rule": "total peak reduction of the master stage (bus clipper + true-peak limiter, 10 ms peak "
                    "envelopes in vs out) in the most reduced section: mean <= 6 dB and p95 <= 12 dB "
                    "(beyond that, pumping and flattened transients)",
            "note": "crest factor is reported but not gated: at -1 dBTP and -9 LUFS the peak-to-loudness "
                    "ratio is ~8 dB by construction"}

        if detect_key:
            hb = stems["bass"] + stems["pad"] + stems["arp"] + stems["lead"]
            ranked = key_from_chroma(audio_chroma(hb, spec.sample_rate))
            got = ranked[0][0]
            crit["key_audio"] = {"status": "PASS_VERIFIED" if got.lower() == spec.key.lower() else "FAIL",
                                 "expected": spec.key, "detected": got, "top3": ranked[:3],
                                 "method": "iterative harmonic-summation salience with partial cancellation -> pitch classes -> Krumhansl-Kessler, "
                                           "on the harmonic bus (bass+pad+arp+lead) of the reference render"}
        else:
            crit["key_audio"] = {"status": "NOT_TESTED"}

        if compile_flp:
            from scripts.flp_multitrack_stem_compiler import compile_multitrack_stems_flp
            flp = compile_multitrack_stems_flp(stems_dir=str(stem_dir), project_title=spec.title, bpm=spec.bpm,
                                               output_flp=str(out_dir / "entropic_matter_stems.flp"),
                                               total_bars=spec.bars)
            f = Path(flp.get("flp_file") or flp.get("project_file") or out_dir / "entropic_matter_stems.flp")
            ok = f.exists() and f.read_bytes()[:4] == b"FLhd"
            crit["flp_compiled"] = {"status": "PASS_VERIFIED" if ok else "FAIL", "file": str(f),
                                    "note": "FLhd header verified offline; opening it in FL is acceptance step P4"}
    crit["fl_native_render"] = {"status": "NOT_TESTED",
                                "note": "render with FL's native synths from entropic_matter.mid happens in FL (P4)"}
    statuses = [c["status"] for c in crit.values()]
    report["status"] = ("FAIL" if "FAIL" in statuses else
                        "PASS_VERIFIED" if all(s == "PASS_VERIFIED" for s in statuses if s != "NOT_TESTED") else "NOT_TESTED")
    report["accepted_offline"] = report["status"] == "PASS_VERIFIED"
    (out_dir / "report.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    report["report_file"] = str(out_dir / "report.json")
    return report


if __name__ == "__main__":
    import argparse
    import sys
    import time

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from scripts.bounces_path import bounces_root

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bars", type=int, default=192)
    ap.add_argument("--seed", type=int, default=122)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    out = Path(a.out) if a.out else bounces_root() / "Orfeo" / f"Entropic_Matter_{time.strftime('%Y%m%d_%H%M%S')}"
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"refusing to write into non-empty {out}")
    r = produce(out, PieceSpec(bars=a.bars, seed=a.seed))
    print(json.dumps({k: v["status"] for k, v in r["criteria"].items()}, indent=1))
    print("status:", r["status"], "report:", r["report_file"])
