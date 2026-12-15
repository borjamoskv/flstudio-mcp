"""Verificar WAV completos y detectar agregados, copias y sobrecargas de nivel."""

import json
import struct
import sys
import wave

import control_club as control
import mezcla_fl as mezcla
import numpy as np
import pytest
from scipy.io import wavfile

SR = 48000


def _tono(hz):
    return (0.4 * np.sin(2 * np.pi * hz * np.arange(SR) / SR)).astype("float32")


@pytest.fixture
def balance(tmp_path, monkeypatch, capsys):
    def ejecutar(**pistas):
        for nombre, x in pistas.items():
            wavfile.write(tmp_path / f"{nombre}.wav", SR, x)
        perfil = tmp_path / "perfil.json"
        perfil.write_text(
            json.dumps(
                {
                    "inicio_s": 0,
                    "duracion_s": 1,
                    "ancla": "kick.wav",
                    "limite_db": 3,
                    "pistas": {f"{nombre}.wav": 0 for nombre in pistas},
                }
            )
        )
        destino = tmp_path / "Balance"
        monkeypatch.setattr(
            sys,
            "argv",
            ["mezcla_fl.py", str(tmp_path), str(perfil), str(destino), "--mantener"],
        )
        mezcla.main()
        return json.loads(capsys.readouterr().out)

    return ejecutar


@pytest.mark.parametrize("ancho", [2, 3])
def test_wav_truncado_en_entrada_y_master(tmp_path, ancho):
    ruta = tmp_path / "incompleto.wav"
    with wave.open(str(ruta), "wb") as w:
        w.setparams((2, ancho, SR, SR * 2, "NONE", "not compressed"))
        w.writeframes(bytes(2 * ancho * SR * 2))
    with ruta.open("rb+") as f:
        f.truncate(ruta.stat().st_size - SR * ancho)
    with pytest.raises(ValueError, match="incompleto"):
        mezcla.read(ruta)
    with pytest.raises(ValueError, match="incompleto"):
        control._abrir(ruta, entrega=True)


def test_metadatos_desconocidos_se_admiten(tmp_path):
    ruta = tmp_path / "etiqueta.wav"
    x = _tono(70)
    wavfile.write(ruta, SR, x)
    raw = bytearray(ruta.read_bytes())
    raw.extend(b"abcd" + struct.pack("<I", 4) + b"meta")
    struct.pack_into("<I", raw, 4, len(raw) - 8)
    ruta.write_bytes(raw)
    with pytest.warns(wavfile.WavFileWarning, match="non-data"):
        _, leido = mezcla.read(ruta)
    assert np.array_equal(x, leido[:, 0])


def test_avisa_duplicado_con_otro_formato_y_excluye_silencios(balance):
    x = (_tono(60) * 32768).astype("int16")
    otra = np.column_stack((x, x)).astype("float32") / 32768
    silencio = np.zeros_like(x)
    info = balance(kick=x, copia=otra, vacio=silencio, mudo=silencio)
    assert len(info["avisos"]) == 1
    assert "audio idéntico" in info["avisos"][0]
    assert "copia.wav" in info["avisos"][0]
    assert len(info["pistas"]) == 4


def test_avisa_bus_suma_sin_alterar_balance(balance):
    a, b = _tono(60), _tono(80)
    info = balance(kick=a, bajo=b, Master=a + b)
    assert (
        len(info["avisos"]) == 1
        and "Master.wav coincide con la suma" in info["avisos"][0]
    )
    assert info["residuo_suma_pico_dbfs"] <= -120
    assert all(p["ajuste_db"] == 0 for p in info["pistas"].values())


def test_suma_aproximada_diferente_sin_falso_positivo(balance):
    a, b = _tono(60), _tono(80)
    info = balance(kick=a, bajo=b, otra=a + b + _tono(45) * 0.02)
    assert not info["avisos"]


@pytest.mark.parametrize("extremo", [32767, -32768])
def test_avisa_recorte_pcm_canal_individual(balance, extremo):
    x = (_tono(60) * 32768).astype("int16")
    y = np.column_stack((x, x))
    y[42:45, 1] = extremo
    info = balance(kick=y)
    assert any("recorte PCM" in a for a in info["avisos"])


def test_picos_aislados_no_son_recorte(balance):
    x = (_tono(60) * 32768).astype("int16")
    x[42:45] = [32767, -32768, 32767]
    assert not balance(kick=x)["avisos"]


def test_picos_aportes_sobre_cero_se_advierten_sin_limitar(balance):
    x = _tono(60)
    info = balance(kick=x, bajo=-0.8 * x)
    assert sum("supera 0 dBFS" in a for a in info["avisos"]) == 2
    assert info["pistas"]["kick.wav"]["pico_aporte_dbfs"] == pytest.approx(
        8.98, abs=0.01
    )
    assert info["pico_mezcla_dbfs"] == pytest.approx(-5.0, abs=0.001)
