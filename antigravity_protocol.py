"""
Antigravity <-> FL Studio wire protocol (shared by the MCP server and tests).

The FL-side script (hardware/device_Antigravity_MCP.py) carries its own copy
of the decoder because FL Studio loads controller scripts in isolation; the
constants below MUST stay in sync with it. ``tests/test_bridge_protocol.py``
enforces that.

Frame (MIDI SysEx, all payload bytes 7-bit):

    F0 7D 41 47 <ver> <op> <session:4> <request:3> <payload...> F7

* 0x7D is the MIDI "non-commercial / educational" manufacturer ID.
* ``session`` (28 bit) identifies the MCP server process; the FL script echoes
  it in every ACK and in telemetry, so stale or foreign files are rejected.
* ``request`` (21 bit) is unique per command; the ACK file is named after it.

Numbers are unsigned big-endian groups of 7 bits.
"""

from __future__ import annotations

HEADER = (0x7D, 0x41, 0x47)
PROTOCOL_VERSION = 1

OP_HELLO = 0x01
OP_MIXER_VOLUME = 0x10
OP_MIXER_PAN = 0x11
OP_MIXER_MUTE = 0x12
OP_MIXER_SOLO = 0x13
OP_MIXER_STEREO_SEP = 0x14
OP_MIXER_ROUTE = 0x15
OP_MIXER_SELECT = 0x16
OP_TEMPO = 0x20
OP_TRANSPORT = 0x21
OP_UNDO = 0x22
OP_CHANNEL = 0x30
OP_MARKER = 0x31
OP_WINDOW = 0x32
OP_READ_STATE = 0x40

VOLUME_MODE_FADER = 0  # value = fader * 1e6   (FL fader 0..1, 0.8 == 0 dB)
VOLUME_MODE_DB = 1     # value = (dB + 100) * 1000

TRANSPORT_ACTIONS = {
    "play": 1, "pause": 2, "stop": 3, "record": 4, "loop": 5, "metronome": 6, "save": 7,
}
UNDO_ACTIONS = {"undo": 0, "redo": 1}
CHANNEL_ACTIONS = {"select": 0, "mute": 1, "solo": 2}
MARKER_ACTIONS = {"prev": 1, "next": 2, "toggle_song_mode": 3}
WINDOW_IDS = {"mixer": 0, "channel_rack": 1, "playlist": 2, "piano_roll": 3, "browser": 4}

SCALE = 1_000_000  # fixed-point scale for normalised floats
MAX_U21 = (1 << 21) - 1
MAX_U14 = (1 << 14) - 1
MAX_U28 = (1 << 28) - 1


def enc_u(value: int, nbytes: int) -> list[int]:
    if value < 0 or value >= 1 << (7 * nbytes):
        raise ValueError(f"value {value} does not fit in {nbytes} 7-bit bytes")
    return [(value >> (7 * i)) & 0x7F for i in reversed(range(nbytes))]


def dec_u(data, offset: int, nbytes: int) -> int:
    v = 0
    for i in range(nbytes):
        b = data[offset + i]
        if b > 0x7F:
            raise ValueError("non 7-bit byte in payload")
        v = (v << 7) | b
    return v


def enc_signed_unit(x: float) -> list[int]:
    """[-1, 1] -> 3 bytes, exact centre at 0."""
    return enc_u(int(round((x + 1.0) * SCALE)), 3)


def enc_unit(x: float) -> list[int]:
    """[0, 1] -> 3 bytes."""
    return enc_u(int(round(x * SCALE)), 3)


def build_frame(op: int, session: int, request: int, payload: list[int]) -> list[int]:
    """SysEx data bytes WITHOUT the F0/F7 framing (mido adds those)."""
    if not 0 <= session <= MAX_U28 or not 0 <= request <= MAX_U21:
        raise ValueError("session/request out of range")
    for b in payload:
        if not 0 <= b <= 0x7F:
            raise ValueError("payload must be 7-bit")
    return [*HEADER, PROTOCOL_VERSION, op, *enc_u(session, 4), *enc_u(request, 3), *payload]


def parse_frame(data) -> tuple[int, int, int, list[int]]:
    """Inverse of build_frame. Accepts data with or without F0/F7."""
    data = list(data)
    if data and data[0] == 0xF0:
        data = data[1:]
    if data and data[-1] == 0xF7:
        data = data[:-1]
    if tuple(data[:3]) != HEADER:
        raise ValueError("not an Antigravity frame")
    if data[3] != PROTOCOL_VERSION:
        raise ValueError(f"unsupported protocol version {data[3]}")
    op = data[4]
    session = dec_u(data, 5, 4)
    request = dec_u(data, 9, 3)
    return op, session, request, data[12:]
