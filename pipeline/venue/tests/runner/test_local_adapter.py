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

import base64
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


# -- read_file: the two wire forms, one vocabulary --------


class FakeReadSSH:
    """A scripted _ssh seam for read_file, serving a held
    venue file in the read's own wire forms: the probe pass
    answers the size-guarded form (the whole file base64'd
    at or under the module's chunk size, the large report
    above it), and a dd pass answers its byte range
    base64'd. `failures` maps a chunk index to the outcomes
    its attempts serve in order ("timeout", "short",
    "garbled"); `probe_outcome` scripts the probe pass
    ("timeout", or a raw (rc, stdout, stderr) tuple);
    `served` overrides the bytes the chunks carry, apart
    from the bytes the probe reports on."""

    def __init__(self, mod, data=None, served=None, probe_outcome="ok", failures=None):
        self.mod = mod
        self.data = data
        self.served = data if served is None else served
        self.probe_outcome = probe_outcome
        self.failures = {k: list(v) for k, v in (failures or {}).items()}
        self.calls = []

    def __call__(self, venue, repo, target, remote, input_bytes=None, timeout=90):
        if "dd if=" in remote:
            index = int(remote.split("skip=")[1].split(" ")[0])
            self.calls.append(("chunk", index))
            return self._chunk(index)
        self.calls.append(("probe", None))
        return self._probe()

    def _probe(self):
        if self.probe_outcome == "timeout":
            raise subprocess.TimeoutExpired(cmd="ssh", timeout=90)
        if isinstance(self.probe_outcome, tuple):
            rc, out, err = self.probe_outcome
            return subprocess.CompletedProcess(["ssh"], rc, out, err)
        if self.data is None:
            return subprocess.CompletedProcess(["ssh"], 0, b"__VENUE_ABSENT__\n", b"")
        if len(self.data) <= self.mod.READ_CHUNK_BYTES:
            return subprocess.CompletedProcess(["ssh"], 0, base64.b64encode(self.data) + b"\n", b"")
        digest = hashlib.sha256(self.data).hexdigest()
        report = f"__VENUE_LARGE__ {len(self.data)}\n{digest}  runs/x/f\n"
        return subprocess.CompletedProcess(["ssh"], 0, report.encode(), b"")

    def _chunk(self, index):
        outcomes = self.failures.get(index) or []
        if outcomes:
            outcome = outcomes.pop(0)
            if outcome == "timeout":
                raise subprocess.TimeoutExpired(cmd="ssh", timeout=90)
            chunk = self.mod.READ_CHUNK_BYTES
            start = index * chunk
            if outcome == "short":
                return subprocess.CompletedProcess(
                    ["ssh"], 0, base64.b64encode(self.served[start:start + chunk // 2]) + b"\n", b"")
            if outcome == "garbled":
                return subprocess.CompletedProcess(["ssh"], 0, b"!!! not base64 !!!\n", b"")
            raise AssertionError(f"unscripted chunk outcome {outcome!r}")
        chunk = self.mod.READ_CHUNK_BYTES
        start = index * chunk
        return subprocess.CompletedProcess(
            ["ssh"], 0, base64.b64encode(self.served[start:start + chunk]) + b"\n", b"")


def _read_adapter(mod, monkeypatch, fake):
    monkeypatch.setattr(mod, "_ssh", fake)
    return mod.LocalAdapter(repo=REPO, venue=FakeVenue())


_READ_REC = {"run_id": "job-20261201T000000Z"}


def test_read_file_small_file_rides_one_pass(monkeypatch):
    mod = load_adapter()
    data = b"small payload\n"
    fake = FakeReadSSH(mod, data)
    adapter = _read_adapter(mod, monkeypatch, fake)
    assert adapter.read_file(_READ_REC, TARGET, "out.txt") == {"status": "ok", "data": data}
    assert fake.calls == [("probe", None)]


def test_read_file_absent_is_absent(monkeypatch):
    mod = load_adapter()
    fake = FakeReadSSH(mod, None)
    adapter = _read_adapter(mod, monkeypatch, fake)
    assert adapter.read_file(_READ_REC, TARGET, "out.txt") == {"status": "absent"}
    assert fake.calls == [("probe", None)]


def test_read_file_invalid_name_never_calls(monkeypatch):
    mod = load_adapter()
    fake = FakeReadSSH(mod, b"x")
    adapter = _read_adapter(mod, monkeypatch, fake)
    assert adapter.read_file(_READ_REC, TARGET, "../escape")["status"] == "invalid"
    assert adapter.read_file(_READ_REC, TARGET, "/abs/path")["status"] == "invalid"
    assert adapter.read_file(_READ_REC, TARGET, "")["status"] == "invalid"
    assert adapter.read_file({}, TARGET, "out.txt")["status"] == "unknown"
    assert fake.calls == []


def test_read_file_probe_timeout_is_unknown_never_absent(monkeypatch):
    mod = load_adapter()
    fake = FakeReadSSH(mod, b"x", probe_outcome="timeout")
    adapter = _read_adapter(mod, monkeypatch, fake)
    out = adapter.read_file(_READ_REC, TARGET, "out.txt")
    assert out["status"] == "unknown" and "did not answer" in out["error"]


def test_read_file_probe_failure_is_unknown(monkeypatch):
    mod = load_adapter()
    fake = FakeReadSSH(mod, b"x", probe_outcome=(1, b"", b"channel closed"))
    adapter = _read_adapter(mod, monkeypatch, fake)
    out = adapter.read_file(_READ_REC, TARGET, "out.txt")
    assert out["status"] == "unknown" and "channel closed" in out["error"]


def test_read_file_large_reads_in_chunks_and_verifies(monkeypatch):
    mod = load_adapter()
    monkeypatch.setattr(mod, "READ_CHUNK_BYTES", 1024)
    data = bytes(range(256)) * 20  # 5120 bytes: five chunks at the harness scale
    fake = FakeReadSSH(mod, data)
    adapter = _read_adapter(mod, monkeypatch, fake)
    assert adapter.read_file(_READ_REC, TARGET, "hits.jsonl") == {"status": "ok", "data": data}
    assert fake.calls == [("probe", None)] + [("chunk", i) for i in range(5)]


def test_read_file_large_chunk_retry_recovers(monkeypatch):
    mod = load_adapter()
    monkeypatch.setattr(mod, "READ_CHUNK_BYTES", 1024)
    data = bytes(range(256)) * 12
    fake = FakeReadSSH(mod, data, failures={1: ["timeout"], 2: ["garbled"]})
    adapter = _read_adapter(mod, monkeypatch, fake)
    assert adapter.read_file(_READ_REC, TARGET, "hits.jsonl") == {"status": "ok", "data": data}
    assert fake.calls.count(("chunk", 1)) == 2
    assert fake.calls.count(("chunk", 2)) == 2


def test_read_file_large_chunk_exhaustion_is_unknown(monkeypatch):
    mod = load_adapter()
    monkeypatch.setattr(mod, "READ_CHUNK_BYTES", 1024)
    data = bytes(range(256)) * 12
    fake = FakeReadSSH(mod, data, failures={0: ["timeout"] * 3})
    adapter = _read_adapter(mod, monkeypatch, fake)
    out = adapter.read_file(_READ_REC, TARGET, "hits.jsonl")
    assert out["status"] == "unknown"
    assert "chunk 0" in out["error"] and "did not answer" in out["error"]
    # Every attempt spent on the failed chunk; no later
    # chunk was read, and nothing partial was certified.
    assert fake.calls == [("probe", None)] + [("chunk", 0)] * 3


def test_read_file_large_short_chunks_are_unknown(monkeypatch):
    mod = load_adapter()
    monkeypatch.setattr(mod, "READ_CHUNK_BYTES", 1024)
    data = bytes(range(256)) * 12
    fake = FakeReadSSH(mod, data, failures={2: ["short"] * 3})
    adapter = _read_adapter(mod, monkeypatch, fake)
    out = adapter.read_file(_READ_REC, TARGET, "hits.jsonl")
    assert out["status"] == "unknown" and "chunk 2" in out["error"]


def test_read_file_large_digest_mismatch_is_unknown_never_ok(monkeypatch):
    mod = load_adapter()
    monkeypatch.setattr(mod, "READ_CHUNK_BYTES", 1024)
    reported = bytes(range(256)) * 12
    served = bytes(reversed(range(256))) * 12
    fake = FakeReadSSH(mod, reported, served=served)
    adapter = _read_adapter(mod, monkeypatch, fake)
    out = adapter.read_file(_READ_REC, TARGET, "hits.jsonl")
    assert out["status"] == "unknown" and "does not verify" in out["error"]


def test_read_file_large_report_unparseable_is_unknown(monkeypatch):
    mod = load_adapter()
    fake = FakeReadSSH(mod, b"x", probe_outcome=(0, b"__VENUE_LARGE__ banana\n", b""))
    adapter = _read_adapter(mod, monkeypatch, fake)
    out = adapter.read_file(_READ_REC, TARGET, "hits.jsonl")
    assert out["status"] == "unknown" and "did not parse" in out["error"]
    assert fake.calls == [("probe", None)]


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


def test_launch_redrive_clears_the_prior_launchs_artifacts_first(monkeypatch):
    mod = load_adapter()
    fake = FakeLaunchSSH()
    remotes = []

    def recording(venue, repo, target, remote, input_bytes=None, timeout=90):
        remotes.append(remote)
        return fake(venue, repo, target, remote, input_bytes=input_bytes, timeout=timeout)

    monkeypatch.setattr(mod, "_ssh", recording)
    adapter = mod.LocalAdapter(repo=REPO, venue=FakeVenue())
    rec = {"run_id": "job-20261129T000000Z"}
    receipt = adapter.launch(rec, b"true\n", TARGET, redrive=True)
    assert receipt["launched"] is True
    # The clear runs before the mkdir/upload/launch spine:
    # without it the launch step's .launched guard would
    # answer over the old run and start nothing.
    base = "runs/job-20261129T000000Z"
    assert remotes[0] == (f"rm -f ~/{base}/exit "
                          f"~/{base}/.launched "
                          f"~/{base}/root.pid")
    assert "mkdir -p" in remotes[1]
    assert len(remotes) == 4


def test_launch_without_redrive_never_clears(monkeypatch):
    mod = load_adapter()
    fake = FakeLaunchSSH()
    remotes = []

    def recording(venue, repo, target, remote, input_bytes=None, timeout=90):
        remotes.append(remote)
        return fake(venue, repo, target, remote, input_bytes=input_bytes, timeout=timeout)

    monkeypatch.setattr(mod, "_ssh", recording)
    adapter = mod.LocalAdapter(repo=REPO, venue=FakeVenue())
    receipt = adapter.launch({"run_id": "job-20261129T000000Z"}, b"true\n", TARGET)
    assert receipt["launched"] is True
    assert "mkdir -p" in remotes[0]
    assert not any(remote.startswith("rm -f") for remote in remotes)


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
