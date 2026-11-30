"""The heartbeat guard (lane-02 wedge-reap cure): a job
whose design sleeps — minutes of ~zero CPU riding out a
rate-limit wall — declares a heartbeat file it rewrites
on its own cadence, and the venue-state actuator reads
that file's freshness in-session before it kills a tree
the classifier verdicted wedged.

Pins: the manifest readers and their preflight shape
verdicts; the reap driver's decision over a fabricated
session root (a fresh heartbeat holds the reap and
signals nothing, a stale or undeclared one lets the reap
proceed); and the pass's held-heartbeat bookkeeping (the
record's heartbeat_at / last_evidence_at stamp from the
payload's own reading, no terminal mark). Dummy-first,
as the kill path rules: the pass is driven over fake
seams, and the driver runs against a scratch root whose
process table holds nothing of the run's.
"""

import json
import os
import subprocess
import sys
import time
import types
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

SESSION = "sess-1"
RUN_ID = "job-20261129T120000Z"
NOW = datetime.now(timezone.utc).timestamp()
SAMPLED_AT = datetime.fromtimestamp(NOW - 30, timezone.utc).isoformat()


def _epoch(value):
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


def load_manifest_shape():
    return load_module(
        "manifest_shape_hb_unit", REPO / "sync" / "runner" / "manifest_shape.py", register=True
    )


def load_colab_actuate(tmp_path):
    package = types.ModuleType("runner_hb_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_hb_unit"] = package
    foundation = types.ModuleType("runner_hb_unit.foundation")
    foundation.REPO = tmp_path
    foundation.colab = lambda *a, **k: (_ for _ in ()).throw(AssertionError("live colab"))
    foundation.epoch = _epoch
    foundation.now = lambda: "2026-11-29T12:00:00+00:00"
    sys.modules["runner_hb_unit.foundation"] = foundation
    records = types.ModuleType("runner_hb_unit.records")
    records.TERMINAL_STATES = ("complete", "failed", "orphaned")
    records.load_run_record = lambda run_id: None
    records.mark_terminal = lambda rec, state, **fields: rec.update(state=state, **fields)
    records.save_record = lambda rec: None
    sys.modules["runner_hb_unit.records"] = records
    launch = types.ModuleType("runner_hb_unit.launch")
    launch.REAP_SELECT_SOURCE = (
        "def _reap_select(procs, scope_dirs, own_pid, group_pid):\n    return [], []\n"
    )
    sys.modules["runner_hb_unit.launch"] = launch
    load_module("runner_hb_unit.venue_actuate", REPO / "sync" / "runner" / "venue_actuate.py", register=True)
    return load_module("runner_hb_unit.colab_actuate", REPO / "sync" / "runner" / "colab_actuate.py", register=True)


# --- the manifest contract ---


def test_heartbeat_readers():
    ms = load_manifest_shape()
    job = {"heartbeat": "efts-heartbeat.json", "heartbeat_max_age_s": 900}
    assert ms.heartbeat_of(job) == "efts-heartbeat.json"
    assert ms.heartbeat_max_age_of(job) == 900
    assert ms.heartbeat_of({}) is None
    assert ms.heartbeat_max_age_of({}) is None
    assert ms.heartbeat_max_age_of({"heartbeat_max_age_s": True}) is None
    assert ms.heartbeat_max_age_of({"heartbeat_max_age_s": 0}) is None


def test_heartbeat_shape_verdicts():
    ms = load_manifest_shape()
    assert ms.manifest_shape_error({"heartbeat": "efts-heartbeat.json"}) is None
    assert ms.manifest_shape_error({"heartbeat": "sub/efts-heartbeat.json"}) is not None
    assert ms.manifest_shape_error({"heartbeat": ".."}) is not None
    assert ms.manifest_shape_error({"heartbeat": ""}) is not None
    assert ms.manifest_shape_error({"heartbeat": 7}) is not None
    assert ms.manifest_shape_error({"heartbeat_max_age_s": -5}) is not None
    assert ms.manifest_shape_error({"heartbeat_max_age_s": True}) is not None
    assert ms.manifest_shape_error({"heartbeat_max_age_s": 45}) is None


# --- the driver's decision, over a fabricated session root ---


def _run_driver(tmp_path, ca, *, heartbeat_age_s=None, declare=True):
    root = tmp_path / "session"
    run_dir = root / "runs" / RUN_ID
    run_dir.mkdir(parents=True)
    if heartbeat_age_s is not None:
        hb = run_dir / "efts-heartbeat.json"
        hb.write_text("{}")
        when = time.time() - heartbeat_age_s
        os.utime(hb, (when, when))
    source = ca.build_reap_source(
        RUN_ID,
        f"out-{RUN_ID}",
        heartbeat="efts-heartbeat.json" if declare else None,
    )
    payload = root / "reap.py"
    payload.write_text(source)
    chk = subprocess.run(
        [sys.executable, str(payload)], cwd=root, capture_output=True, text=True, timeout=60
    )
    for line in chk.stdout.splitlines():
        if line.startswith("REAPJ "):
            return json.loads(line[6:])
    raise AssertionError(f"no REAPJ line: stdout={chk.stdout!r} stderr={chk.stderr!r}")


def test_driver_holds_on_a_fresh_heartbeat(tmp_path):
    ca = load_colab_actuate(tmp_path)
    verdict = _run_driver(tmp_path, ca, heartbeat_age_s=30)
    assert verdict["held_heartbeat"] is True
    assert verdict["killed"] == []
    assert verdict["verified_gone"] is False
    assert abs(verdict["heartbeat_mtime"] - (time.time() - 30)) < 10


def test_driver_reaps_past_a_stale_heartbeat(tmp_path):
    ca = load_colab_actuate(tmp_path)
    verdict = _run_driver(tmp_path, ca, heartbeat_age_s=3600)
    assert "held_heartbeat" not in verdict
    assert verdict["verified_gone"] is True


def test_driver_reaps_with_no_heartbeat_declared(tmp_path):
    ca = load_colab_actuate(tmp_path)
    verdict = _run_driver(tmp_path, ca, heartbeat_age_s=30, declare=False)
    assert "held_heartbeat" not in verdict
    assert verdict["verified_gone"] is True


def test_driver_respects_a_declared_window(tmp_path):
    ca = load_colab_actuate(tmp_path)
    root = tmp_path / "session"
    run_dir = root / "runs" / RUN_ID
    run_dir.mkdir(parents=True)
    hb = run_dir / "efts-heartbeat.json"
    hb.write_text("{}")
    when = time.time() - 700
    os.utime(hb, (when, when))
    source = ca.build_reap_source(
        RUN_ID, f"out-{RUN_ID}", heartbeat="efts-heartbeat.json", heartbeat_max_age_s=900
    )
    payload = root / "reap.py"
    payload.write_text(source)
    chk = subprocess.run(
        [sys.executable, str(payload)], cwd=root, capture_output=True, text=True, timeout=60
    )
    verdict = next(
        json.loads(ln[6:]) for ln in chk.stdout.splitlines() if ln.startswith("REAPJ ")
    )
    # 700 s old: past the 600 s default, inside the
    # declared 900 s window — the declaration governs.
    assert verdict["held_heartbeat"] is True


# --- the pass's bookkeeping on a held reap ---


def test_pass_stamps_the_record_and_settles_nothing(tmp_path):
    ca = load_colab_actuate(tmp_path)
    state = {
        "venue": SESSION,
        "state": "wedged",
        "sampled_at": SAMPLED_AT,
        "jobs": [
            {
                "run_id": RUN_ID,
                "caller": "lane",
                "root_pid": None,
                "tree_alive": True,
                "cpu_s": 42.0,
                "cpu_delta_s": 0.0,
                "verdict": "wedged",
            }
        ],
    }
    (tmp_path / f"venue-state-{SESSION}.json").write_text(json.dumps(state))
    record = {
        "run_id": RUN_ID,
        "state": "polling",
        "caller": "lane",
        "session": SESSION,
        "remote_out": f"out-{RUN_ID}",
        "started_at": SAMPLED_AT,
        "timeout_s": 21600,
        "heartbeat": "efts-heartbeat.json",
        "last_evidence_at": "2026-11-29T11:00:00+00:00",
    }
    marks = []
    saves = []
    hb_mtime = NOW - 20

    def execute(session, decision, rec):
        return {
            "held_heartbeat": True,
            "heartbeat_mtime": hb_mtime,
            "verified_gone": False,
            "survivors": [11],
            "matched": [11],
            "killed": [],
        }

    report = ca.pass_session(
        SESSION,
        tmp_path,
        now_epoch=NOW,
        seams={
            "load_record": lambda run_id: record,
            "execute_reap": execute,
            "read_state": lambda s, r: (_ for _ in ()).throw(AssertionError("no settle read")),
            "mark_terminal": lambda rec, st, **f: marks.append((st, f)),
            "save_record": lambda rec: saves.append(dict(rec)),
            "now": lambda: "2026-11-29T12:00:00+00:00",
        },
    )
    assert report["reaps"] == [
        {
            "run_id": RUN_ID,
            "action": "reap-held-heartbeat",
            "reason": "wedged",
            "heartbeat_mtime": hb_mtime,
        }
    ]
    assert marks == []
    assert len(saves) == 1
    saved = saves[0]
    assert saved["last_evidence_at"] == "2026-11-29T12:00:00+00:00"
    assert _epoch(saved["heartbeat_at"]) == hb_mtime
    assert saved["state"] == "polling"
