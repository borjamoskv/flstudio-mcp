"""Verificar la preescucha con MIDI sintético. No se cargan modelos."""

import json

import escuchar
import mido
import pytest


def test_tiempo_y_audicion(tmp_path):
    p = tmp_path / "cambio.mid"
    midi = mido.MidiFile(type=0, ticks_per_beat=480)
    t = midi.add_track()
    t.append(mido.MetaMessage("time_signature", numerator=3, denominator=4))
    t.append(mido.Message("note_on", note=57, velocity=64, time=240))
    t.append(mido.MetaMessage("set_tempo", tempo=1000000, time=240))
    t.append(mido.Message("note_on", note=57, velocity=0, time=480))
    t.append(mido.Message("note_on", note=64, velocity=76, time=240))
    t.append(mido.Message("note_off", note=64, time=240))
    midi.save(p)
    notas, n, info = escuchar.leer(p)
    assert notas == [(11025, 66150, 57, 64), (88200, 110250, 64, 76)]
    assert n == 110250 and info["compases"] == 1
    destino = tmp_path / "corte"
    datos = escuchar.ejecutar(p, destino)
    assert datos == json.loads((destino / "audicion.json").read_text())
    assert datos["notas_audicion"] == 2 and datos["audio_valido"]
    assert datos["muestras_saturadas"] == 0 and datos["pico_real_dbtp"] < -1
    assert sum(datos["energia_bandas_pct"].values()) == pytest.approx(100, abs=1e-4)
    with pytest.raises(FileExistsError):
        escuchar.ejecutar(p, destino)


def test_seleccion_musical(tmp_path):
    p = tmp_path / "notas.mid"
    midi = mido.MidiFile(type=1, ticks_per_beat=480)
    t = midi.add_track()
    for i in range(16):
        t.append(
            mido.Message(
                "note_on", note=60, velocity=75, time=1920 * 4 if not i else 1440
            )
        )
        t.append(mido.Message("note_off", note=60, time=480))
    midi.save(p)
    notas, n, info = escuchar.leer(p)
    assert len(notas) == 16 and n == 32 * 44100 and info["primer_compas"] == 5
    assert info["inicio_s"] == 8 and info["fin_s"] == 40


def test_silencio(tmp_path):
    p = tmp_path / "sin_notas.mid"
    m = mido.MidiFile(type=0)
    m.add_track().append(mido.Message("note_on", velocity=0, note=54, time=10))
    m.save(p)
    with pytest.raises(ValueError, match="Sin pares"):
        escuchar.ejecutar(p, tmp_path / "out")
    assert not (tmp_path / "out").exists()
