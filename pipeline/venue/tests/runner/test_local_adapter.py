"""The local venue's adapter (sync/runner/local_adapter.py):
the contract surface over the lease core's local legs.

Dummy-first, in the tree's style: the venue module is a
hand-built fake (its primitives keep their own specimens),
the SSH seam is scripted, and no live venue is touched. The
pins: resolve_target's equivalence with both retired twin
chains' cases (the entry's _record_target suite holds the
same five), the read_run / probe vocabulary mappings,
put_file's verified receipt and its failure path, the
extracted launch sequence's receipt, and the adapter's
declared policies.
"""

import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

CARRIED = {"host": "carried.invalid", "user": "agent"}
BOUND = {"host": "bound.invalid", "user": "agent"}
SOLE = {"host": "sole.invalid", "user": "agent"}
TARGET = {"host": "machine.invalid", "user": "agent"}


def load_adapter():
    return load_module("local_adapter_unit", REPO / "sync" / "runner" / "local_adapter.py")


class FakeVenue:
    """The local_venue seam: venue_target resolves only the
    ids in `targets` (a no-id call serves the sole fallback),
    shape_target serves `bound` for the shape id "local",
    and the probe / read legs serve scripted values."""

    def __init__(self, targets=None, bound=None, probe_result=True, reading=None):
        self.targets = targets or {}
        self.bound = bound
        self.probe_result = probe_result
        self.reading = reading or {"reading": "absent"}
        self.ensured = []

    def venue_target(self, repo, target_id=None):
        if target_id is None:
            return SOLE if len(self.targets) == 1 else None
        return self.targets.get(target_id)

    def shape_target(self, repo, shape_id):
        if self.bound is not None and shape_id == "local":
            return ({"id": "local"}, "msi-hx18", self.bound)
        return (None, None, None)

    def probe(self, repo, now_dt=None, target_id=None, shape=None):
        return self.probe_result

    def probe_for_record(self, repo, rec, now_dt=None):
        return self.probe_result

    def read_run_state(self, repo, rec, target=None):
        return self.reading

    def ensure_transport(self, target):
        self.ensured.append(target)
        return True

    def ssh_args(self, repo, target):
        return ["ssh", "agent@machine.invalid"]


# -- resolve_target: the one rule, both twins' cases -------


def test_resolve_carried_target_resolves_directly():
    mod = load_adapter()
    fake = FakeVenue(targets={"msi-hx18": CARRIED}, bound=BOUND)
    rec = {"target": "msi-hx18", "shape": "local"}
    assert mod.resolve_target(REPO, rec, venue=fake) is CARRIED


def test_resolve_unresolvable_carried_id_falls_through_to_shape_binding():
    mod = load_adapter()
    fake = FakeVenue(targets={"msi-hx18": CARRIED}, bound=BOUND)
    rec = {"target": "local", "shape": "local"}
    assert mod.resolve_target(REPO, rec, venue=fake) is BOUND


def test_resolve_unresolvable_carried_id_falls_through_to_sole_target():
    mod = load_adapter()
    fake = FakeVenue(targets={"msi-hx18": SOLE}, bound=None)
    rec = {"target": "local", "shape": "retired-shape"}
    assert mod.resolve_target(REPO, rec, venue=fake) is SOLE


def test_resolve_record_without_target_uses_shape_binding():
    mod = load_adapter()
    fake = FakeVenue(targets={"msi-hx18": CARRIED}, bound=BOUND)
    assert mod.resolve_target(REPO, {"shape": "local"}, venue=fake) is BOUND


def test_resolve_nothing_resolvable_returns_none():
    mod = load_adapter()
    fake = FakeVenue(targets={"a": CARRIED, "b": BOUND}, bound=None)
    rec = {"target": "local", "shape": "retired-shape"}
    assert mod.resolve_target(REPO, rec, venue=fake) is None


# -- probe: the shared verdict vocabulary -------------------


def test_probe_true_maps_to_ok():
    mod = load_adapter()
    adapter = mod.LocalAdapter(repo=REPO, venue=FakeVenue(probe_result=True))
    verdict = adapter.probe()
    assert verdict.live is True and verdict.result == "ok" and verdict.detail == ""


def test_probe_false_maps_to_failed():
    mod = load_adapter()
    adapter = mod.LocalAdapter(repo=REPO, venue=FakeVenue(probe_result=False))
    verdict = adapter.probe()
    assert verdict.live is False and verdict.result == "failed"


def test_probe_none_maps_to_unknown():
    mod = load_adapter()
    adapter = mod.LocalAdapter(repo=REPO, venue=FakeVenue(probe_result=None))
    verdict = adapter.probe()
    assert verdict.live is None and verdict.result == "unknown"


# -- read_run: the tagged reading ---------------------------


def test_read_run_exit_carries_code_finished_and_tail():
    mod = load_adapter()
    reading = {"reading": "exit", "exit_code": 3,
               "finished_at": "2026-11-29T00:00:00+00:00", "output_tail": "boom\n"}
    adapter = mod.LocalAdapter(repo=REPO, venue=FakeVenue(reading=reading))
    out = adapter.read_run({"run_id": "job-20261129T000000Z"})
    assert out.kind == "exit"
    assert out.exit_code == 3
    assert out.finished_at == "2026-11-29T00:00:00+00:00"
    assert out.output_tail == "boom\n"


@pytest.mark.parametrize("kind", ["running", "absent", "unknown"])
def test_read_run_plain_kinds_carry_no_exit_fields(kind):
    mod = load_adapter()
    adapter = mod.LocalAdapter(repo=REPO, venue=FakeVenue(reading={"reading": kind}))
    out = adapter.read_run({"run_id": "job-20261129T000000Z"})
    assert out.kind == kind
    assert out.exit_code is None and out.finished_at is None and out.output_tail == ""


def test_read_run_unrecognized_reading_is_unknown():
    mod = load_adapter()
    adapter = mod.LocalAdapter(repo=REPO, venue=FakeVenue(reading={"reading": "garbled"}))
    assert adapter.read_run({"run_id": "job-20261129T000000Z"}).kind == "unknown"


# -- venue_alive: no absence window on local -----------------


@pytest.mark.parametrize("probe_result,expected", [(True, "present"), (False, "absent-confirmed"), (None, "unknown")])
def test_venue_alive_maps_the_probe_directly(probe_result, expected):
    mod = load_adapter()
    adapter = mod.LocalAdapter(repo=REPO, venue=FakeVenue(probe_result=probe_result))
    assert adapter.venue_alive({"run_id": "job-20261129T000000Z"}) == expected


def test_declared_policies():
    mod = load_adapter()
    adapter = mod.LocalAdapter(repo=REPO, venue=FakeVenue())
    assert adapter.confirmation_reads == 2
    assert adapter.absence_window_s is None


# -- put_file: the verified receipt ---------------------------


class FakeSSH:
    """A scripted adapter _ssh seam: outcomes keyed on the
    remote's step (cat > upload vs sha256sum read-back),
    recording the bytes each call carried."""

    def __init__(self, script=None):
        self.script = {k: list(v) for k, v in (script or {}).items()}
        self.calls = []

    def __call__(self, venue, repo, target, remote, input_bytes=None, timeout=90):
        step = "readback" if remote.startswith("sha256sum") else "upload"
        self.calls.append((step, remote, input_bytes))
        outcomes = self.script.get(step) or []
        outcome = outcomes.pop(0) if outcomes else "ok"
        if isinstance(outcome, tuple):
            return subprocess.CompletedProcess(["ssh"], outcome[0], outcome[1], outcome[2])
        return subprocess.CompletedProcess(["ssh"], 0, b"", b"")


def test_put_file_returns_verified_receipt(monkeypatch):
    mod = load_adapter()
    data = b"payload-bytes"
    digest = hashlib.sha256(data).hexdigest()
    fake = FakeSSH()
    fake.script["readback"] = [(0, f"{digest}  runs/x/f.bin\n".encode(), b"")]
    monkeypatch.setattr(mod, "_ssh", fake)
    adapter = mod.LocalAdapter(repo=REPO, venue=FakeVenue())
    receipt = adapter.put_file(TARGET, "runs/x/f.bin", data)
    assert receipt == {"path": "runs/x/f.bin", "bytes": len(data), "sha256": digest, "verified": True}
    assert fake.calls[0][2] == data


def test_put_file_digest_mismatch_raises_and_issues_no_receipt(monkeypatch):
    mod = load_adapter()
    fake = FakeSSH()
    fake.script["readback"] = [(0, b"0" * 64 + b"  runs/x/f.bin\n", b"")]
    monkeypatch.setattr(mod, "_ssh", fake)
    adapter = mod.LocalAdapter(repo=REPO, venue=FakeVenue())
    with pytest.raises(mod.PutFileError):
        adapter.put_file(TARGET, "runs/x/f.bin", b"payload-bytes")


def test_put_file_upload_failure_raises(monkeypatch):
    mod = load_adapter()
    fake = FakeSSH()
    fake.script["upload"] = [(1, b"", b"no space left")]
    monkeypatch.setattr(mod, "_ssh", fake)
    adapter = mod.LocalAdapter(repo=REPO, venue=FakeVenue())
    with pytest.raises(mod.PutFileError):
        adapter.put_file(TARGET, "runs/x/f.bin", b"payload-bytes")


# -- launch: the extracted sequence's receipt -----------------


def _step_of(remote: str) -> str:
    if "mkdir" in remote:
        return "mkdir"
    if "cat >" in remote:
        return "upload"
    return "launch"


class FakeLaunchSSH:
    def __init__(self, script=None):
        self.script = {k: list(v) for k, v in (script or {}).items()}
        self.calls = []

    def __call__(self, venue, repo, target, remote, input_bytes=None, timeout=90):
        step = _step_of(remote)
        self.calls.append(step)
        outcomes = self.script.get(step) or []
        outcome = outcomes.pop(0) if outcomes else "ok"
        if outcome == "timeout":
            raise subprocess.TimeoutExpired(cmd="ssh", timeout=timeout)
        if step == "launch":
            return subprocess.CompletedProcess(["ssh"], 0, b"launched\n4242\n", b"")
        return subprocess.CompletedProcess(["ssh"], 0, b"", b"")


def test_launch_receipt_carries_root_pid_and_marker(monkeypatch):
    mod = load_adapter()
    fake = FakeLaunchSSH()
    monkeypatch.setattr(mod, "_ssh", fake)
    adapter = mod.LocalAdapter(repo=REPO, venue=FakeVenue())
    rec = {"run_id": "job-20261129T000000Z"}
    receipt = adapter.launch(rec, b"#!/bin/sh\ntrue\n", TARGET, uploads=[("extra.txt", b"x")])
    assert receipt == {"launched": True, "error": None, "root_pid": 4242, "launched_marker": True}
    assert rec["root_pid"] == 4242
    assert fake.calls == ["mkdir", "upload", "upload", "launch"]


def test_launch_retries_a_timed_out_step_under_the_warmup(monkeypatch):
    mod = load_adapter()
    fake = FakeLaunchSSH({"launch": ["timeout", "ok"]})
    monkeypatch.setattr(mod, "_ssh", fake)
    monkeypatch.setattr(mod, "LAUNCH_BACKOFF_S", (0, 0))
    adapter = mod.LocalAdapter(repo=REPO, venue=FakeVenue())
    receipt = adapter.launch({"run_id": "job-20261129T000000Z"}, b"true\n", TARGET)
    assert receipt["launched"] is True
    assert fake.calls == ["mkdir", "upload", "launch", "launch"]


# -- confirm_launch: the footprint verdict --------------------


def test_confirm_launch_footprint_reads_root_pid(monkeypatch):
    mod = load_adapter()
    fake = FakeSSH()
    fake.script["upload"] = [(0, b"KIND=footprint\nPID=4242\n", b"")]
    monkeypatch.setattr(mod, "_ssh", fake)
    adapter = mod.LocalAdapter(repo=REPO, venue=FakeVenue(targets={"msi-hx18": TARGET}, bound=None))
    out = adapter.confirm_launch({"run_id": "job-20261129T000000Z", "target": "msi-hx18"})
    assert out == {"verdict": "footprint", "root_pid": 4242}


def test_confirm_launch_absent_and_unknown(monkeypatch):
    mod = load_adapter()
    fake = FakeSSH()
    fake.script["upload"] = [(0, b"KIND=absent\n", b"")]
    monkeypatch.setattr(mod, "_ssh", fake)
    adapter = mod.LocalAdapter(repo=REPO, venue=FakeVenue(targets={"msi-hx18": TARGET}, bound=None))
    rec = {"run_id": "job-20261129T000000Z", "target": "msi-hx18"}
    assert adapter.confirm_launch(rec) == {"verdict": "absent", "root_pid": None}
    fake.script["upload"] = [(1, b"", b"boom")]
    assert adapter.confirm_launch(rec) == {"verdict": "unknown", "root_pid": None}
