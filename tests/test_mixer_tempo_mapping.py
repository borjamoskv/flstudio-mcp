"""Tempo, volume and pan mapping between mcp_server and the FL controller script.

The controller runs inside FL Studio, so its FL modules are replaced by stubs
that record calls. The FL API names asserted here match Image-Line's official
API stubs (IL-Group/FL-Studio-API-Stubs): tempo is written with
general.processRECEvent(midi.REC_Tempo, bpm * 1000, ...) and read with
mixer.getCurrentTempo().
"""

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import mcp_server

CONTROLLER = Path(__file__).resolve().parent.parent / "hardware" / "device_Antigravity_MCP.py"
FL_MODULES = ("mixer", "channels", "patterns", "transport", "general", "ui", "device", "plugins")


@pytest.fixture
def controller(monkeypatch, tmp_path):
    fakes = {name: MagicMock(name=name) for name in FL_MODULES}
    # Real FL modules have no getBPM/setBPM; make the stubs strict about that.
    fakes["general"] = MagicMock(name="general", spec=["processRECEvent", "undo", "undoUp"])
    fakes["mixer"].getCurrentTempo.return_value = 120000.0
    # Plain values so the telemetry snapshot is JSON-serializable.
    for module_name, attr, value in [
        ("transport", "isPlaying", 0),
        ("transport", "isRecording", 0),
        ("transport", "getLoopMode", 0),
        ("transport", "getSongPos", 0.0),
        ("mixer", "trackNumber", 0),
        ("mixer", "getTrackVolume", 0.8),
        ("mixer", "getTrackPan", 0.0),
        ("channels", "channelCount", 4),
        ("channels", "selectedChannel", 0),
    ]:
        getattr(fakes[module_name], attr).return_value = value
    fake_midi = SimpleNamespace(
        MIDI_CONTROLCHANGE=0xB0,
        REC_Tempo=0x10005,
        REC_Control=0x1,
        REC_UpdateControl=0x10,
        FPT_Metronome=110,
        FPT_Save=92,
    )
    for name, fake in {**fakes, "midi": fake_midi}.items():
        monkeypatch.setitem(sys.modules, name, fake)

    spec = importlib.util.spec_from_file_location("device_Antigravity_MCP_under_test", CONTROLLER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "TELEMETRY_PATH", str(tmp_path / "telemetry.json"))
    return module, fakes, fake_midi, tmp_path / "telemetry.json"


def _cc(channel, control, value):
    return SimpleNamespace(handled=False, status=0xB0 | channel, data1=control, data2=value)


def test_tempo_cc_uses_documented_rec_tempo_event(controller):
    module, fakes, fake_midi, _ = controller
    event = _cc(15, 15, 64)  # CC15 value 64 -> 124 BPM

    module.OnMidiMsg(event)

    assert event.handled is True
    fakes["general"].processRECEvent.assert_called_once_with(
        fake_midi.REC_Tempo, 124000, fake_midi.REC_Control | fake_midi.REC_UpdateControl
    )


def test_telemetry_reports_live_bpm(controller):
    module, fakes, _, telemetry_path = controller
    fakes["mixer"].getCurrentTempo.return_value = 128000.0

    module.UpdateTelemetry(force=True)

    assert json.loads(telemetry_path.read_text())["bpm"] == 128.0


def test_get_bpm_accepts_unscaled_tempo(controller):
    module, fakes, _, _ = controller
    fakes["mixer"].getCurrentTempo.return_value = 97.5
    assert module._get_bpm() == 97.5


class _RecordingPort:
    def __init__(self):
        self.sent = []

    def send(self, msg):
        self.sent.append(msg)


@pytest.fixture
def port(monkeypatch):
    recording = _RecordingPort()
    monkeypatch.setattr(mcp_server, "get_midi_port", lambda: recording)
    return recording


def test_volume_unity_maps_to_fl_unity(port):
    mcp_server.fl_set_mixer_volume(1, 0.8)
    value = port.sent[-1].value
    # The controller decodes value / 127; FL unity (0 dB) is 0.8.
    assert abs(value / 127.0 - 0.8) <= 0.5 / 127.0


def test_volume_doc_does_not_call_full_scale_unity():
    doc = mcp_server.fl_set_mixer_volume.__doc__
    assert "0.8 = 0 dB" in doc
    assert "1.0 (100% / 0dB)" not in doc


@pytest.mark.parametrize(
    ("value", "expected_cc"),
    [(-1.0, 0), (-0.5, 32), (0.0, 64), (0.5, 96), (1.0, 127), (-2.0, 0), (2.0, 127)],
)
def test_bipolar_mapping(value, expected_cc):
    assert mcp_server._bipolar_to_cc(value) == expected_cc


@pytest.mark.parametrize("tool", ["fl_set_mixer_pan", "fl_set_mixer_stereo_separation"])
def test_center_decodes_to_exact_zero(port, tool):
    getattr(mcp_server, tool)(3, 0.0)
    value = port.sent[-1].value
    # Controller decodes bipolar CCs as (value - 64) / 64.
    assert (value - 64) / 64.0 == 0.0
