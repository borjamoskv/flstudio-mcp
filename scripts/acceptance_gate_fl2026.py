#!/usr/bin/env python3
"""
P4 — Production Acceptance Gate for a REAL FL Studio 2026 session.

Drives the production path end to end: an MCP client spawns mcp_server.py over
stdio, and every step goes MCP -> server -> SysEx -> FL controller script ->
FL API -> read-back -> ACK. Nothing is simulated; a step without evidence is
reported BLOCKED / NOT_TESTED, never as a pass.

Preconditions (operator):
  * macOS, FL Studio 2026 running, hardware/device_Antigravity_MCP.py installed
    in FL's Settings/Hardware and enabled for "Antigravity MCP Out".
  * The current FL project is saved (the gate refuses to open a new project
    over unsaved work, and never presses "save" for you).
  * Steps 7-9 need files you render yourself in FL (File > Export):
      --render-wav   the rendered mix of the project this gate opened
      --stems-dir    a folder with the exported stems
      --expected-key / --expected-duration for the musical audit

Usage:
  python scripts/acceptance_gate_fl2026.py --scratch-track 100 \
      [--render-wav ~/Music/FL\\ Studio\\ Bounces/acc.wav --stems-dir ... \
       --expected-key "A minor" --expected-duration 32]

Writes a JSON evidence report (never overwriting) and exits 0 only if every
step is PASS_VERIFIED.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from antigravity_truth import Status, audit_audio  # noqa: E402

STEPS = [
    "1_mcp_handshake", "2_bidirectional_controller", "3_bpm_122_write_read",
    "4_mixer_mutations_verified", "5_sidechain_no_spurious_routes", "6_flp_compile_and_open",
    "7_real_render_audio_check", "8_stems_export", "9_duration_key_lufs_truepeak",
]


def _status_of(text_or_dict) -> str:
    if isinstance(text_or_dict, dict):
        return str(text_or_dict.get("status", "FAIL"))
    t = str(text_or_dict)
    for s in Status:
        if t.startswith(f"[{s.value}]"):
            return s.value
    return Status.FAIL.value


class Gate:
    def __init__(self, session):
        self.s = session

    async def call(self, name: str, **args):
        res = await self.s.call_tool(name, args)
        text = "".join(getattr(c, "text", "") for c in res.content)
        try:
            return json.loads(text)
        except ValueError:
            return text


async def run(args) -> dict:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    report: dict = {"started": time.strftime("%Y-%m-%dT%H:%M:%S"), "steps": {s: {"status": "NOT_TESTED"} for s in STEPS}}
    steps = report["steps"]
    params = StdioServerParameters(command=sys.executable, args=[str(REPO / "mcp_server.py")], env=dict(os.environ))
    async with stdio_client(params) as (r, w), ClientSession(r, w) as session:
        init = await session.initialize()
        tools = {t.name for t in (await session.list_tools()).tools}
        need = {"fl_handshake", "fl_set_tempo", "fl_read_daw_state", "fl_get_live_telemetry"}
        steps["1_mcp_handshake"] = {
            "status": "PASS_VERIFIED" if need <= tools else "FAIL",
            "server": init.serverInfo.name, "protocol": init.protocolVersion, "tools": len(tools),
        }
        g = Gate(session)

        hs = await g.call("fl_handshake")
        hs_ok = hs.get("status") == "PASS_VERIFIED" and not (hs.get("handshake") or {}).get("simulated")
        major = (hs.get("handshake") or {}).get("fl_major")
        steps["2_bidirectional_controller"] = {"status": hs.get("status"), "handshake": hs}
        if hs_ok and major != 2026:
            steps["2_bidirectional_controller"].update(status="FAIL", reason=f"FL major version {major}, expected 2026")
        if steps["2_bidirectional_controller"]["status"] != "PASS_VERIFIED":
            for k in STEPS[2:]:
                steps[k] = {"status": "BLOCKED", "reason": "no verified FL controller handshake"}
            return report

        # 3. BPM 122: write, ACK read-back, independent re-read, telemetry
        st_before = await g.call("fl_read_daw_state")
        w = await g.call("fl_set_tempo", bpm=122)
        rd = await g.call("fl_read_daw_state")
        time.sleep(0.6)
        tel = await g.call("fl_get_live_telemetry")
        bpm_rd = (rd.get("state") or {}).get("bpm")
        ok3 = _status_of(w) == "PASS_VERIFIED" and bpm_rd is not None and abs(bpm_rd - 122) < 0.01 \
            and tel.get("evidence_status") == "PASS_VERIFIED" and abs((tel.get("bpm") or 0) - 122) < 0.01
        steps["3_bpm_122_write_read"] = {"status": "PASS_VERIFIED" if ok3 else "FAIL", "write": w,
                                         "reread_bpm": bpm_rd, "telemetry_bpm": tel.get("bpm"),
                                         "bpm_before": (st_before.get("state") or {}).get("bpm")}

        # 4. Mixer mutations on a scratch track, verified, then restored
        t = args.scratch_track
        muts = [
            await g.call("fl_set_mixer_volume", track_id=t, volume_db=-6.0),
            await g.call("fl_set_mixer_pan", track_id=t, pan=-0.25),
            await g.call("fl_set_mixer_stereo_separation", track_id=t, separation=0.3),
            await g.call("fl_mute_track", track_id=t, mute=True),
            await g.call("fl_solo_track", track_id=t, solo=True),
        ]
        restore = [
            await g.call("fl_solo_track", track_id=t, solo=False),
            await g.call("fl_mute_track", track_id=t, mute=False),
            await g.call("fl_set_mixer_stereo_separation", track_id=t, separation=0.0),
            await g.call("fl_set_mixer_pan", track_id=t, pan=0.0),
            await g.call("fl_set_mixer_volume", track_id=t, volume=0.8),
        ]
        ok4 = all(_status_of(x) == "PASS_VERIFIED" for x in muts + restore)
        steps["4_mixer_mutations_verified"] = {"status": "PASS_VERIFIED" if ok4 else "FAIL",
                                               "mutations": muts, "restored": restore}

        # 5. Sidechain route: exactly one route added, then removed
        src, dst = t + 1, t + 2
        add = await g.call("fl_setup_sidechain", source_track=src, target_track=dst)
        rem = await g.call("fl_setup_sidechain", source_track=src, target_track=dst, enabled=False)
        ok5 = _status_of(add) == "PASS_VERIFIED" and _status_of(rem) == "PASS_VERIFIED" \
            and '"spurious": []' in str(add) and '"spurious": []' in str(rem)
        steps["5_sidechain_no_spurious_routes"] = {"status": "PASS_VERIFIED" if ok5 else "FAIL", "add": add, "remove": rem}

        # 6. Compile a NEW .flp and open it (refuses over unsaved work)
        state = (await g.call("fl_read_daw_state")).get("state") or {}
        if state.get("changed_flag"):
            steps["6_flp_compile_and_open"] = {"status": "BLOCKED", "reason": "current FL project has unsaved changes; save it yourself first"}
        else:
            out = Path(os.environ.get("ANTIGRAVITY_BOUNCES_DIR") or Path.home() / "Music/FL Studio Bounces") \
                / "Acceptance" / f"acceptance_{time.strftime('%Y%m%d_%H%M%S')}.flp"
            comp = await g.call("fl_compile_flp_project", output_path=str(out))
            opened = await g.call("fl_open_project_or_midi", file_path=str(out), auto_confirm=False)
            title, deadline = "", time.time() + 30
            while time.time() < deadline:
                title = str(((await g.call("fl_read_daw_state")).get("state") or {}).get("title", ""))
                if out.stem in title:
                    break
                time.sleep(1.0)
            ok6 = out.exists() and out.stat().st_size > 0 and out.stem in title
            steps["6_flp_compile_and_open"] = {"status": "PASS_VERIFIED" if ok6 else "FAIL", "flp": str(out),
                                               "compile": comp, "open": opened, "fl_title": title}

    # 7-9: operator-rendered files, audited in silicon
    if args.render_wav:
        a = audit_audio(Path(args.render_wav).expanduser())
        steps["7_real_render_audio_check"] = {"status": a["status"], "audit": a}
        checks = {}
        if args.expected_duration is not None:
            checks["duration"] = abs(a.get("duration_sec", 0) - args.expected_duration) <= 0.5
        if a.get("integrated_lufs") is not None:
            checks["lufs_in_range"] = args.lufs_min <= a["integrated_lufs"] <= args.lufs_max
        else:
            checks["lufs_in_range"] = False
        checks["true_peak"] = a.get("true_peak_dbtp", 1) <= args.max_true_peak
        if args.expected_key:
            sys.path.insert(0, str(REPO))
            import mcp_server
            feats = mcp_server.fl_extract_harmonic_perceptual_features(input_wav=str(Path(args.render_wav).expanduser()))
            checks["key"] = str(feats.get("detected_key", "")).lower() == args.expected_key.lower()
            checks["detected_key"] = feats.get("detected_key")
        passed = a["status"] == "PASS_VERIFIED" and all(v for k, v in checks.items() if k != "detected_key")
        steps["9_duration_key_lufs_truepeak"] = {"status": "PASS_VERIFIED" if passed else "FAIL", "checks": checks}
    if args.stems_dir:
        stems = sorted(p for p in Path(args.stems_dir).expanduser().iterdir() if p.suffix.lower() in (".wav", ".flac"))
        audits = [audit_audio(p) for p in stems]
        ok8 = bool(stems) and all(x["status"] == "PASS_VERIFIED" for x in audits)
        steps["8_stems_export"] = {"status": "PASS_VERIFIED" if ok8 else "FAIL", "stems": audits}
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scratch-track", type=int, default=100)
    ap.add_argument("--render-wav")
    ap.add_argument("--stems-dir")
    ap.add_argument("--expected-key")
    ap.add_argument("--expected-duration", type=float)
    ap.add_argument("--lufs-min", type=float, default=-16.0)
    ap.add_argument("--lufs-max", type=float, default=-6.0)
    ap.add_argument("--max-true-peak", type=float, default=-1.0)
    ap.add_argument("--report", help="evidence JSON path (must not exist)")
    args = ap.parse_args(argv)

    report = asyncio.run(run(args))
    report["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    statuses = [v["status"] for v in report["steps"].values()]
    report["accepted"] = all(s == "PASS_VERIFIED" for s in statuses)
    out = Path(args.report or f"acceptance_report_{time.strftime('%Y%m%d_%H%M%S')}.json").expanduser()
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    with os.fdopen(fd, "w") as f:
        json.dump(report, f, indent=2, default=str)
    for k, v in report["steps"].items():
        print(f"{v['status']:>14}  {k}")
    print(f"accepted={report['accepted']}  report={out}")
    return 0 if report["accepted"] else 1


if __name__ == "__main__":
    sys.exit(main())
