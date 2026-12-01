#!/usr/bin/env python3
# ============================================================================
# FL STUDIO 2025 MCP PRODUCTION SUITE
# █ HEADLESS AUDIO DSP | STATE: ACTIVE | OFFLINE SYNTHESIS ENGINE
# ============================================================================
"""
headless_audio_dsp.py - Microtonal synth & DSP audio generator fallback.
Renders WAV audio buffers directly when FL Studio CoreMIDI ports are offline.
"""

import math
import struct
import wave
from pathlib import Path
try:
    from audio_headroom import limit_pcm_bytes
except ImportError:  # imported as scripts.<module>
    from scripts.audio_headroom import limit_pcm_bytes

def generate_microtonal_sine_wave(freq_hz: float, duration_s: float, sample_rate: int = 44100) -> bytes:
    num_samples = int(sample_rate * duration_s)
    buf = bytearray()
    for i in range(num_samples):
        t = i / sample_rate
        # Sub-bass + harmonic overlay
        sample = 0.6 * math.sin(2 * math.pi * freq_hz * t) + 0.2 * math.sin(4 * math.pi * freq_hz * t)
        val = int(sample * 32767)
        buf.extend(struct.pack('<h', max(-32768, min(32767, val))))
    return bytes(buf)

def render_fallback_harmonic_loop(output_path: Path, note_freq: float = 130.81): # C3 note
    audio_data = generate_microtonal_sine_wave(note_freq, duration_s=2.0)
    with wave.open(str(output_path), 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(44100)
        wf.writeframes(limit_pcm_bytes(audio_data, wf))
    print(f"[✓] Headless Audio DSP Rendered: {output_path} ({len(audio_data)} bytes)")

if __name__ == "__main__":
    out_file = Path(__file__).resolve().parent / "fallback_harmonic.wav"
    render_fallback_harmonic_loop(out_file)
