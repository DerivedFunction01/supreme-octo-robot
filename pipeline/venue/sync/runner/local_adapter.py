#!/usr/bin/env python3
"""The local venue's adapter (venue-unification plan, W3):
the contract surface for the local venues, wrapping the
lease core's local legs (sync/lease's local_venue) and the
launch sequence extracted from bin/venue-run's local twin.

The contract's shape types (ProbeResult, RunReading,
AdapterCapabilities) are adapter_contract.py's, loaded
below: package-relative in package context, by file path
when this module is itself loaded by path — the types are
the contract's, in both load forms.

Policy declarations (the contract's adapter-declared fields):
- CONFIRMATION_READS = 2: an exit verdict is believed only
  on a second agreeing read. The double-read itself stays
  in the attach consumer (local_attach) for now; this is
  the adapter's declared policy, not a second implementation.
- ABSENCE_WINDOW_S = None: venue_alive carries no absence
  window on local — one resolved reading is the verdict,
  where Colab's census confirms absence across a window.

Target resolution has ONE home here: resolve_target. The
lease core's local_venue.run_target and the attach leaf's
local_attach.record_target both delegate to it; the chain's
primitives (venue_target / shape_target) stay in the lease
core, and a caller that holds its own venue module (a test's
fake, the attach seams) passes it in.

This module is loadable two ways: as a runner package
module (its production form), and by file path (the lease
core's delegation loads it so) — so its top level is
stdlib-only and the package handles (foundation's REPO and
lease) resolve lazily, inside _default_venue().
"""

import hashlib
import re
import subprocess
import time

def _contract_types():
    """adapter_contract.py (the sibling module), loaded
    package-relative in package context and by file path
    when this module is itself loaded by path — the lease
    core's delegation form, where no package context
    exists. adapter_contract is stdlib-only, so both loads
    are safe; every consumer duck-types the shapes, so the
    two load forms never need class identity."""
    try:
        from . import adapter_contract

        return adapter_contract
    except (ImportError, ValueError):
        import importlib.util
        from pathlib import Path

        spec = importlib.util.spec_from_file_location(
            "venue_adapter_contract", Path(__file__).with_name("adapter_contract.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


_contract = _contract_types()
ProbeResult = _contract.ProbeResult
RunReading = _contract.RunReading
AdapterCapabilities = _contract.AdapterCapabilities


def _bridge_types():
    """surrogate_bridge.py (the sibling module), loaded the
    same two ways as the contract types: it is stdlib-only
    and this module only calls its functions, so the two
    load forms never need identity."""
    try:
        from . import surrogate_bridge

        return surrogate_bridge
    except (ImportError, ValueError):
        import importlib.util
        from pathlib import Path

        spec = importlib.util.spec_from_file_location(
            "venue_surrogate_bridge", Path(__file__).with_name("surrogate_bridge.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


_bridge = _bridge_types()


CONFIRMATION_READS = 2
ABSENCE_WINDOW_S = None

# The launch warmup discipline, carried verbatim from
# bin/venue-run's local twin (launch-path plan, Step 3): a
# launch step that times out retries with bounded backoff
# inside the same fire; only a step that times out on every
# attempt refuses, and its refusal names the warmup.
LAUNCH_ATTEMPTS = 3
LAUNCH_BACKOFF_S = (10, 30)

_RUN_ID_SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class PutFileError(Exception):
    """A put_file upload or its read-back verification
    failed: the bytes on the venue are not proven to be the
    bytes sent, so no receipt is issued."""


def _default_venue():
    """The lease core's local_venue module, resolved lazily:
    the runner package's foundation handle in package
    context; outside it, the lease package already loaded
    in this process (the path-load contexts are all
    lease-initiated: the lease core's own delegation, and
    the entry, which loads the lease package before this
    leaf). Roots come from the spine or a loaded package,
    never from climbing this file's path."""
    try:
        from .foundation import lease

        return lease.local_venue
    except ImportError:
        import sys

        lease_pkg = sys.modules.get("lease")
        if lease_pkg is None:
            raise
        return lease_pkg.local_venue


def _default_repo():
    """The venue tree root from the spine: the runner
    foundation's REPO — directly in package context, or
    from the loaded runner package when this module is
    loaded by path in a process that carries it (the
    entry). Every in-tree construction passes repo
    explicitly; this default is the defensive form."""
    try:
        from .foundation import REPO

        return REPO
    except ImportError:
        import sys

        foundation = sys.modules.get("runner.foundation")
        if foundation is None:
            raise
        return foundation.REPO


def resolve_target(repo, rec: dict, venue=None) -> dict | None:
    """THE target-resolution rule for a local run record:
    the target the record itself carries, else its shape's
    binding, else the venue's only target. A carried id that
    no longer resolves — a record written before its target
    was renamed or the venue split — falls through to the
    same legs rather than ending the chain: the record's
    shape binding names the machine it ran on."""
    if venue is None:
        venue = _default_venue()
    target_id = rec.get("target")
    if isinstance(target_id, str) and target_id:
        target = venue.venue_target(repo, target_id)
        if target is not None:
            return target
    _shape, _tid, target = venue.shape_target(repo, rec.get("shape") or "")
    return target or venue.venue_target(repo)


def _ssh(venue, repo, target: dict, remote: str, input_bytes: bytes | None = None, timeout: int = 90) -> subprocess.CompletedProcess:
    """The local SSH exec form (bin/venue-run's _ssh): the
    lease core's ssh argv for the target, the remote command
    as one argument, bytes on stdin when given."""
    return subprocess.run(
        venue.ssh_args(repo, target) + [remote],
        input=input_bytes, capture_output=True, timeout=timeout)


def _launch_step(step) -> tuple[str | None, bool]:
    """Run one launch step under the warmup discipline.
    Returns (error, timed_out): error is the step's own
    refusal for an answered failure; timed_out marks a step
    that timed out on every attempt. OSError propagates —
    it is not the warmup signature."""
    for attempt in range(LAUNCH_ATTEMPTS):
        try:
            return step(), False
        except subprocess.TimeoutExpired:
            if attempt + 1 < LAUNCH_ATTEMPTS:
                time.sleep(LAUNCH_BACKOFF_S[min(attempt, len(LAUNCH_BACKOFF_S) - 1)])
    return None, True


class LocalAdapter:
    """The local venue's contract implementation, bound to
    one repo and one venue module (the lease core's
    local_venue, or a test's fake of it)."""

    name = "local"
    capabilities = AdapterCapabilities(
        collect_is_noop=True, confirmation_reads=CONFIRMATION_READS,
        ending_semantics="record-only", resume_form="none")
    confirmation_reads = CONFIRMATION_READS
    absence_window_s = ABSENCE_WINDOW_S

    def __init__(self, repo=None, venue=None):
        if venue is None:
            venue = _default_venue()
        if repo is None:
            repo = _default_repo()
        self.repo = repo
        self.venue = venue

    # -- target resolution ---------------------------------

    def resolve_target(self, rec: dict) -> dict | None:
        return resolve_target(self.repo, rec, venue=self.venue)

    # -- probe ----------------------------------------------

    def probe(self, target_id: str | None = None, shape: dict | None = None) -> ProbeResult:
        """The lease core's SSH probe, in the shared verdict
        vocabulary: True -> ok, False -> failed, None (no
        target resolves; liveness unverified) -> unknown.
        The local probe emits ok / failed / unknown only —
        route-blocked is a Colab-side verdict (an egress
        approval), a distinction SSH to a local target
        cannot make."""
        result = self.venue.probe(self.repo, target_id=target_id, shape=shape)
        if result is None:
            return ProbeResult(live=None, result="unknown", detail="no local target resolves")
        if result:
            return ProbeResult(live=True, result="ok")
        return ProbeResult(live=False, result="failed")

    # -- run reads ------------------------------------------

    def read_run(self, rec: dict, target: dict | None = None) -> RunReading:
        """The container tri-state read (local_venue.
        read_run_state) in the contract's tagged form."""
        reading = self.venue.read_run_state(self.repo, rec, target=target)
        kind = reading.get("reading")
        if kind == "exit":
            return RunReading(
                kind="exit",
                exit_code=reading.get("exit_code"),
                finished_at=reading.get("finished_at"),
                output_tail=reading.get("output_tail", ""))
        if kind in ("running", "absent"):
            return RunReading(kind=kind)
        return RunReading(kind="unknown")

    def venue_alive(self, rec: dict) -> str:
        """present | absent-confirmed | unknown (the
        contract's aliveness vocabulary) for the venue a
        record belongs to, from the probe for the record's
        own machine. No absence window on local
        (ABSENCE_WINDOW_S is None): one resolved probe is
        the verdict — False is "absent-confirmed", the
        unreachable-or-unconfigured None is "unknown",
        never a verdict."""
        result = self.venue.probe_for_record(self.repo, rec)
        if result is None:
            return "unknown"
        return "present" if result else "absent-confirmed"

    # -- transport ------------------------------------------

    def ensure_reachable(self, target: dict | None) -> bool:
        """Whether the target's transport answers, starting
        it first when it is down (local_venue.
        ensure_transport)."""
        return self.venue.ensure_transport(target)

    def exec(self, target: dict, remote: str, input_bytes: bytes | None = None, timeout: int = 90) -> subprocess.CompletedProcess:
        return _ssh(self.venue, self.repo, target, remote, input_bytes=input_bytes, timeout=timeout)

    def put_file(self, target: dict, remote_path: str, data: bytes) -> dict:
        """Ship bytes to a venue path over the SSH `cat >`
        form, then verify them: a read-back `sha256sum` of
        the landed file must match the sent bytes' digest.
        Returns the verified receipt {path, bytes, sha256,
        verified: True}; any failure — the upload answering
        non-zero, the read-back failing, a digest mismatch —
        raises PutFileError and issues no receipt. (The
        launch sequence's own upload steps keep their
        standing unverified form until the fan-in adopts
        this verb; the verification is this adapter's one
        behavior change.)"""
        digest = hashlib.sha256(data).hexdigest()
        try:
            r = _ssh(self.venue, self.repo, target, f"cat > {remote_path}", input_bytes=data, timeout=90)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise PutFileError(f"upload to {remote_path} did not answer: {exc}") from exc
        if r.returncode != 0:
            raise PutFileError(
                f"upload to {remote_path} failed: {r.stderr.decode(errors='replace').strip()[-200:]}")
        try:
            v = _ssh(self.venue, self.repo, target, f"sha256sum {remote_path}", timeout=90)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise PutFileError(f"read-back of {remote_path} did not answer: {exc}") from exc
        landed = v.stdout.decode(errors="replace").split(None, 1)[0] if v.returncode == 0 and v.stdout.strip() else ""
        if landed != digest:
            raise PutFileError(
                f"read-back of {remote_path} does not verify: landed sha256 {landed or '<none>'} != sent {digest}")
        return {"path": remote_path, "bytes": len(data), "sha256": digest, "verified": True}

    # -- launch ----------------------------------------------

    def launch(self, rec: dict, script: bytes, target: dict, uploads=(), ssh=None, launch_step=None) -> dict:
        """The local launch sequence — the one home of the
        sequence bin/venue-run's local twin used to carry
        (the fan-in deleted the twin): ship the script and
        launch it detached on the venue, each step under
        the warmup discipline — a step that answered is
        never repeated, so a retry resumes the sequence
        where the timeout fell. The manifest's uploads ride
        as their own steps, between the script upload and
        the launch, each staged under its basename in the
        run dir.

        The receipt carries the launch's stamp facts:
        {launched, error, root_pid, launched_marker} —
        root_pid is also stamped on the record;
        launched_marker names the venue-side .launched
        guard the launch step sets.

        ssh / launch_step inject the step primitives
        (ssh(remote, input_bytes=None, timeout=90) ->
        CompletedProcess; launch_step(step) -> (error,
        timed_out)): the dispatch entry hands in its own
        _ssh / _launch_step bindings, so the primitives the
        envelope launch also consumes stay the bindings
        every caller shares; the defaults are this module's
        own forms."""
        venue, repo = self.venue, self.repo
        base = f"runs/{rec['run_id']}"
        if ssh is None:
            def ssh(remote, input_bytes=None, timeout=90):  # noqa: F811 — the default binding
                return _ssh(venue, repo, target, remote, input_bytes=input_bytes, timeout=timeout)
        if launch_step is None:
            launch_step = _launch_step

        def mkdir() -> str | None:
            r = ssh(f"mkdir -p ~/{base} ~/{base}/tmp", timeout=90)
            if r.returncode != 0:
                return f"venue mkdir failed: {r.stderr.decode(errors='replace').strip()[-200:]}"
            return None

        def upload() -> str | None:
            r = ssh(f"cat > ~/{base}/run.sh", input_bytes=script, timeout=90)
            if r.returncode != 0:
                return f"script upload failed: {r.stderr.decode(errors='replace').strip()[-200:]}"
            return None

        def make_upload(name: str, data: bytes):
            def step() -> str | None:
                r = ssh(f"cat > ~/{base}/{name}", input_bytes=data, timeout=90)
                if r.returncode != 0:
                    return f"upload {name} failed: {r.stderr.decode(errors='replace').strip()[-200:]}"
                return None

            return step

        def launch() -> str | None:
            # Marker-guarded on the venue, exactly as the
            # twin's step: an attempt that timed out
            # client-side may still have started the job,
            # and the retry must confirm that launch — the
            # guard answers "launched" without starting a
            # second copy. The job starts in the background
            # so its pid is stamped to root.pid before the
            # wrapper waits on it; output.log is the job's
            # redirected output, and the exit file lands
            # only when the job finishes. The launch
            # environment: TMPDIR names the run dir's own
            # tmp subdir (a default a job's script may
            # override), and GATE_WORKERS rides from the
            # record's share when the venue-state surface
            # sized it at dispatch; a shard's coordinates
            # ride from its record likewise.
            share = rec.get("share") or {}
            env_prefix = "TMPDIR=$PWD/tmp "
            if share.get("basis") == "state" and share.get("workers"):
                env_prefix += f"GATE_WORKERS={share['workers']} "
            surrogate = rec.get("surrogate") or {}
            if surrogate:
                # The surrogate bridge's launch environment
                # (sync/runner/surrogate_bridge.py): the
                # bridged authd socket in the run dir, the
                # egress proxy retargeted at the bridged
                # port, and the CA variables at the bundle
                # the dispatch staged. The proxy URL is
                # computed here, in the dispatch process —
                # it never rides the record.
                from pathlib import Path

                surrogate_bridge = _bridge

                prox = surrogate_bridge.proxy_url(
                    int(surrogate["port"]),
                    pin_files=[
                        Path.home() / "workspace" / ".local-fwd.env",
                        Path.home() / "workspace" / ".local-fwd-hp-envy.env",
                    ],
                )
                if prox:
                    env_prefix += (
                        f"JARVIS_AUTHD_SOCK=$PWD/{surrogate_bridge.SOCKET_NAME} "
                        f"HTTPS_PROXY={prox} https_proxy={prox} "
                        f"SSL_CERT_FILE=$PWD/{surrogate_bridge.CA_NAME} "
                        f"REQUESTS_CA_BUNDLE=$PWD/{surrogate_bridge.CA_NAME} "
                        f"CURL_CA_BUNDLE=$PWD/{surrogate_bridge.CA_NAME} "
                    )
            if rec.get("shard_parent"):
                env_prefix += (
                    f"SHARD_PARENT={rec['shard_parent']} "
                    f"SHARD_INDEX={rec['shard_index']} "
                    f"SHARD_COUNT={rec['shard_count']} "
                )
            cmd = (
                f"cd ~/{base} && if [ ! -f .launched ]; then touch .launched; "
                f"nohup bash -c '{env_prefix}bash run.sh > output.log 2>&1 & pid=$!; echo $pid > root.pid; wait $pid; echo $? > exit' "
                ">/dev/null 2>&1 & fi; "
                "for i in 1 2 3 4 5 6 7 8 9 10; do [ -s root.pid ] && break; sleep 1; done; "
                "echo launched; cat root.pid 2>/dev/null || true")
            r = ssh(cmd, timeout=90)
            if r.returncode != 0 or b"launched" not in r.stdout:
                return f"launch failed: {r.stderr.decode(errors='replace').strip()[-200:]}"
            for line in r.stdout.decode(errors="replace").splitlines():
                text = line.strip()
                if text.isdigit():
                    rec["root_pid"] = int(text)
                    break
            return None

        steps = [mkdir, upload]
        steps += [make_upload(name, data) for name, data in uploads]
        steps.append(launch)
        for step in steps:
            try:
                err, timed_out = launch_step(step)
            except OSError as exc:
                return {"launched": False, "error": f"venue unreachable: {exc}", "root_pid": rec.get("root_pid"), "launched_marker": False}
            if timed_out:
                return {"launched": False,
                        "error": (f"venue warmup: launch timed out on all {LAUNCH_ATTEMPTS} attempts; "
                                  "the transport was still warming and the venue was not reached — "
                                  "the dispatch may be retried"),
                        "root_pid": rec.get("root_pid"), "launched_marker": False}
            if err is not None:
                return {"launched": False, "error": err, "root_pid": rec.get("root_pid"), "launched_marker": False}
        return {"launched": True, "error": None, "root_pid": rec.get("root_pid"), "launched_marker": True}

    def confirm_launch(self, rec: dict, target: dict | None = None) -> dict:
        """The launch-footprint verdict over the run's venue
        dir, in the sweep's vocabulary: "footprint" (the
        launch landed — the .launched marker, a root.pid, or
        an exit file), "absent" (a readable pass with no
        footprint at all), or "unknown" (the pass itself
        could not be read — never a verdict). Carries the
        root pid when the stamp landed, and the exit code
        when the run already finished."""
        run_id = rec.get("run_id")
        if not isinstance(run_id, str) or not _RUN_ID_SAFE.match(run_id):
            return {"verdict": "unknown", "root_pid": None}
        if target is None:
            target = self.resolve_target(rec)
        if target is None:
            return {"verdict": "unknown", "root_pid": None}
        remote = (
            f'd="$HOME/runs/{run_id}"; '
            'if [ -f "$d/exit" ]; then echo KIND=exit; '
            'echo "CODE=$(cat "$d/exit" 2>/dev/null)"; '
            'echo "PID=$(cat "$d/root.pid" 2>/dev/null)"; '
            'elif [ -f "$d/.launched" ] || [ -s "$d/root.pid" ]; then echo KIND=footprint; '
            'echo "PID=$(cat "$d/root.pid" 2>/dev/null)"; '
            "else echo KIND=absent; fi"
        )
        try:
            r = _ssh(self.venue, self.repo, target, remote, timeout=90)
        except (OSError, subprocess.TimeoutExpired):
            return {"verdict": "unknown", "root_pid": None}
        if r.returncode != 0:
            return {"verdict": "unknown", "root_pid": None}
        lines = r.stdout.decode(errors="replace").splitlines()
        if not lines:
            return {"verdict": "unknown", "root_pid": None}
        fields = {}
        for line in lines[1:]:
            key, sep, value = line.partition("=")
            if sep:
                fields[key] = value.strip()
        pid = None
        try:
            pid = int(fields["PID"]) if fields.get("PID") else None
        except ValueError:
            pid = None
        if lines[0] == "KIND=exit":
            out = {"verdict": "footprint", "root_pid": pid}
            try:
                out["exit_code"] = int(fields["CODE"])
            except (KeyError, ValueError):
                pass
            return out
        if lines[0] == "KIND=footprint":
            return {"verdict": "footprint", "root_pid": pid}
        if lines[0] == "KIND=absent":
            return {"verdict": "absent", "root_pid": None}
        return {"verdict": "unknown", "root_pid": None}
