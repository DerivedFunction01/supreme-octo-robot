"""The local venue's lease lifecycle (multi-venue plan, step 6).

The local venue is the operator's own machine: one workspace
container, always the same session, reached over SSH. Its
lease semantics are the generic ones, minus everything that
exists only because Colab meters and expires:

- No budget: the venue kind is budget-less (accounts.NO_BUDGET_
  VENUES) — acquire never prices, and budget_check's budget-less
  short-circuit is the same rule seen from the other side.
- No session creation: the container is the venue; acquire
  registers (or adopts) the caller's lease record against it.
- No keepalive, no renewal, no session gate: the record's
  window is the caller's reservation, and liveness is an SSH
  probe of the container, cached like every other dial.

The SSH targets are instance config, never tracked code:
config/lease.json's `venue_targets.local` is either one target
({"host", "port"?, "user", "identity_file"?, "session"?}) or a
map of target id -> target, one per local machine. A shape in
`venue_shapes.local` binds its machine with a `target` field;
lease and run records carry the target id, so every later
machine is an untracked config entry, never a code change.
Absent a target the venue still registers records; its
liveness serves as unverified (honest absence) until a target
is configured.

A target reached through a local transport (a loopback
forwarder, a tunnel process) names the command that brings
that transport up in its `start` field (an argv list). The
runner keeps its own transports up the way the home venue's
machinery relaunches a session's keepalive: when the target's
port does not answer, the probe and the dispatch path run the
start command once and check again — no external service,
watchdog, or operator step owns the transport's lifecycle.
Adding a machine is its target entry (its own port and start
command) plus its shape binding, never a code change.

A forwarder target whose credential can expire mid-service
(the runtime proxy issues a fresh credential per shell, with
a variable lifetime) declares it in two more fields: `fwd_pin`
(the pin file the forwarder re-reads on every CONNECT) and
`fwd_dest` ([host, port] the CONNECT must reach). For such a
target, revival is tunnel-shaped, not port-shaped: a port
that answers with no SSH banner behind it is a forwarder
holding a dead credential — it is killed and relaunched —
and every healthy ensure restocks the pin from the calling
process's own credential under refresh_pin's stocking rule:
an empty value never lands, a CONNECT-refused (407) value
never lands, and a value whose verification is inconclusive
lands because an unreachable proxy is not proof of death.
"""

import base64
import importlib.util as _ilu
import ipaddress
import os
import re
import socket
import subprocess
import sys
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ..core import callers, catalog, foundation, records
from . import local_identity

# The paths spine (paths.py at the package root) owns the
# root derivation; bound by path — the bootstrap form, as
# the lease core binds it.
_paths_spec = _ilu.spec_from_file_location(
    "venue_paths", Path(__file__).resolve().parent.parent.parent.parent / "paths.py"
)
_paths = _ilu.module_from_spec(_paths_spec)
_paths_spec.loader.exec_module(_paths)

VENUE = "local"
DEFAULT_SESSION = "local-main"
_PROBE_CACHE = "local-probe.json"


def _is_target(obj) -> bool:
    return isinstance(obj, dict) and bool(obj.get("host")) and bool(obj.get("user"))


def local_targets(repo: Path) -> dict:
    """Every configured local target, by id: the venue_targets
    block's local entry as a single target (id "local") or as a
    map of target id -> target, one entry per machine."""
    cfg = foundation.load_config(repo)
    targets = cfg.get("venue_targets")
    block = targets.get(VENUE) if isinstance(targets, dict) else None
    if _is_target(block):
        return {VENUE: block}
    if isinstance(block, dict):
        return {tid: t for tid, t in block.items() if isinstance(tid, str) and tid and _is_target(t)}
    return {}


def venue_target(repo: Path, target_id: str | None = None) -> dict | None:
    """One local target by id; with no id, the venue's only
    target — None when several are configured and the caller
    named none (an ambiguous target is never guessed)."""
    targets = local_targets(repo)
    if target_id is not None:
        return targets.get(target_id)
    if len(targets) == 1:
        return next(iter(targets.values()))
    return targets.get(VENUE)


def resolve_target(repo: Path, shape: dict | None = None, target_id: str | None = None):
    """(target id, target) for a dispatch: an explicit id wins,
    then the shape's `target` binding, then the venue's only
    target. Either element is None when unresolved."""
    targets = local_targets(repo)
    tid = target_id or (shape.get("target") if isinstance(shape, dict) else None)
    if isinstance(tid, str) and tid in targets:
        return tid, targets[tid]
    if len(targets) == 1:
        only = next(iter(targets))
        return only, targets[only]
    if VENUE in targets:
        return VENUE, targets[VENUE]
    return None, None


def shape_target(repo: Path, shape_id: str):
    """(shape, target id, target) for one catalog shape id:
    the shape entry plus the target it binds."""
    try:
        shape = catalog.catalog_shapes(repo, venue=VENUE).get(shape_id)
    except ValueError:
        shape = None
    if shape is None:
        return None, None, None
    tid, target = resolve_target(repo, shape)
    return shape, tid, target


def ssh_args(repo: Path, target: dict) -> list[str]:
    """The ssh argv for the venue target: key-only, batch mode
    (a prompt is a failure, never a hang), bounded connect."""
    args = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", "-o", "StrictHostKeyChecking=accept-new"]
    if target.get("port"):
        args += ["-p", str(target["port"])]
    if target.get("identity_file"):
        args += ["-i", str(target["identity_file"])]
    args.append(f"{target['user']}@{target['host']}")
    return args


def _probe_cache_name(target_id: str | None) -> str:
    if not target_id or target_id == VENUE:
        return _PROBE_CACHE
    safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in target_id)
    return f"local-probe-{safe}.json"


_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
_START_WAIT_S = 20


def _port_answers(target: dict) -> bool:
    """Whether the target's SSH port accepts a TCP connection
    (a bare connect — reachability of the transport, not an
    SSH handshake)."""
    try:
        with socket.create_connection((target["host"], int(target.get("port") or 22)), timeout=3):
            return True
    except OSError:
        return False


def _launch_start(target: dict) -> bool:
    """Launch the target's configured start command detached
    (its own session, no inherited stdio): the transport it
    brings up outlives this process. False when the target
    configures no usable command."""
    cmd = target.get("start")
    if not (isinstance(cmd, list) and cmd and all(isinstance(part, str) and part for part in cmd)):
        return False
    try:
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except OSError:
        return False


# The runtime proxy's tailnet route port: the forwarder's
# CONNECTs go here, and a candidate credential verifies here.
_PROXY_TAILNET_PORT = 3130
_FORWARDER_MARK = "local_compute_fwd"


def _fwd_pin_path(target: dict) -> Path | None:
    pin = target.get("fwd_pin")
    return Path(pin) if isinstance(pin, str) and pin else None


def _fwd_dest(target: dict) -> tuple[str, int] | None:
    dest = target.get("fwd_dest")
    if isinstance(dest, list) and len(dest) == 2 and isinstance(dest[0], str) and dest[0]:
        try:
            return dest[0], int(dest[1])
        except (TypeError, ValueError):
            return None
    return None


def _pin_value(pin: Path) -> str:
    try:
        for line in pin.read_text().splitlines():
            line = line.strip()
            if line.startswith("HTTPS_PROXY="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def _connect_verdict(proxy_url: str, dest: tuple[str, int]) -> str:
    """The three-way verdict on one proxy credential CONNECTed
    to the forwarder's destination: "established" (a 200 from
    the proxy's tailnet route), "refused" (a 407 — the proxy
    rejecting the credential itself, the one definite death),
    or "inconclusive" (anything else: no credential to test,
    the proxy unreachable from this process, a timeout, a
    short or foreign response — none of it proof the
    credential is dead). The credential itself is never
    logged."""
    u = urllib.parse.urlparse(proxy_url or "")
    if not u.username or not u.hostname:
        return "inconclusive"
    cred = f"{u.username}:{u.password or ''}"
    try:
        remote = socket.create_connection((u.hostname, _PROXY_TAILNET_PORT), timeout=10)
    except OSError:
        return "inconclusive"
    try:
        auth = base64.b64encode(cred.encode()).decode()
        remote.sendall(
            f"CONNECT {dest[0]}:{dest[1]} HTTP/1.1\r\nHost: {dest[0]}:{dest[1]}\r\n"
            f"Proxy-Authorization: Basic {auth}\r\n\r\n".encode()
        )
        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = remote.recv(4096)
            if not chunk:
                return "inconclusive"
            resp += chunk
        status = resp.split(b"\r\n")[0]
        if b" 200 " in status:
            return "established"
        if b" 407 " in status or status.endswith(b" 407"):
            return "refused"
        return "inconclusive"
    except OSError:
        return "inconclusive"
    finally:
        remote.close()


def _connect_verifies(proxy_url: str, dest: tuple[str, int]) -> bool:
    """Whether one proxy credential CONNECTs to the forwarder's
    destination right now: a 200 from the proxy's tailnet route,
    nothing less. The credential itself is never logged."""
    return _connect_verdict(proxy_url, dest) == "established"


def _route_candidate(candidate: str, dest: tuple[str, int]) -> str:
    """The candidate rewritten onto the target's route. The
    credential is the caller's own, but the proxy port selects
    the route: for a tailnet destination (100.64.0.0/10) the
    port is the tailnet route port, while the caller's
    verbatim value carries the general-egress port, whose
    route silently closes tailnet CONNECTs — so a verbatim
    stocking verifies (the verdict itself connects on the
    tailnet port) yet leaves the forwarder dialing a route
    that can never carry its traffic. A non-tailnet
    destination's candidate stands verbatim, as does an
    unparseable one (the verdict judges it)."""
    u = urllib.parse.urlparse(candidate or "")
    if not u.hostname:
        return candidate
    try:
        tailnet = ipaddress.ip_address(dest[0]) in ipaddress.ip_network("100.64.0.0/10")
        port = u.port
    except ValueError:
        return candidate
    if not tailnet or port == _PROXY_TAILNET_PORT:
        return candidate
    auth = ""
    if u.username:
        auth = u.username
        if u.password:
            auth += f":{u.password}"
        auth += "@"
    return urllib.parse.urlunparse(u._replace(netloc=f"{auth}{u.hostname}:{_PROXY_TAILNET_PORT}"))


def refresh_pin(target: dict, env: dict | None = None) -> bool:
    """Restock a forwarder target's pin from the calling
    process's own HTTPS_PROXY — the refresh-on-dispatch writer.

    The candidate is first rewritten onto the target's route
    (see `_route_candidate`): for a tailnet destination the
    stocked value carries the tailnet route port, never the
    caller's verbatim general-egress port. The stocking rule:
    the candidate is CONNECT-verified
    against the target's `fwd_dest` and the verdict decides.
    A 407 is a definite dead credential — the proxy itself
    rejected it — and is never stocked. An established
    candidate is stocked. An inconclusive verification (the
    proxy unreachable from this shell, a timeout, a foreign
    response) is not proof of death, so the caller's own
    fresh credential is stocked rather than stranding the pin
    on an older value the rotation may already have killed.
    An empty value never lands, so a shell whose environment
    carries no credential (the scheduler server's, for one)
    can never blank a live pin. True when the pin already
    holds or now holds the caller's credential."""
    pin = _fwd_pin_path(target)
    dest = _fwd_dest(target)
    if pin is None or dest is None:
        return False
    candidate = (os.environ if env is None else env).get("HTTPS_PROXY", "")
    if not candidate:
        return False
    candidate = _route_candidate(candidate, dest)
    if candidate == _pin_value(pin):
        return True
    if _connect_verdict(candidate, dest) == "refused":
        return False
    try:
        lines = [ln for ln in pin.read_text().splitlines() if not ln.strip().startswith("HTTPS_PROXY=")] if pin.exists() else []
    except OSError:
        lines = []
    lines.append(f"HTTPS_PROXY={candidate}")
    try:
        foundation.staged_write(pin, ("\n".join(lines) + "\n").encode(), mode=0o600)
    except Exception:
        return False
    return True


def _tunnel_banner_ok(target: dict) -> bool:
    """Whether the tunnel behind the target's port actually
    serves: an SSH banner read through it. A forwarder holding
    a dead credential accepts the TCP connection and then
    resets or hangs — the port answers, the banner never
    comes — so for a forwarder target this, not the bare port,
    is the liveness reading."""
    try:
        with socket.create_connection((target["host"], int(target.get("port") or 22)), timeout=5) as s:
            s.settimeout(5)
            return s.recv(64).startswith(b"SSH-")
    except OSError:
        return False


def _listen_inodes(port: int, net_tcp: str) -> set[str]:
    """The socket inodes bound in LISTEN on a port, parsed from
    /proc/net/tcp-format text."""
    inodes = set()
    for line in net_tcp.splitlines()[1:]:
        parts = line.split()
        if len(parts) > 9 and parts[3] == "0A":
            try:
                if int(parts[1].split(":")[1], 16) == port:
                    inodes.add(parts[9])
            except (IndexError, ValueError):
                continue
    return inodes


def _listener_pid(target: dict) -> int | None:
    """The pid actually listening on the target's port, found
    by matching the listen socket's inode against /proc/*/fd:
    the one process a revival may ever kill, since it alone
    holds the port the target's clients dial."""
    port = int(target.get("port") or 22)
    inodes: set[str] = set()
    for name in ("tcp", "tcp6"):
        try:
            inodes |= _listen_inodes(port, Path(f"/proc/net/{name}").read_text())
        except OSError:
            continue
    if not inodes:
        return None
    try:
        procs = list(Path("/proc").glob("[0-9]*"))
    except OSError:
        return None
    for proc in procs:
        try:
            fds = list((proc / "fd").iterdir())
        except OSError:
            continue
        for fd in fds:
            try:
                link = os.readlink(fd)
            except OSError:
                continue
            if link.startswith("socket:[") and link[8:-1] in inodes:
                try:
                    return int(proc.name)
                except ValueError:
                    return None
    return None


def _proc_cmdline(pid: int) -> bytes:
    try:
        return Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return b""


def _kill_forwarders(target: dict) -> int:
    """SIGTERM the target's own forwarder: the process
    listening on the target's port, confirmed by the adapter
    script's name in its cmdline. Listener-scoped, never
    pattern-scoped — a caller whose command text merely
    mentions the forwarder path is not the forwarder (an
    earlier pattern match killed exactly such a caller
    mid-activation), and another target's forwarder listens
    on another port and is never this target's to take. The
    stale half of a revival: a forwarder whose credential
    died cannot heal in place when every candidate it holds
    is dead, so it makes room for the relaunch."""
    pid = _listener_pid(target)
    if pid is None or pid == os.getpid():
        return 0
    if _FORWARDER_MARK.encode() not in _proc_cmdline(pid):
        return 0
    try:
        os.kill(pid, 15)
        return 1
    except OSError:
        return 0


def ensure_transport(target: dict | None) -> bool:
    """Whether the target's transport answers, starting it
    first when it is down. Only a loopback target carrying a
    `start` command is managed: its port not answering runs
    the command once and waits for the port. Any other target
    is the operator's own networking — reported as it answers,
    never launched at. Success is the port answering, not the
    launched process surviving (a second launcher losing the
    bind race still leaves the transport up).

    A forwarder target (one carrying `fwd_pin`/`fwd_dest`) is
    held to the tunnel-shaped bar instead: the port answering
    is not enough — the SSH banner must read through the
    tunnel. Port up and banner down is a stale forwarder
    holding a dead credential: it is killed and relaunched.
    Every healthy ensure restocks the pin via refresh_pin."""
    if not target:
        return False
    fwd = _fwd_pin_path(target) is not None and _fwd_dest(target) is not None
    managed = target.get("host") in _LOOPBACK_HOSTS
    if fwd:
        # Restock first, from this process's own credential:
        # the refresh verifies directly against the proxy, so
        # it can heal the pin even while the tunnel is down —
        # and a healed pin can heal the running forwarder on
        # its next CONNECT, no relaunch needed.
        refresh_pin(target)
    if _port_answers(target):
        if not fwd:
            return True
        if _tunnel_banner_ok(target) or _tunnel_banner_ok(target):
            return True
        if not managed:
            return False
        _kill_forwarders(target)
    elif not managed:
        return False
    if not _launch_start(target):
        return False
    deadline = time.monotonic() + _START_WAIT_S
    while time.monotonic() < deadline:
        if _port_answers(target):
            if not fwd or _tunnel_banner_ok(target):
                return True
        time.sleep(0.5)
    return False


def _ssh_probe(repo: Path, target: dict) -> bool:
    # The bound is generous on purpose: a managed transport's
    # tunnel can take tens of seconds to establish under load,
    # and a probe that gives up early reads a live venue dead.
    try:
        r = subprocess.run(ssh_args(repo, target) + ["true"], capture_output=True, timeout=45)
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def probe(repo: Path, now_dt: datetime | None = None, target_id: str | None = None, shape: dict | None = None) -> bool | None:
    """Whether one local target answers over SSH: True/False
    from a real probe, None when no target resolves (liveness
    unverified). Probes ride the dial cache, one cache per
    target — a state read never dials more than once per TTL.
    A failed probe against a managed transport starts it and
    probes once more before the verdict is cached, so the
    reap pass's pulse cadence is the transport's keeper."""
    tid, target = resolve_target(repo, shape, target_id)
    if target is None:
        return None
    now = now_dt or datetime.now(timezone.utc)
    cache = _probe_cache_name(tid)
    cached = foundation.dial_cache_read(repo, cache, now)
    if cached is not None:
        return bool(cached)
    ok = _ssh_probe(repo, target)
    if not ok and ensure_transport(target):
        ok = _ssh_probe(repo, target)
    foundation.dial_cache_write(repo, cache, ok, now)
    return ok


def probe_identity(repo: Path, target: dict, now_dt: datetime | None = None) -> dict:
    """The local target's current identity facts (identity.py's
    fact set — local_identity.read_facts): one SSH read of the
    target's boot identity. Never raises; an unreadable target
    reads back with its boot half None."""
    return local_identity.read_facts(target, ssh_args(repo, target), now_dt=now_dt)


def probe_for_record(repo: Path, rec: dict, now_dt: datetime | None = None) -> bool | None:
    """The probe for the machine a lease record belongs to:
    the record's own target when it carries one, else its
    shape's binding."""
    target_id = rec.get("target")
    if isinstance(target_id, str) and target_id:
        return probe(repo, now_dt=now_dt, target_id=target_id)
    _shape, tid, _target = shape_target(repo, rec.get("shape") or "")
    return probe(repo, now_dt=now_dt, target_id=tid)


def session_name(repo: Path, shape: dict) -> str:
    """The session name for a shape's machine: its target's
    configured session, else the shape's, else the default."""
    _tid, target = resolve_target(repo, shape)
    return (target or {}).get("session") or shape.get("session") or DEFAULT_SESSION


def acquire_local(repo: Path, shape_id: str, caller: str | None = None, hours: float | None = None, now_dt: datetime | None = None, target_id: str | None = None) -> dict:
    """Register (or adopt) a lease on the local venue for one
    caller and shape. Mirrors the home acquire's result shape:
    {"action": "created"|"adopted", "record"} on success, a
    refusal dict otherwise.

    A target pin (target_id — the dispatch's --target,
    census 1.6/5.2) binds exactly the named target: an
    unknown pin refuses pin-unavailable here, as at the
    dispatch's own pre-birth check, and is never silently
    substituted with the shape's binding.

    Both outcomes journal the caller's claim
    (core.callers.append_caller_claim, the Colab
    journal's own line: seam "acquire" on a registration,
    "adopt" on an adoption), so a local acquire leaves the
    same attribution evidence a Colab one does (census
    5.9).

    Both outcomes also carry the target's identity verdict
    (census 5.7, local_identity): a registration captures
    the baseline into the record, an adoption re-checks it
    — the result's "identity" key is identity.py's
    vocabulary ("captured" on a registration; "baselined" /
    "ok" / "replaced" / "unknown" / "unreadable" on an
    adoption)."""
    try:
        shapes = catalog.catalog_shapes(repo, venue=VENUE)
    except ValueError:
        return {"action": "refused-venue", "reason": f"venue {VENUE!r} serves no catalog"}
    shape = shapes.get(shape_id)
    if shape is None:
        return {"action": "refused-shape", "reason": f"shape {shape_id!r} is not in the {VENUE} catalog"}
    if target_id is not None:
        target = local_targets(repo).get(target_id)
        if target is None:
            return {"action": "pin-unavailable", "session": target_id,
                    "reason": f"pin-unavailable: target {target_id!r} names no local target (config/lease.json venue_targets.local)"}
    else:
        target_id, target = resolve_target(repo, shape)
        if target_id is None and len(local_targets(repo)) > 1:
            # Several machines are configured and this shape binds
            # none of them: registering it would guess a machine.
            return {"action": "refused-target", "reason": f"shape {shape_id!r} binds no local target"}
    now = now_dt or datetime.now(timezone.utc)
    session = (target or {}).get("session") or shape.get("session") or DEFAULT_SESSION
    existing = records.load_record(repo, session)
    if existing and (existing.get("venue") or foundation.VENUE) == VENUE:
        try:
            if foundation.parse_dt(existing["deadline"]) > now:
                # The bind-probe analog (census 5.3): an
                # adoption is verified against its target's
                # transport before it is taken — the local
                # channel's liveness proof is
                # ensure_transport, and an adoption over a
                # transport that does not answer is refused
                # with the failure named, never taken blind.
                # No target resolves → nothing to verify
                # against: the venue registers unverified
                # (this module's standing rule), and the
                # adoption proceeds as it always has.
                adopt_target = target
                if isinstance(existing.get("target"), str) and existing["target"]:
                    adopt_target = venue_target(repo, existing["target"]) or target
                if adopt_target is not None and not ensure_transport(adopt_target):
                    return {"action": "refused-transport",
                            "reason": f"adopting the standing registration for {session!r}: its target's transport does not answer (ensure_transport failed) — the adoption is refused, not taken blind"}
                # The identity check (census 5.7): the
                # adopted record's baseline is re-read
                # against its target over the transport just
                # verified; a baseline birth or a confirmed
                # replacement re-stamps the record (a
                # replacement also stamps identity_drift),
                # an unchanged or unreadable reading leaves
                # it exactly as it stands.
                identity_verdict = "unreadable"
                if adopt_target is not None:
                    current = probe_identity(repo, adopt_target, now_dt=now)
                    identity_verdict = local_identity.check(existing, current, foundation.stamp(now))
                    if identity_verdict in ("baselined", "replaced"):
                        records.save_record(repo, existing)
                callers.append_caller_claim(repo, session, caller, "adopt")
                return {"action": "adopted", "record": existing, "identity": identity_verdict}
        except (KeyError, ValueError):
            pass
    cfg = foundation.load_config(repo)
    window = float(hours) if hours is not None else float(cfg.get("max_hours", 8))
    rec = {
        "session": session,
        "venue": VENUE,
        **({"target": target_id} if target_id else {}),
        "shape": shape_id,
        "shape_spec": {"gpu": None, "tpu": None, "high_mem": False},
        "rate_cu_per_hour": None,
        "caller": caller,
        "account": "primary",
        "acquired_at": now.isoformat(),
        "deadline": (now + timedelta(hours=window)).isoformat(),
        "last_used_at": now.isoformat(),
        "jobs": [],
    }
    # The identity capture (census 5.7): the target's boot
    # identity baselines into the record at its first
    # acquire (local_identity.capture); an unreadable probe
    # stamps nothing and the next acquire retries. With no
    # target there is nothing to read — the venue registers
    # unverified, this module's standing rule.
    identity_verdict = "unreadable"
    if target is not None:
        current = probe_identity(repo, target, now_dt=now)
        identity_verdict = local_identity.capture(rec, current, foundation.stamp(now))
    records.save_record(repo, rec)
    callers.append_caller_claim(repo, session, caller, "acquire")
    return {"action": "created", "record": rec, "identity": identity_verdict}


_LOCAL_ADAPTER = None


def _local_adapter():
    """The runner's local adapter (sync/runner/
    local_adapter.py), loaded by path and cached: target
    resolution's one home is the adapter's resolve_target,
    and this module — the lease side of the runner/lease
    boundary — reaches it lazily, at call time, so neither
    package's import order carries the other. The path is
    the spine's RUNNER_DIR — the code tree's root, which
    is the caller's repo only in production; a fixture's
    data repo holds no runner code."""
    global _LOCAL_ADAPTER
    if _LOCAL_ADAPTER is None:
        import importlib.util

        path = _paths.RUNNER_DIR / "local_adapter.py"
        spec = importlib.util.spec_from_file_location("venue_local_adapter", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _LOCAL_ADAPTER = module
    return _LOCAL_ADAPTER


def run_target(repo: Path, rec: dict) -> dict | None:
    """The SSH target a run record belongs to. The rule's
    one home is the local adapter's resolve_target
    (sync/runner/local_adapter.py); this is the lease-side
    binding of it, passing this module as the venue handle
    so the adapter's chain reads through these primitives."""
    return _local_adapter().resolve_target(repo, rec, venue=sys.modules[__name__])


_RUN_ID_SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def read_run_state(repo: Path, rec: dict, target: dict | None = None) -> dict:
    """One tri-state read of a local run's container run dir
    (the remote account's runs/<run_id>, the dispatch's
    own layout):

    - "exit": the exit file is present — exit_code, the
      output tail, and finished_at from the exit file's own
      mtime (the run's completion time, not the reader's).
    - "running": the run dir is present with no exit file yet.
    - "absent": no run dir at all.
    - "unknown": no target resolves, the run id is not
      path-safe, or the read itself failed — a lost read is
      never a verdict (the session_state rule).

    A pure read: it never starts a transport."""
    run_id = rec.get("run_id")
    if not isinstance(run_id, str) or not _RUN_ID_SAFE.match(run_id):
        return {"reading": "unknown"}
    if target is None:
        target = run_target(repo, rec)
    if target is None:
        return {"reading": "unknown"}
    remote = (
        f'd="$HOME/runs/{run_id}"; '
        'if [ -f "$d/exit" ]; then echo KIND=exit; '
        'echo "CODE=$(cat "$d/exit")"; '
        'echo "MTIME=$(stat -c %Y "$d/exit" 2>/dev/null)"; '
        "echo TAIL; tail -n 200 \"$d/output.log\" 2>/dev/null; "
        'elif [ -d "$d" ]; then echo KIND=running; '
        "else echo KIND=absent; fi"
    )
    try:
        r = subprocess.run(ssh_args(repo, target) + [remote], capture_output=True, timeout=90)
    except (OSError, subprocess.TimeoutExpired):
        return {"reading": "unknown"}
    if r.returncode != 0:
        return {"reading": "unknown"}
    lines = r.stdout.decode(errors="replace").splitlines()
    if not lines:
        return {"reading": "unknown"}
    if lines[0] == "KIND=running":
        return {"reading": "running"}
    if lines[0] == "KIND=absent":
        return {"reading": "absent"}
    if lines[0] != "KIND=exit" or len(lines) < 3:
        return {"reading": "unknown"}
    try:
        code = int(lines[1].split("=", 1)[1].strip())
    except (IndexError, ValueError):
        return {"reading": "unknown"}
    finished = None
    try:
        mtime = int(lines[2].split("=", 1)[1].strip())
        finished = datetime.fromtimestamp(mtime, timezone.utc).isoformat()
    except (IndexError, ValueError):
        pass
    tail = ""
    if len(lines) > 3 and lines[3] == "TAIL" and lines[4:]:
        tail = "\n".join(lines[4:]) + "\n"
    return {"reading": "exit", "exit_code": code, "finished_at": finished, "output_tail": tail}


def release_local(repo: Path, session: str | None = None) -> dict:
    """Release the local venue's lease record. The container
    itself is the venue and stays up; release ends the
    registration only."""
    name = session or DEFAULT_SESSION
    rec = records.load_record(repo, name)
    if not rec or (rec.get("venue") or foundation.VENUE) != VENUE:
        return {"action": "no-lease"}
    records.delete_record(repo, name)
    return {"action": "released", "session": name}
