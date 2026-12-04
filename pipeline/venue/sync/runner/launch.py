#!/usr/bin/env python3
"""The launch path's front end: verified pre-launch uploads,
and the orphan notes an acquire refusal prints (E1, runner
half) so a refusal names the state that may have caused it.
"""

import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path

from .foundation import (
    PLATFORM_ARGV,
    REPO,
    colab,
    json_object_from_output,
    lease,
    transfer,
)
from .manifest_shape import parse_transport, transport_error
from .upload_window import channel_stall_error, degraded_gate, upload_budget_s

# Pre-launch uploads above this size move through the chunked
# transfer (which verifies the whole-file hash) instead of the
# plain upload: the single-file ceiling the fs tools enforce.
UPLOAD_CHUNK_THRESHOLD_BYTES = 50 * 1024 * 1024

# The plain upload's timeout, size-scaled (improvement
# commissioned from a fleet datum: in a dead
# channel window, three launches each burned the flat 600 s
# before failing — a dead channel should confess at the pace
# the file's size prices, not at the largest payload's
# budget). The scale assumes a live channel moves at least
# ~8 KB/s (below the worst degraded-but-working rate measured
# that night, ~12 KB/s), floored so a small file still gets a
# real attempt, capped so the largest plain files keep the
# budget they have always had. Only the confession speed
# changes: the attempt stays single, the verify probe still
# gates execution, and the failure still names its stage.
UPLOAD_TIMEOUT_FLOOR_S = 120
UPLOAD_TIMEOUT_CAP_S = 600
UPLOAD_ASSUMED_MIN_BPS = 8192


def _upload_timeout_s(size_bytes: int) -> int:
    # The floor is env-tunable for the reason the probe's
    # timeout is (VENUE_RUN_PROBE_TIMEOUT_S precedent): tests
    # shrink it to watch a dead channel confess quickly.
    floor = int(os.environ.get("VENUE_RUN_UPLOAD_FLOOR_S", str(UPLOAD_TIMEOUT_FLOOR_S)))
    scaled = size_bytes // UPLOAD_ASSUMED_MIN_BPS
    return max(floor, min(UPLOAD_TIMEOUT_CAP_S, scaled))


def run_upload_dir(run_id: str) -> str:
    """The run's remote upload directory, relative to the
    session root: runs/<run_id> (branch transport plan,
    Step 5). Every pre-launch upload of a run lands inside
    it. The bare /content/<basename> slot it replaces was
    one per session, so two launches to one session
    overwrote each other's same-named uploads between
    upload and launch — the mislanding class the per-session
    launch lock serialized the whole upload→launch window
    against. A directory keyed by the run id (claimed unique
    at the record's first save; a resume re-enters its own
    run's directory) makes the bytes a run launches on its
    own by construction, and consumers resolve them from
    it: the runner rewrites manifest args naming an upload
    (rewrite_upload_args), shell_job resolves its --script
    against it and exports it as $SHELL_JOB_UPLOADS, and
    the runner script itself lands inside it, so a job
    script's imports of uploaded modules resolve its own
    run's copies. Like the per-run out dir, it is never
    cleaned mid-session; it dies with the session."""
    return f"runs/{run_id}"


def _ensure_remote_dirs(session: str, run_id: str, rels: list[str], tag: str) -> str | None:
    """Create remote directories under the session root
    before uploads land in them: an upload into a directory
    that does not exist fails on the far side (the
    kit-install precedent), and the plain upload carries no
    far-side mkdir of its own. A failure is a launch failure
    at this named stage, never a missing file discovered
    inside the job. The script addresses the session root
    the transfer layer's way (BASE: /content on a real VM,
    the working dir under the fake CLI). Returns an error
    string, or None.

    The create rides a bounded retry (the upload verify
    probe's discipline, env-tunable the same way:
    VENUE_RUN_DIR_ATTEMPTS / VENUE_RUN_DIR_BACKOFF_S). The
    diagnosed failure (VENUE DEFECT 2, leg b): the exec rides
    the CLI's HTTP transport to the session's exec proxy, and
    that transport's read timeout (~10 s, inside the CLI —
    no constant in this repo owns it; the repo-side bounds are
    the kernel --timeout 120 below and the subprocess bound)
    fires under proxy load while the session is healthy, so a
    single attempt turned a transient stall into a dead
    launch. A stall signature — a subprocess timeout, a
    timeout in the call's output, or an unreadable response —
    retries; a real far-side failure returns at once. The
    create is idempotent (makedirs exist_ok, and nothing else
    writes into the directory before this returns — uploads
    gate on it), so a timed-out attempt that landed far-side
    completes on the retry instead of poisoning it."""
    names = ", ".join(rels)
    script = REPO / "var" / f"{tag}-{run_id}.py"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(
        "import json, os\n"
        "BASE = '/content' if os.getcwd() == '/content' else os.getcwd()\n"
        + "".join(
            f"os.makedirs(os.path.join(BASE, {rel!r}), exist_ok=True)\n" for rel in rels
        )
        + "print(json.dumps({'ok': True}))\n"
    )
    attempts = max(1, int(os.environ.get("VENUE_RUN_DIR_ATTEMPTS", "3")))
    backoff = float(os.environ.get("VENUE_RUN_DIR_BACKOFF_S", "10"))
    error = None
    for attempt in range(attempts):
        if attempt:
            time.sleep(backoff * attempt)
        try:
            r = colab("exec", "-s", session, "--timeout", "120", "-f", str(script), timeout=300)
        except subprocess.TimeoutExpired:
            error = f"run dir: creating {names} timed out"
            continue
        ok = False
        try:
            landed = json_object_from_output(r.stdout)
            ok = isinstance(landed, dict) and bool(landed.get("ok"))
        except ValueError:
            ok = False
        if r.returncode == 0 and ok:
            return None
        error = f"run dir: creating {names} failed (rc {r.returncode}): {(r.stderr or r.stdout).strip()[-300:]}"
        if r.returncode != 0 and "timeout" not in ((r.stderr or "") + (r.stdout or "")).casefold():
            return error
    return error


def ensure_run_dir(session: str, run_id: str) -> str | None:
    """Create the run's remote upload directory before its
    first upload (see _ensure_remote_dirs)."""
    return _ensure_remote_dirs(session, run_id, [run_upload_dir(run_id)], "run-dir")


def ensure_run_subdirs(session: str, run_id: str, subdirs: list[str]) -> str | None:
    """Create subdirectories of the run's upload directory
    (the grouped envelope's per-job dirs) under the same
    discipline as the run dir's own create: a staged upload
    addressed into a per-job subdir fails on the far side
    exactly as one addressed into a missing run dir does."""
    rels = [f"{run_upload_dir(run_id)}/{sub}" for sub in subdirs]
    return _ensure_remote_dirs(session, run_id, rels, "run-subdirs")


def rewrite_upload_args(args, upload_names, run_id) -> list:
    """Point manifest args that name an upload at the run's
    own copy (Step 5): an arg that is exactly
    /content/<name>, or a path under it, for a name among
    upload_names (the manifest's upload basenames) becomes
    /content/runs/<run_id>/<name>... Args naming anything
    else — files other channels place, the job's own argv —
    pass verbatim: only the runner's own uploads moved. The
    extra args after -- are the operator's own argv and are
    never rewritten (the caller passes only the manifest's
    args here)."""
    if not upload_names:
        return list(args)
    base = f"/content/{run_upload_dir(run_id)}"
    out = []
    for a in args:
        rewritten = a
        if isinstance(a, str):
            for name in upload_names:
                if a == f"/content/{name}":
                    rewritten = f"{base}/{name}"
                    break
                if a.startswith(f"/content/{name}/"):
                    rewritten = f"{base}/{name}" + a[len("/content/" + name):]
                    break
        out.append(rewritten)
    return out


def upload_one(session: str, src: Path, dest_name: str, tag: str, remote_dir: str | None = None) -> str | None:
    """One pre-launch upload, verified before the job starts.
    A failed or short transfer is an error HERE — never a
    missing file discovered inside the job later (a
    ~100 MB snapshot bundle's plain upload failed with its
    return code unchecked and the run proceeded without it).
    Large files move chunked (hash-verified by the transfer);
    smaller files move plain and are verified by remote size
    AND SHA-256 through a probe exec in the session's working
    directory, the reader's own model. With remote_dir (the
    run's upload directory, run_upload_dir) the file lands at
    <remote_dir>/<dest_name> instead of the bare session-root
    slot; the verify is identical, and errors and the launch
    journal keep naming dest_name. Returns an error string,
    or None on a verified landing."""
    slot = f"{remote_dir}/{dest_name}" if remote_dir else dest_name
    # The window's stall policy (upload_window): one wall
    # budget for this file's whole discipline, consulted
    # between attempts, and the session gate, consulted
    # before any retry stacks against a degraded session.
    window_started = time.monotonic()
    budget_s = upload_budget_s()
    gate_error = degraded_gate(session, dest_name)
    if gate_error is not None:
        return gate_error
    # Every outcome is journaled as launch-channel health
    # (sync/lease/sessions/health.py): adoption ranks sessions by it.
    # Every call is timeout-guarded: colab() re-raises
    # TimeoutExpired by design, and an unguarded timeout here
    # killed the launcher by exception and stranded the run's
    # record (five consecutive consol launches died
    # at this probe) — a timeout is an upload failure with an
    # error string, never a dead launcher.
    if src.stat().st_size > UPLOAD_CHUNK_THRESHOLD_BYTES:
        # The chunked transfer enforces its own wall budget
        # (transfer.UPLOAD_BUDGET_S); its stall verdict maps
        # to the window's named error below.
        up = transfer.chunked_upload(session, src, slot, staging_token=tag)
        lease.append_launch_outcome(REPO, session, "upload", bool(up["ok"]), dest_name)
        if not up["ok"]:
            if up.get("channel_stall"):
                return channel_stall_error(dest_name, "chunked upload", time.monotonic() - window_started, budget_s)
            return f"chunked upload failed: {json.dumps(up)[:300]}"
        return None
    try:
        r = colab("upload", "-s", session, str(src), f"/content/{slot}", timeout=_upload_timeout_s(src.stat().st_size))
    except subprocess.TimeoutExpired:
        lease.append_launch_outcome(REPO, session, "upload", False, f"{dest_name}: upload timed out")
        return f"upload timed out for {dest_name}"
    if r.returncode != 0:
        lease.append_launch_outcome(REPO, session, "upload", False, dest_name)
        return f"upload failed (rc {r.returncode}): {(r.stderr or r.stdout).strip()[-300:]}"
    # The probe file is named per slot, not per run alone:
    # a run uploads several files under one tag, and an exec
    # channel that stages a file by name and keeps the first
    # copy it saw (the fake CLI's staging) would run the
    # FIRST upload's probe for every later one — verifying
    # the wrong file and failing the launch on a foreign
    # size. One name per slot makes each probe's staged copy
    # its own on any channel.
    probe = REPO / "var" / f"upload-probe-{tag}-{slot.replace('/', '_')}.py"
    probe.parent.mkdir(parents=True, exist_ok=True)
    # The probe reports size and SHA-256. Size alone was once the
    # verify: a foreign file of the same size
    # in the shared /content/<basename> slot passed it, and an
    # overwrite landing between probe and launch was invisible
    # either way — the B3-S3b mislandings (a wrap copy carrying
    # another lane's bytes, a runner-script copy likewise).
    # The hash makes a wrong-bytes landing a launch failure
    # here; the per-run upload directory (Step 5) closes the
    # overwrite window itself — no other launch writes here.
    expected_sha = hashlib.sha256(src.read_bytes()).hexdigest()
    probe.write_text(
        "import hashlib, json, os\n"
        f"p = {slot!r}\n"
        "if os.path.exists(p):\n"
        "    h = hashlib.sha256()\n"
        "    with open(p, 'rb') as fh:\n"
        "        while c := fh.read(1024 * 1024):\n"
        "            h.update(c)\n"
        "    print(json.dumps({'size': os.path.getsize(p), 'sha256': h.hexdigest()}))\n"
        "else:\n"
        "    print(json.dumps({'size': None, 'sha256': None}))\n"
    )
    # The timeout is env-tunable for the reason the poll loop's
    # is: tests shrink it (VENUE_RUN_POLL_TIMEOUT_S precedent).
    probe_timeout = int(os.environ.get("VENUE_RUN_PROBE_TIMEOUT_S", "300"))
    # The probe rides a bounded attempt discipline, like the
    # chunked transfer's parts: the exec channel stalls in
    # episodes of minutes (probe-fail rates of
    # 9/60 and 10/79 on two sessions in one evening, successes
    # interleaved seconds apart), and a one-shot probe converted
    # each episode into a dead launch — including a solo launch
    # on a quiet session, where nothing was contending. A stall
    # signature (timeout, unreadable output) retries with
    # backoff; a size mismatch is information, not weather, and
    # returns at once. Both bounds are env-tunable so tests can
    # shrink them (the probe-timeout precedent above).
    probe_attempts = int(os.environ.get("VENUE_RUN_PROBE_ATTEMPTS", "3"))
    probe_backoff = float(os.environ.get("VENUE_RUN_PROBE_BACKOFF_S", "10"))
    stall_error = f"upload verify timed out for {dest_name}"
    stall_detail = f"{dest_name}: verify probe timed out"
    for attempt in range(1, max(1, probe_attempts) + 1):
        if attempt > 1:
            # The wall budget is consulted between attempts:
            # past it the remaining attempts are refused and
            # the stall named, instead of each burning its
            # full subprocess bound (upload_window).
            elapsed = time.monotonic() - window_started
            if elapsed > budget_s:
                stall_error = channel_stall_error(dest_name, "verify probe", elapsed, budget_s)
                stall_detail = f"{dest_name}: verify probe channel stall"
                break
            if probe_backoff:
                time.sleep(probe_backoff * (attempt - 1))
        try:
            pr = colab("exec", "-s", session, "--timeout", "120", "-f", str(probe), timeout=probe_timeout)
        except subprocess.TimeoutExpired:
            stall_error = f"upload verify timed out for {dest_name}"
            stall_detail = f"{dest_name}: verify probe timed out"
            continue
        try:
            landed = json_object_from_output(pr.stdout)
            size = landed["size"]
            landed_sha = landed["sha256"]
        except (ValueError, KeyError):
            stall_error = f"upload verify unreadable for {dest_name}: {pr.stdout.strip()[-200:]}"
            stall_detail = dest_name
            continue
        if size != src.stat().st_size:
            lease.append_launch_outcome(REPO, session, "probe", False, dest_name)
            return f"upload verify: {dest_name} landed at {size} bytes, expected {src.stat().st_size}"
        if landed_sha != expected_sha:
            lease.append_launch_outcome(REPO, session, "probe", False, dest_name)
            return f"upload verify: {dest_name} landed with sha256 {landed_sha}, expected {expected_sha} — the slot holds foreign bytes"
        lease.append_launch_outcome(REPO, session, "probe", True, dest_name)
        return None
    lease.append_launch_outcome(REPO, session, "probe", False, stall_detail)
    return stall_error


# The plant probe's budget: one bounded ssh greeting plus
# local file/config reads — a pre-clone gate, never a second
# launch, so its confession stays at seconds scale.
PLANT_PROBE_TIMEOUT_S = 120


def verify_git_plant(session: str, run_id: str) -> str | None:
    """Verify the session's GitHub git plant before a branch
    clone trusts it (plant cure). The plant —
    the account key and the pinned known-hosts in the
    session's ssh directory, plus the global git config that rewrites
    github.com HTTPS clone URLs to SSH through them — is a
    standing precondition planted by the plant-github-key
    job, and nothing in the rotation path re-fires that job:
    a generation that never received the plant, or received
    a split one (config and key present, the known-hosts
    half absent), otherwise surfaces only inside the clone
    as a bare "Host key verification failed" that names
    neither the plant nor its cure. The probe checks the
    plant on its own terms: both halves on disk, the global
    config the clone actually reads (the insteadOf rewrite —
    the entry keyed by the SSH base, holding the HTTPS base
    as its value, exactly as the plant writes it — and a
    core.sshCommand naming the planted known-hosts file
    with StrictHostKeyChecking held at yes), and the
    plant script's own functional proof, the ssh greeting
    to github.com over the planted key and hosts. Returns
    None when the plant is healthy; else an error naming
    the plant and the checks it failed."""
    driver = REPO / "var" / f"plant-probe-{run_id}.py"
    driver.parent.mkdir(parents=True, exist_ok=True)
    driver.write_text(
        "import json, os, subprocess\n"
        "home = os.path.expanduser('~')\n"
        "key = os.path.join(home, '.ssh', 'id_github')\n"
        "hosts = os.path.join(home, '.ssh', 'known_hosts_github')\n"
        "checks = {}\n"
        "checks['key'] = os.path.isfile(key)\n"
        "checks['hosts'] = os.path.isfile(hosts) and os.path.getsize(hosts) > 0\n"
        "def cfg(name):\n"
        "    r = subprocess.run(['git', 'config', '--global', '--get', name], capture_output=True, text=True)\n"
        "    return r.stdout.strip()\n"
        "checks['rewrite'] = cfg('url.git@github.com:.insteadOf') == 'https://github.com/'\n"
        "ssh_cmd = cfg('core.sshCommand')\n"
        "checks['ssh_command'] = 'known_hosts_github' in ssh_cmd and 'StrictHostKeyChecking=yes' in ssh_cmd\n"
        "greeting = ''\n"
        "if checks['key'] and checks['hosts']:\n"
        "    try:\n"
        "        r = subprocess.run(['ssh', '-i', key, '-o', 'UserKnownHostsFile=' + hosts, '-o', 'StrictHostKeyChecking=yes', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=20', '-T', 'git@github.com'], capture_output=True, text=True, timeout=60)\n"
        "        greeting = (r.stdout + r.stderr).strip()\n"
        "    except Exception as exc:\n"
        "        greeting = f'probe error: {exc}'\n"
        "checks['greeting'] = 'successfully authenticated' in greeting\n"
        "failed = [name for name, ok in checks.items() if not ok]\n"
        "print(json.dumps({'failed': failed, 'greeting': greeting[-200:]}))\n"
    )
    try:
        r = colab("exec", "-s", session, "--timeout", str(PLANT_PROBE_TIMEOUT_S), "-f", str(driver), timeout=PLANT_PROBE_TIMEOUT_S + 60)
        out = r.stdout or ""
    except subprocess.TimeoutExpired:
        return f"git plant probe on session {session} timed out"
    try:
        verdict = json_object_from_output(out)
    except ValueError:
        return f"git plant probe on session {session} returned no verdict: {out.strip()[-200:]}"
    if not isinstance(verdict, dict) or not isinstance(verdict.get("failed"), list):
        return f"git plant probe on session {session} returned a malformed verdict: {out.strip()[-200:]}"
    if verdict["failed"]:
        return (
            f"git plant on session {session} failed its {', '.join(verdict['failed'])} check(s) — "
            "the session carries no healthy GitHub plant (plant it with the plant-github-key job); "
            f"greeting: {verdict.get('greeting') or 'not attempted'}"
        )
    return None


def prepare_branch(session: str, transport: dict, clone_url: str, dest: str, run_id: str) -> "tuple[str | None, dict]":
    """Drive the run's own base clone to the declared branch
    tip before launch (branch transport plan, Step 2): the
    snapshot build and the code-payload upload are skipped —
    the session fetches the branch from origin through the
    base-clone substrate (sync/base_clone.sh, extended to the
    named branch), which refuses a fetched tip that differs
    from the announced SHA; the echoed HEAD is asserted
    against the announcement here as well. A mismatch or an
    unreachable origin is an error HERE — the branch path
    never substitutes the bundle mid-launch; the fallback is
    the manifest's declaration (no transport named), made
    before the fire. Returns (error, info): on success error
    is None and info carries the dest and the asserted head.
    The fetch moves on the session's own channel, which
    reports no byte count, so no fetch size is claimed.

    The clone lands in the run's own dest —
    /content/runs/<run_id>/<dest> — never the shared
    per-registry dest (owner ruling: no sync
    blocker on the venue job path). The base clone used to
    be one checkout per registry dest per session, and two
    launches' fetch/reset of it could not interleave; that
    shared checkout was the last state the launch lock
    serialized. A clone per run removes the state instead:
    each drive clones (or re-pins) its own copy, at the
    price of a fresh clone per run. The returned dest keeps
    naming the registry dest the clone serves — the record
    stamp's shape is unchanged; the run's copy lives under
    its upload directory, where the run's consumers resolve
    it the same way they resolve its uploads.

    Before the substrate is even uploaded, the session's
    git plant is verified (verify_git_plant): the clone
    reads the plant's config and credentials, so an
    unhealthy plant is a refusal HERE naming the plant,
    never a host-key failure buried in the clone's
    output."""
    plant_err = verify_git_plant(session, run_id)
    if plant_err is not None:
        lease.append_launch_outcome(REPO, session, "branch", False, "plant")
        return f"branch transport: {plant_err}", {}
    err = upload_one(session, REPO / "sync" / "base_clone.sh", "base_clone.sh", run_id, remote_dir=run_upload_dir(run_id))
    if err is not None:
        return f"branch transport: base_clone.sh upload: {err}", {}
    driver = REPO / "var" / f"branch-{run_id}.py"
    driver.parent.mkdir(parents=True, exist_ok=True)
    driver.write_text(
        "import subprocess\n"
        f"r = subprocess.run(['bash',{run_upload_dir(run_id) + '/base_clone.sh'!r},{clone_url!r},{'/content/' + run_upload_dir(run_id) + '/' + dest!r},{transport['branch']!r},{transport['sha']!r}], capture_output=True, text=True)\n"
        "print(r.stdout); print(r.stderr[-500:])\n"
    )
    try:
        r = colab("exec", "-s", session, "--timeout", "1800", "-f", str(driver), timeout=1900)
        out = r.stdout or ""
    except subprocess.TimeoutExpired:
        out = ""
    head = None
    for line in out.splitlines():
        parts = line.split()
        if len(parts) > 3 and parts[:3] == ["base", "clone", "at"]:
            head = parts[3]
    if head is None:
        lease.append_launch_outcome(REPO, session, "branch", False, transport["branch"])
        return f"branch transport: fetch of {transport['branch']} ({transport['repo']}) did not land: {out.strip()[-300:]}", {}
    if head != transport["sha"]:
        lease.append_launch_outcome(REPO, session, "branch", False, transport["branch"])
        return f"branch transport: base clone HEAD {head} != announced sha {transport['sha']} for {transport['branch']} ({transport['repo']})", {}
    lease.append_launch_outcome(REPO, session, "branch", True, transport["branch"])
    return None, {"dest": dest, "head": head}


def stamp_transport(rec, job) -> "dict | None":
    """Stamp the record's transport at claim (branch
    transport plan): the manifest's declared
    branch form, or the bundle path a job takes by naming
    no transport, with the byte count the runner moves for
    it accumulated as the launch window advances. Returns
    the parsed branch declaration (or None) for the
    caller's own branch work. A resume re-stamps from its
    current manifest: the stamp describes this attempt's
    transport."""
    transport = parse_transport(job)
    if transport is not None:
        rec["transport"] = {**transport, "bytes_moved": 0, "fetch_bytes": None}
    else:
        rec["transport"] = {"kind": "bundle", "bytes_moved": 0}
    return transport


def resolve_branch_ctx(transport, seed_ctx) -> "tuple[str | None, dict | None]":
    """Resolve a branch declaration against the local repos
    registry before any session is held, so an unknown key
    fails the run holding nothing — the seed path's
    discipline. A run declaring both a bundle seed and
    branch transport names two transports for one tree and
    refuses here. Returns (error, ctx): ctx carries the
    registry entry's clone_url and dest for prepare_branch.
    (repo_registry is imported at call time: this module's
    load surface is the launch front end's original names,
    which the unit tests' stub foundations carry.)"""
    if transport is None:
        return None, None
    if seed_ctx is not None:
        return "branch transport: the run declares both a bundle seed (--seed) and branch transport; name one transport", None
    from .foundation import repo_registry

    try:
        registry = repo_registry.load_local_registry(REPO)
        _repo_id, entry = repo_registry.get_entry(registry, transport["repo"])
    except ValueError as exc:
        return f"branch transport: {exc}", None
    return None, {"clone_url": entry["clone_url"], "dest": entry["dest"]}


def transport_setup(rec, job, seed_ctx) -> "tuple[dict | None, str | None, dict | None]":
    """The claim-side transport sequence, in one call after
    the seed block: stamp the record's transport, fold a
    seed's bytes into the stamp, and resolve a branch
    declaration against the registry. Returns (transport,
    error, branch_ctx) — on error the caller fails the run
    with it; branch_ctx is prepare_branch's material."""
    transport = stamp_transport(rec, job)
    if seed_ctx is not None:
        rec["transport"]["bytes_moved"] = seed_ctx["manifest"]["bytes"]
    err, branch_ctx = resolve_branch_ctx(transport, seed_ctx)
    return transport, err, branch_ctx


def drive_branch_window(session, rec, transport, branch_ctx, run_id) -> "str | None":
    """The launch-window branch drive: prepare_branch, then
    stamp the asserted dest/head and the substrate upload's
    bytes on the record's transport. Returns prepare_branch's
    error, or None; the caller persists the record."""
    err, info = prepare_branch(session, transport, branch_ctx["clone_url"], branch_ctx["dest"], run_id)
    if err is not None:
        return err
    rec["transport"].update(dest=info["dest"], head=info["head"])
    rec["transport"]["bytes_moved"] = rec["transport"].get("bytes_moved", 0) + (REPO / "sync" / "base_clone.sh").stat().st_size
    return None


def upload_seed_files(session, seed_ctx, run_id) -> "str | None":
    """The seed's uploads: the bundle (chunked — it can
    exceed the single-file ceiling), its manifest, the
    apply script, and the argv module the apply loads land
    in the run's own directory. The apply
    (in main) writes the run's own seed dest under the same
    directory, so no seed state is shared with another run.
    Returns an error string, or None."""
    rd = run_upload_dir(run_id)
    # The seed's bundle rides the chunked transfer directly,
    # so the session gate is consulted here as upload_one
    # consults it for its own files (upload_window).
    gate_error = degraded_gate(session, seed_ctx["bundle_path"].name)
    if gate_error is not None:
        return f"bundle seed: {gate_error}"
    up = transfer.chunked_upload(session, seed_ctx["bundle_path"], f"{rd}/{seed_ctx['bundle_path'].name}", staging_token=run_id)
    if not up["ok"]:
        return f"bundle seed: chunked upload failed: {json.dumps(up)[:300]}"
    err = upload_one(session, Path(str(seed_ctx["bundle_path"]) + ".manifest.json"), seed_ctx["bundle_path"].name + ".manifest.json", run_id, remote_dir=rd)
    if err is None:
        err = upload_one(session, REPO / "sync" / "apply_bundle_remote.py", "apply_bundle_remote.py", run_id, remote_dir=rd)
    if err is None:
        # The apply payload loads the unified argv module from
        # beside itself — no venue tree exists at the payload
        # home — so the module uploads beside it under its
        # bare name.
        err = upload_one(session, PLATFORM_ARGV, "argv.py", run_id, remote_dir=rd)
    if err is not None:
        return f"bundle seed: {err}"
    return None


def build_seed_ctx(extra_args, rec) -> "tuple[str | None, dict | None]":
    """Build the bundle seed for a --seed run (the bundle
    transport's local half): resolve the named repo and
    variant against the local registry, build the snapshot
    bundle from the registry entry's local checkout (the
    same builder colab-check ships), and read the source
    repo's own git identity for the plant. Built before any
    session is held, so a local failure holds nothing.
    Returns (error, seed_ctx): seed_ctx carries the upload
    material for the launch window, and the bundle_seed
    record stamp is written to rec here.
    (repo_registry / git_identity are imported at call time,
    like resolve_branch_ctx's registry: the stub-foundation
    load surface.)"""
    from .foundation import git_identity, repo_registry

    def _extra(flag):
        return extra_args[extra_args.index(flag) + 1] if flag in extra_args and extra_args.index(flag) + 1 < len(extra_args) else None

    try:
        registry = repo_registry.load_local_registry(REPO)
        seed_repo_id, seed_entry = repo_registry.get_entry(registry, _extra("--repo"))
        seed_dest = repo_registry.variant_dest(seed_entry, _extra("--variant"))
    except ValueError as exc:
        return f"bundle seed: {exc}", None
    bundle_env = dict(os.environ)
    bundle_env["VENUE_REPO_SRC"] = str(Path(os.path.expanduser(seed_entry["local_path"])))
    bundle = subprocess.run(["bash", str(REPO / "sync" / "make_snapshot_bundle.sh")], capture_output=True, text=True, env=bundle_env)
    if bundle.returncode != 0:
        return f"bundle seed: snapshot build failed: {bundle.stderr[-300:]}", None
    seed_manifest = json.loads(bundle.stdout)
    # The git identity plant: the seeded tree carries the
    # source repo's own configured identity (its repo-local
    # user.name/user.email), never the forming shell's
    # inheritance. No complete pair at the source → no
    # plant, and the record says so.
    seed_identity = git_identity.repo_identity(seed_entry["local_path"])
    seed_ctx = {"repo": seed_repo_id, "dest": seed_dest, "clone_url": seed_entry["clone_url"], "bundle_path": Path(seed_manifest["bundle"]), "manifest": seed_manifest, "git_identity": seed_identity}
    rec["bundle_seed"] = {"repo": seed_repo_id, "dest": seed_dest, "sha256": seed_manifest["sha256"], "bytes": seed_manifest["bytes"], "snapshot_commit": seed_manifest["snapshot_commit"], "tree": seed_manifest["tree"], "git_identity": seed_identity}
    return None, seed_ctx


def stamp_transport_span(rec) -> None:
    """Stamp the claim→launch span as the launch window
    closes (branch transport plan): the claim is the
    record's birth (started_at — a resume never re-stamps
    it, so a resumed run's span prices all its attempts),
    the launch its confirmed stamp, falling back to the
    launch exec's own stamp on the unconfirmed branches.
    (epoch is imported at call time, like resolve_branch_ctx's
    registry: the stub-foundation load surface.)"""
    from .foundation import epoch

    claimed = epoch(rec.get("started_at"))
    launched = epoch(rec.get("launch_confirmed_at") or rec.get("launch_at"))
    if claimed is not None and launched is not None:
        rec["transport"]["claim_to_launch_s"] = round(launched - claimed, 1)


# --- The job-end process reap ----------------------------------------------
# A job's payload can leave processes behind on the session:
# a server an early leg starts for the job's own later legs
# is still holding its port after the payload exits, and the
# next run on the session inherits the collision (specimen:
# specimen-scenes-20261123T071153Z — the scenes
# server survived its job's cleanup and the port-after leg
# failed on the held port; a predecessor lane hit the same
# zombie-port class). The launch stamp wrapper
# (build_launch_stamp, below) therefore reaps at job end,
# scoped to the run: a process is the run's when its working
# directory or one of its open files sits under one of the
# run's own directories — the Step 5 upload dir
# (runs/<run_id>/) or the run's out dir — and nothing else
# is ever signalled. Conservative by construction: an
# inspection gap (cwd or fd table unreadable) is no
# evidence, and the payload's own group members the dir
# test cannot scope are left alive and named in the reap
# stamp the wrapper writes into the job's output. The
# selection is a pure function over a process-table
# snapshot, kept as source (REAP_SELECT_SOURCE) because the
# wrapper carries it verbatim onto the session; the unit
# tests exec the same source, so the tested selection is
# the shipped one.

REAP_GRACE_S = 3

REAP_SELECT_SOURCE = '''def _reap_select(procs, scope_dirs, own_pid, group_pid):
    """Choose the job-end reap's victims from a process-table
    snapshot: a process is the run's when its working
    directory or one of its open files sits under a scope
    dir (the run's own directories); the payload's other
    group members — the job's own processes the dir test
    cannot scope — are reported as unscoped, to be left
    alive and stamped by the caller. A process is signalled
    only on a positive scope match, never on a guess."""
    def _under(path):
        if not path:
            return False
        if path.endswith(" (deleted)"):
            path = path[: -len(" (deleted)")]
        return any(path == d or path.startswith(d + "/") for d in scope_dirs)
    reaped, left = [], []
    for proc in procs:
        pid = proc.get("pid")
        if pid is None or pid == own_pid:
            continue
        scoped = _under(proc.get("cwd")) or any(_under(t) for t in (proc.get("fds") or []))
        if scoped:
            reaped.append(pid)
        elif group_pid is not None and proc.get("pgid") == group_pid:
            left.append(pid)
    return sorted(reaped), sorted(left)
'''


def build_launch_stamp(remote_script: str, remote_out: str, job_args: str, run_id: str) -> str:
    """The launch stamp wrapper's source: run the payload,
    reap the run's leaked processes (above), then write the
    exit-code stamp — in that order, so a terminal read of
    the stamp implies the reap already ran. The wrapper is
    the one code present at job end for every job form (the
    payload script itself is the job, shell_job included),
    which is why the reap lives here and not in a payload
    harness. The reap is best-effort around the job's own
    verdict: its failure never changes the exit code, and
    its outcome is stamped in the job's output (reap.json in
    the out dir, or the wrapper's sibling <remote_out>.reap.json
    when the payload never made the dir)."""
    return (
        "import json, os, signal, subprocess, sys, time\n"
        + REAP_SELECT_SOURCE
        + "def _reap_driver():\n"
        + f"    scope = [os.path.join(os.getcwd(), 'runs', {run_id!r}), os.path.join(os.getcwd(), {remote_out!r})]\n"
        + "    procs = []\n"
        + "    for name in os.listdir('/proc'):\n"
        + "        if not name.isdigit():\n"
        + "            continue\n"
        + "        pid = int(name)\n"
        + "        cwd = None\n"
        + "        fds = None\n"
        + "        pgid = None\n"
        + "        try:\n"
        + "            cwd = os.readlink('/proc/%d/cwd' % pid)\n"
        + "        except OSError:\n"
        + "            pass\n"
        + "        try:\n"
        + "            fds = []\n"
        + "            for fd in os.listdir('/proc/%d/fd' % pid):\n"
        + "                try:\n"
        + "                    fds.append(os.readlink('/proc/%d/fd/%s' % (pid, fd)))\n"
        + "                except OSError:\n"
        + "                    pass\n"
        + "        except OSError:\n"
        + "            pass\n"
        + "        try:\n"
        + "            pgid = os.getpgid(pid)\n"
        + "        except OSError:\n"
        + "            pass\n"
        + "        procs.append({'pid': pid, 'cwd': cwd, 'fds': fds, 'pgid': pgid})\n"
        + "    try:\n"
        + "        group = os.getpgrp()\n"
        + "    except OSError:\n"
        + "        group = None\n"
        + "    reaped, left = _reap_select(procs, scope, os.getpid(), group)\n"
        + "    for pid in reaped:\n"
        + "        try:\n"
        + "            os.kill(pid, signal.SIGTERM)\n"
        + "        except OSError:\n"
        + "            pass\n"
        + f"    deadline = time.time() + {REAP_GRACE_S}\n"
        + "    survivors = [p for p in reaped if os.path.exists('/proc/%d' % p)]\n"
        + "    while survivors and time.time() < deadline:\n"
        + "        time.sleep(0.2)\n"
        + "        survivors = [p for p in reaped if os.path.exists('/proc/%d' % p)]\n"
        + "    killed = []\n"
        + "    for pid in survivors:\n"
        + "        try:\n"
        + "            os.kill(pid, signal.SIGKILL)\n"
        + "            killed.append(pid)\n"
        + "        except OSError:\n"
        + "            pass\n"
        + "    stamp = {'reaped': reaped, 'killed': killed, 'unscoped_left': left, 'at': time.time()}\n"
        + "    try:\n"
        + f"        out_dir = {remote_out!r}\n"
        + "        target = os.path.join(out_dir, 'reap.json') if os.path.isdir(out_dir) else out_dir + '.reap.json'\n"
        + "        with open(target, 'w') as fh:\n"
        + "            json.dump(stamp, fh)\n"
        + "    except OSError:\n"
        + "        pass\n"
        + f"rc = subprocess.run([sys.executable, {remote_script!r}, '--out', {remote_out!r}{job_args}]).returncode\n"
        + "try:\n"
        + "    _reap_driver()\n"
        + "except Exception:\n"
        + "    pass\n"
        + f"open({remote_out + '.exit-code'!r}, 'w').write(str(rc))\n"
    )


def orphan_notes(shape_id: str, shape: dict) -> list[str]:
    """E1, runner half — failure path only: after an acquire
    refusal, name any live-but-unrecorded sessions at the
    requested shape and print the verb that restores them, the
    refusal-prints-the-alternative pattern. Costs one live-list
    read, so it never runs on a hot path; never fatal — a nicety
    must not mask the refusal it annotates."""
    try:
        live = lease.live_sessions(colab, REPO)
        if not live:
            return []
        recorded = {r.get("session") for r in lease.all_records(REPO)}
        want_class = "high_ram" if (shape or {}).get("high_mem") else "standard"
        notes = []
        for entry in live:
            name = entry["session"]
            if name in recorded or entry.get("shape_class") not in (None, want_class):
                continue
            notes.append(f"venue-run: note: session {name} is live but has no lease record (orphaned) — restore it with: bin/venue-lease adopt {name}")
        return notes
    except Exception:  # noqa: BLE001
        return []
