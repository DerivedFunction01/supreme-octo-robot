"""Batch B2: the Colab dispatch's parity ports (venue
parity census rows 1.19, 2.6, 2.8, 2.14).

Four local-leg features the Colab leg lacked:

- Saturation refusal (1.19): the local entry refuses a
  dispatch to a saturated venue at dispatch time. The
  Colab front end already read the fleet's state file and
  a pin's in its preflight leg, but the acquire may adopt
  or create a session neither names — the port reads the
  ACQUIRED session's own state file after the acquire,
  before the launch window, and closes the record failed
  with the refusal named. A stale or absent file refuses
  nothing.
- The venue stamp (2.6): the Colab birth constructed its
  record with no venue and leaned on records._prepare's
  setdefault — the default that stamped this package's
  identity onto a daemonize claim built for the local
  venue (peel4). The birth literal now stamps "colab"
  explicitly, as the local birth stamps "local".
- The uploads stamp (2.14): local births stamp
  rec["uploads"] (the shipped basenames); the Colab
  upload window stamped none. The window now accounts
  every file it ships, in shipped order, and the launch
  save stamps the list.
- GATE_WORKERS (2.8, env half): the share was recorded
  on the Colab record but never reached the run
  environment — the dispatch's own comment named the
  missing env seam. The spawn now carries GATE_WORKERS
  from the record's share when the venue-state surface
  sized it (basis "state"), the local launch's condition
  and value.

The dispatch pins drive dispatch.launch against a stub
foundation with the real records / claims / manifest /
venue_actuate leaves and a stubbed acquire + execute;
the execute pins drive execute.execute with stubbed
launch / reader / pull leaves and a fake colab that
captures the launcher file it is handed.
"""

import json
import subprocess
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

STARTED = "2026-12-01T07:18:21+00:00"
SESSION = "b2-session"
JOB = "b2-job"


def _epoch(value):
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


class StubLease:
    """The lease seams dispatch consults on the plain
    launch path: shape / caller resolution, the config's
    lease switch, the shape catalog, and the job touch."""

    def default_shape(self, repo):
        return "cpu-highram"

    def caller_claim_error(self, repo, flag=None, env=None):
        return None

    def resolve_caller(self, repo, flag=None, env=None):
        return flag or "test-caller"

    def load_config(self, repo):
        return {"enabled": True}

    def catalog_shapes(self, repo, colab):
        return {"cpu-highram": {"cores": 4}}

    def touch_job(self, repo, run_id):
        pass

    def finish_job(self, repo, run_id):
        pass

    def append_launch_outcome(self, repo, session, kind, ok, detail):
        pass


def load_dispatch(repo_root: Path, execute_calls: list, session: str = SESSION):
    """dispatch + its real records / claims / entry /
    manifest / venue_actuate leaves under a stub package:
    the foundation rooted at the tmp repo, inert stubs for
    the sibling leaves the plain path hands off to
    (execute, launch setup, pull normalize, replace's
    acquire)."""
    package = types.ModuleType("runner_b2_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_b2_unit"] = package
    foundation = types.ModuleType("runner_b2_unit.foundation")
    foundation.REPO = repo_root
    foundation.RUNS = repo_root / "results" / "runs"
    foundation.JOBS = repo_root / "adapters" / "colab" / "jobs"
    foundation.LOCAL_JOBS = repo_root / "adapters" / "local" / "jobs"
    foundation.TOKEN = repo_root / "token"
    foundation.VENUE = "colab"
    foundation.now = lambda: STARTED
    foundation.epoch = _epoch
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    foundation.colab = lambda *a, **k: subprocess.CompletedProcess(a, 0, "usage", "")
    foundation.lease = StubLease()
    foundation.mirror = lambda op: None
    foundation.repo_registry = None
    sys.modules["runner_b2_unit.foundation"] = foundation

    def acquire_session(rec, shape_id, caller, pin_session, window_floor_s, resume):
        return {"action": "adopted", "record": {"session": session}}

    def close_launch_failure(rec, error, leg):
        # The real helper's semantics over this harness's
        # real records leaf, resolved at call time (the
        # stub registers before records loads): the record
        # closes failed through mark_terminal and stamps
        # its consumption in the same act — the dispatch's
        # error return to its launching caller is the
        # delivery.
        records = sys.modules["runner_b2_unit.records"]
        records.mark_terminal(rec, "failed", error=error)
        records.stamp_consumption(
            rec,
            f"closed by venue-runner: launch failure delivered to caller "
            f"{rec.get('caller')} at dispatch; no payload ran "
            f"(outcome_class {rec.get('outcome_class') or 'launch'}; leg: {leg})",
            collector=rec.get("caller"))

    for leaf, attrs in (
        ("execute", {"execute": lambda ctx: execute_calls.append(ctx) or 0,
                     "close_launch_failure": close_launch_failure}),
        ("launch", {"build_seed_ctx": lambda *a: (None, None), "orphan_notes": lambda *a: [], "transport_setup": lambda rec, job, seed_ctx: ({"kind": "bundle"}, None, None)}),
        ("pull", {"normalize_manifest_outputs": lambda job: None}),
        ("replace", {"acquire_session": acquire_session, "record_pin": lambda rec: None}),
    ):
        stub = types.ModuleType(f"runner_b2_unit.{leaf}")
        for name, value in attrs.items():
            setattr(stub, name, value)
        sys.modules[f"runner_b2_unit.{leaf}"] = stub
    # The real leaves re-load and re-register on every call:
    # records and venue_actuate bind the stub foundation at
    # import, so a copy left in sys.modules by an earlier
    # load would read and write an earlier test's repo.
    for leaf in ("records", "manifest_shape", "venue_actuate", "entry_dispatch", "claims"):
        load_module(f"runner_b2_unit.{leaf}", REPO / "sync" / "runner" / f"{leaf}.py", register=True)
    return load_module("runner_b2_unit.dispatch", REPO / "sync" / "runner" / "dispatch.py", register=True)


def _plant_job(repo_root: Path):
    job_dir = repo_root / "adapters" / "colab" / "jobs" / JOB
    job_dir.mkdir(parents=True, exist_ok=True)
    manifest = {"name": JOB, "venue": "colab",
                "script": f"adapters/colab/jobs/{JOB}/run.sh", "uploads": [],
                "shape": "cpu-highram", "timeout": 180}
    (job_dir / "job.json").write_text(json.dumps(manifest))
    (job_dir / "run.sh").write_text("#!/bin/sh\n")
    (repo_root / "token").write_text("x")


def _plant_state(var_dir: Path, key: str, state: dict):
    var_dir.mkdir(parents=True, exist_ok=True)
    (var_dir / f"venue-state-{key}.json").write_text(json.dumps(state))


def _state(state_name: str, sampled_at: str, venue: str = SESSION) -> dict:
    return {"venue": venue, "state": state_name, "pids_current": 64,
            "pids_capacity": 64, "sampled_at": sampled_at}


def _fresh() -> str:
    return datetime.now(timezone.utc).isoformat()


def _only_record(repo_root: Path) -> dict:
    files = list((repo_root / "results" / "runs").glob("*.json"))
    assert len(files) == 1, files
    return json.loads(files[0].read_text())


def _launch(tmp_path, monkeypatch, execute_calls):
    repo_root = tmp_path / "repo"
    _plant_job(repo_root)
    monkeypatch.setenv("VENUE_RUNNER_VAR", str(tmp_path / "var"))
    monkeypatch.delenv("VENUE_RUN_SESSION", raising=False)
    monkeypatch.delenv("VENUE_CALLER", raising=False)
    monkeypatch.delenv("VENUE_RUN_DAEMON_CHILD", raising=False)
    dispatch = load_dispatch(repo_root, execute_calls)
    return dispatch, repo_root


# --- (1) saturation refusal on the acquired session ---


def test_saturated_acquired_session_refuses_before_the_launch_window(tmp_path, monkeypatch, capsys):
    """The acquired session's own state file reads fresh
    saturated: the launch refuses before execute, the
    record the birth already wrote closes failed, and the
    refusal names the state and its table. The fleet file
    is absent throughout — the preflight leg cannot be
    the refuser; only the post-acquire leg reads this
    file."""
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    _plant_state(tmp_path / "var", SESSION, _state("saturated", _fresh()))
    rc = dispatch.launch([JOB])
    assert rc == 1
    assert execute_calls == []
    out = json.loads(capsys.readouterr().out)
    assert out["state"] == "failed"
    rec = _only_record(repo_root)
    assert rec["state"] == "failed"
    assert "saturated" in rec["error"]
    assert SESSION in rec["error"]
    assert out["error"] == rec["error"]


def test_healthy_acquired_session_state_launches(tmp_path, monkeypatch):
    execute_calls = []
    dispatch, _repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    _plant_state(tmp_path / "var", SESSION, _state("advancing", _fresh()))
    assert dispatch.launch([JOB]) == 0
    assert len(execute_calls) == 1


def test_absent_or_stale_acquired_session_state_launches(tmp_path, monkeypatch):
    """No state file at all, and a saturated file two
    hours stale: the surface's silence and its stale word
    are both no verdict — the launch proceeds."""
    execute_calls = []
    dispatch, _repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    assert dispatch.launch([JOB]) == 0
    assert len(execute_calls) == 1

    execute_calls2 = []
    dispatch2, _repo_root2 = _launch(tmp_path / "second", monkeypatch, execute_calls2)
    _plant_state(tmp_path / "second" / "var", SESSION,
                 _state("saturated", "2026-12-01T00:00:00+00:00"))
    monkeypatch.setenv("VENUE_RUNNER_VAR", str(tmp_path / "second" / "var"))
    assert dispatch2.launch([JOB]) == 0
    assert len(execute_calls2) == 1


# --- (2) the venue stamp at the birth construction ---


def test_birth_constructs_the_record_with_its_venue(tmp_path, monkeypatch):
    """The claim seam is replaced with a capture, so the
    dict asserted is the birth construction itself —
    before records._prepare could default anything onto
    it. The key stands in the construction, stamped
    explicitly, as the local birth stamps "local"."""
    execute_calls = []
    dispatch, _repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    captured = {}

    def fake_claim(rec):
        captured.update(rec)
        return rec["run_id"]

    dispatch.claim_first_save = fake_claim
    assert dispatch.launch([JOB]) == 0
    assert captured["venue"] == "colab"


# --- execute: (3) the uploads stamp, (4) GATE_WORKERS ---


class FakeColab:
    """The launch exec's fake: captures the launcher file
    it is handed, answers the seed apply for a seed file,
    and prints the launched form (with a root pid) for the
    launch file."""

    def __init__(self):
        self.launcher_texts = []

    def __call__(self, *argv, timeout=None):
        assert argv[0] == "exec", argv
        path = Path(argv[argv.index("-f") + 1])
        if path.name.startswith("seed-"):
            return subprocess.CompletedProcess(argv, 0, '{"applied": true, "tree": "tree123"}\n', "")
        self.launcher_texts.append(path.read_text())
        return subprocess.CompletedProcess(argv, 0, "root_pid=4321\nlaunched\n", "")


def load_execute(repo_root: Path, colab) -> tuple:
    package = types.ModuleType("runner_b2_exec_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_b2_exec_unit"] = package
    foundation = types.ModuleType("runner_b2_exec_unit.foundation")
    foundation.REPO = repo_root
    foundation.colab = colab
    foundation.lease = StubLease()
    foundation.mirror = lambda op: None
    foundation.now = lambda: STARTED
    sys.modules["runner_b2_exec_unit.foundation"] = foundation
    saves = []

    def save_record(rec):
        saves.append(json.loads(json.dumps(rec)))

    for leaf, attrs in (
        ("launch", {
            "build_launch_stamp": lambda remote_script, remote_out, job_args, run_id: "STAMP",
            "drive_branch_window": lambda *a, **k: None,
            "ensure_run_dir": lambda session, run_id, **k: None,
            "rewrite_upload_args": lambda args, names, run_id: list(args),
            "run_upload_dir": lambda run_id: f"runs/{run_id}",
            "stamp_transport_span": lambda rec: None,
            "upload_one": lambda session, src, dest_name, tag, remote_dir=None, **k: None,
            "upload_seed_files": lambda session, seed_ctx, run_id, **k: None,
        }),
        ("pull", {"finalize_run": lambda *a, **k: (0, {"state": "complete"}), "pull_outputs": lambda *a: None}),
        ("reader", {
            "_absence_grace_s": lambda: 0,
            "_launch_age_s": lambda rec: 0,
            "read_reader": lambda session, reader, timeout: ({"job_pids": [4321]}, None),
            "register_poll_failure": lambda *a, **k: "ok",
            "write_reader": lambda run_id, remote_out, outputs: "reader",
        }),
        ("records", {
            "mark_terminal": lambda rec, state, **kw: rec.update(state=state),
            "save_record": save_record,
            "stamp_collector": lambda rec, caller: None,
            "stamp_consumption": lambda rec, note, **kw: False,
        }),
        ("warnings", {"name_warnings": lambda *a: None}),
    ):
        stub = types.ModuleType(f"runner_b2_exec_unit.{leaf}")
        for name, value in attrs.items():
            setattr(stub, name, value)
        sys.modules[f"runner_b2_exec_unit.{leaf}"] = stub
    execute_mod = load_module("runner_b2_exec_unit.execute", REPO / "sync" / "runner" / "execute.py", register=True)
    return execute_mod, saves


def _execute_ctx(tmp_path, share, seed_ctx=None):
    repo_root = tmp_path / "repo"
    (repo_root / "var").mkdir(parents=True, exist_ok=True)
    job_dir = tmp_path / "job"
    job_dir.mkdir(parents=True, exist_ok=True)
    (job_dir / "payload.py").write_text("print('hi')\n")
    (job_dir / "data.bin").write_bytes(b"data")
    job = {"script": "payload.py", "manifest_dir": str(job_dir),
           "uploads": ["data.bin"], "outputs": [], "args": [], "timeout": 60}
    rec = {"run_id": "b2-job-20261201T000000Z", "job": "b2-job", "state": "starting",
           "transport": {}, "share": share, "caller": "test-caller", "bundle_seed": {}}
    ctx = {"job_name": "b2-job", "job": job, "run_id": rec["run_id"], "rec": rec,
           "session": SESSION, "shape": {}, "seed_ctx": seed_ctx, "branch_ctx": None,
           "transport": {"kind": "bundle"}, "usage_before": "", "extra_args": [],
           "detach_flag": True, "use_lease": True}
    return repo_root, ctx, rec


def test_launch_stamps_uploads_and_carries_gate_workers(tmp_path, capsys):
    """One confirmed detached launch: the record's uploads
    are the window's shipped basenames in shipped order
    (script, then the manifest upload), the share stamp
    still lands on the record, and the launcher the exec
    is handed carries GATE_WORKERS with the share's value
    in the spawn's environment."""
    colab = FakeColab()
    repo_root, ctx, _rec = _execute_ctx(
        tmp_path, {"workers": 3, "basis": "state", "free_fraction": 0.75})
    execute_mod, saves = load_execute(repo_root, colab)
    assert execute_mod.execute(ctx) == 0
    capsys.readouterr()
    final = saves[-1]
    assert final["uploads"] == ["data.bin"]
    assert final["share"]["workers"] == 3
    assert len(colab.launcher_texts) == 1
    assert "_env['GATE_WORKERS'] = '3'" in colab.launcher_texts[0]
    assert "env=_env" in colab.launcher_texts[0]


def test_no_gate_workers_when_the_surface_did_not_size_the_share(tmp_path, capsys):
    """A share recorded without a state sizing (basis
    "no-state") stamps nothing into the environment —
    the launcher keeps its unadorned form — while the
    uploads stamp still lands."""
    colab = FakeColab()
    repo_root, ctx, _rec = _execute_ctx(
        tmp_path, {"workers": None, "basis": "no-state", "free_fraction": None})
    execute_mod, saves = load_execute(repo_root, colab)
    assert execute_mod.execute(ctx) == 0
    capsys.readouterr()
    assert saves[-1]["uploads"] == ["data.bin"]
    assert "GATE_WORKERS" not in colab.launcher_texts[0]
    assert "env=_env" not in colab.launcher_texts[0]


def test_seed_window_uploads_extend_the_stamp(tmp_path, capsys):
    """A seeded launch's stamp carries the seed window's
    files after the script and the manifest upload, in
    shipped order: the bundle, its manifest, the apply
    script, and the argv module."""
    colab = FakeColab()
    seed_ctx = {"bundle_path": tmp_path / "bundle.tar",
                "manifest": {"tree": "tree123"}, "dest": "dest", "clone_url": "unused"}
    repo_root, ctx, _rec = _execute_ctx(
        tmp_path, {"workers": None, "basis": "no-state", "free_fraction": None},
        seed_ctx=seed_ctx)
    execute_mod, saves = load_execute(repo_root, colab)
    assert execute_mod.execute(ctx) == 0
    capsys.readouterr()
    assert saves[-1]["uploads"] == [
        "data.bin", "bundle.tar", "bundle.tar.manifest.json",
        "apply_bundle_remote.py", "argv.py"]
