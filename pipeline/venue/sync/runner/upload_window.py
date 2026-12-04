#!/usr/bin/env python3
"""The launch upload window's stall policy: one wall
budget per file, and the session-level stall gate.

The window's failure shape (measured 2026-12-02): the
session's exec channel stalls in episodes — the CLI
transport's ~10 s internal read timeout fires under
proxy load while the session is healthy (launch.py's
VENUE DEFECT 2 note) — and per-call retry disciplines
multiplied each stall into hours of silent burn inside
one window whose record showed nothing. The cure's two
halves live here so every upload the window drives
(launch.upload_one, launch.upload_seed_files) consults
the same policy:

- a WALL BUDGET per file (upload_budget_s): the retry
  loops consult it between attempts and fail fast on
  exhaustion with the named channel-stall error — the
  per-call subprocess bounds stay as single-call
  backstops, never as a budget multiplied by attempts.
- a SESSION GATE (degraded_gate): before a window
  stacks retries against a session, it reads the
  launch-health journal's degradation signal
  (transfer._session_stall_detail, the transfer layer's
  mirror of the lease health rule) — a session whose
  failures are clustering refuses fast with the same
  named error instead of each launch discovering the
  episode independently at an hour per attempt.
"""

import os
import time

from .foundation import transfer

# The per-file wall budget's default: a healthy file
# crosses in well under a minute even with slow execs
# (the payload call is 3–8 s; the verify probe is one
# bounded exec), so 600 s prices ten healthy files'
# worth of channel weather for one file before the
# window calls it a stall. Env-tunable like the probe's
# bounds (VENUE_RUN_PROBE_TIMEOUT_S precedent) so tests
# can shrink it to watch the budget bind.
UPLOAD_BUDGET_S = 600


def upload_budget_s() -> float:
    return float(os.environ.get("VENUE_RUN_UPLOAD_BUDGET_S", str(UPLOAD_BUDGET_S)))


def channel_stall_error(dest_name: str, phase: str, elapsed_s: float, budget_s: float) -> str:
    """The named channel-stall error: the file, the phase
    it died in, and the wall it burned against its budget
    — the one string every stall refusal in the window
    returns, so a record's error names the stall class
    wherever in the window it fired."""
    return (f"channel stall: upload of {dest_name} exceeded its {budget_s:.0f}s wall budget "
            f"after {elapsed_s:.0f}s (phase: {phase}) — the session's exec channel is "
            f"stalling; the launch failed fast instead of stacking retries")


def degraded_gate(session: str, dest_name: str) -> "str | None":
    """The session-level stall gate: consult the
    launch-health journal's degradation signal for this
    session before an upload stacks retries against it.

    Not degraded → None (the common path: one journal
    read). Degraded → wait briefly (VENUE_RUN_DEGRADED_
    WAIT_S, default 30 s: a co-tenant's success may clear
    the episode) and read the signal again; a failure
    CLUSTER still standing (HEALTH_FAILURE_CLUSTER or
    more failures since the last success) refuses with
    the named channel-stall error, while a lone recent
    failure — the signal's weaker leg — proceeds after
    the wait: one transient failure must not refuse the
    next launch outright. A refusal journals nothing:
    the journal is channel evidence from real funnel
    calls, and a refusal that journaled a failure would
    keep its own cluster alive. A transfer seam without
    the detail read (a stub foundation) or an unreadable
    journal reads as no signal — the gate never invents
    one."""
    detail_fn = getattr(transfer, "_session_stall_detail", None)
    if detail_fn is None:
        return None
    try:
        detail = detail_fn(session)
    except Exception:  # noqa: BLE001 — an unreadable journal is no signal
        return None
    if not detail.get("degraded"):
        return None
    wait = float(os.environ.get("VENUE_RUN_DEGRADED_WAIT_S", "30"))
    if wait > 0:
        time.sleep(wait)
    try:
        detail = detail_fn(session)
    except Exception:  # noqa: BLE001 — an unreadable journal is no signal
        return None
    fails = int(detail.get("fails_since_ok") or 0)
    cluster = int(getattr(transfer, "HEALTH_FAILURE_CLUSTER", 2))
    if fails >= cluster:
        return (f"channel stall: session {session} reads degraded in the launch-health journal "
                f"({fails} consecutive launch failures, no success since) — refusing to stack "
                f"upload retries for {dest_name} against a stalling channel")
    return None
