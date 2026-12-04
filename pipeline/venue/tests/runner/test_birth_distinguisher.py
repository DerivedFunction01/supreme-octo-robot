"""The birth face: a starting record whose claiming
launcher is provably dead settles launch-lost on its
birth stamps alone.

The specimen class (2026-12-04): foreground fires killed
after the claim but before any launch stamp landed —
killed by a bounded firing context's cleanup during a
minutes-long pre-acquire stretch — froze at "starting"
carrying no pid, no form, no deadline: indistinguishable
from a machinery freeze, reachable only by the
stale-starting clock's two-hour time proxy behind a venue
session read. The claim now stamps the birth face
(birth_pid / birth_form, records.claim_first_save), and
birth.launch_lost decides the class on pid evidence
alone, at any record age. The negative specimens are the
boundaries: a live launcher is healthy at any age (the
pre-acquire stretch is legitimately minutes long), a
daemonize record is claims' classes' alone, a record
past any launch stamp is the reconciles', a shard set's
parent is driven by its set, and a pre-change record
carrying no birth stamps is never decided here. These
pins drive birth.py against a stub foundation rooted in
a tmp dir, test_claims' loader shape.
"""

import json
import os
import subprocess as sp
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

PKG = "runner_birth_unit"
STARTED = "2026-12-04T16:23:41+00:00"


def load_birth(runs: Path, var: Path):
    os.environ["VENUE_RUNNER_VAR"] = str(var)
    package = types.ModuleType(PKG)
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules[PKG] = package
    foundation = types.ModuleType(f"{PKG}.foundation")
    foundation.REPO = REPO
    foundation.RUNS = runs
    foundation.now = lambda: STARTED
    foundation.epoch = lambda v: datetime.fromisoformat(str(v)).timestamp() if v else None
    foundation.VENUE = "test-venue"
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    sys.modules[f"{PKG}.foundation"] = foundation
    load_module(f"{PKG}.records", REPO / "sync" / "runner" / "records.py", register=True)
    load_module(f"{PKG}.claims", REPO / "sync" / "runner" / "claims.py", register=True)
    return load_module(f"{PKG}.birth", REPO / "sync" / "runner" / "birth.py", register=True)


def _dead_pid() -> int:
    p = sp.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def _plant(runs: Path, rec: dict) -> None:
    runs.mkdir(parents=True, exist_ok=True)
    (runs / f"{rec['run_id']}.json").write_text(json.dumps(rec))


def _read(runs: Path, run_id: str) -> dict:
    return json.loads((runs / f"{run_id}.json").read_text())


def _starting(run_id: str, **over) -> dict:
    rec = {"run_id": run_id, "job": "job", "venue": "colab", "state": "starting",
           "started_at": STARTED, "birth_form": "foreground", "birth_pid": _dead_pid()}
    rec.update(over)
    return rec


def test_launch_lost_decides_on_the_birth_face_alone(tmp_path):
    """The azure2 shape, seconds old: starting, no launch
    stamps, no session, a foreground birth whose pid is
    provably dead. The time proxy cannot fire at this
    age — only the birth face decides it, and it does."""
    birth = load_birth(tmp_path / "runs", tmp_path / "var")
    assert birth.launch_lost(_starting("job-20261204T162341Z"))


def test_launch_lost_negative_specimens(tmp_path):
    """Every boundary of the class, one record each: a
    live birth pid (healthy at any age); the daemonize
    form (its birth pid is the parent's, dead by design —
    claims' classes govern it); a daemon child stamp
    riding the record; any launch stamp landed
    (launch_at, launch_confirmed_at, session — the
    launch began, and its truth is the reconciles'); a
    shard set's parent (driven by its set, its submitter
    dead by design); a non-starting state; a malformed
    birth pid (not a dead process, an undecidable one);
    and the pre-change record, carrying no birth stamps
    at all — the time proxy remains its only verdict."""
    birth = load_birth(tmp_path / "runs", tmp_path / "var")
    assert not birth.launch_lost(_starting("job-live", birth_pid=os.getpid()))
    assert not birth.launch_lost(_starting("job-daemonize", birth_form="daemonize"))
    assert not birth.launch_lost(_starting("job-daemon-child", daemon_child_pid=_dead_pid()))
    assert not birth.launch_lost(_starting("job-launch-at", launch_at=STARTED))
    assert not birth.launch_lost(_starting("job-confirmed", launch_confirmed_at=STARTED))
    assert not birth.launch_lost(_starting("job-session", session="some-session"))
    assert not birth.launch_lost(_starting("job-shard-parent", shard_run_ids=["job-1", "job-2"]))
    assert not birth.launch_lost(_starting("job-claiming", state="claiming"))
    assert not birth.launch_lost(_starting("job-malformed", birth_pid="424242"))
    pre_change = {"run_id": "job-pre-change", "job": "job", "venue": "colab",
                  "state": "starting", "started_at": STARTED}
    assert not birth.launch_lost(pre_change)


def test_settle_launch_losts_closes_only_the_birth_lost(tmp_path):
    """The standing pass over the store: the birth-lost
    record terminalizes failed / launch-lost naming its
    dead pid and form, classified with the never-ran
    causes; its live-birth and pre-change neighbours in
    the same store stand untouched."""
    runs = tmp_path / "runs"
    birth = load_birth(runs, tmp_path / "var")
    dead = _starting("job-20261204T162341Z")
    _plant(runs, dead)
    _plant(runs, _starting("job-live", birth_pid=os.getpid()))
    _plant(runs, {"run_id": "job-pre-change", "job": "job", "venue": "colab",
                  "state": "starting", "started_at": STARTED})
    findings = birth.settle_launch_losts()
    assert [f["run_id"] for f in findings] == ["job-20261204T162341Z"]
    assert "birth-lost" in findings[0]["action"]
    rec = _read(runs, "job-20261204T162341Z")
    assert rec["state"] == "failed"
    assert rec["launch_lost"] is True
    assert rec["outcome_class"] == "launch"
    assert str(dead["birth_pid"]) in rec["error"]
    assert "foreground" in rec["error"]
    assert _read(runs, "job-live")["state"] == "starting"
    assert _read(runs, "job-pre-change")["state"] == "starting"
