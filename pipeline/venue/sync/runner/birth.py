#!/usr/bin/env python3
"""The birth face: a fresh record's claiming launcher, and
the launch-lost verdict that reads it.

Every fresh record is born at one seam (records.
claim_first_save), and the claim stamps the record's birth
face: birth_pid, the claiming process's own pid, and
birth_form, the form the record was claimed under — the
claim site's declaration (claims.pre_claim's daemonize,
local_birth's local, colab_envelope's envelope) or the
default, foreground, for the attached dispatch's claim.
save_record never rewrites the stamps: a resume's plain
save keeps the birth the record was claimed with, which
is the daemon-child adoption form — the adopted record's
birth face is its parent's claim, and its driver stamp
(daemon_child_pid) is what its own verdicts read.

The stamps exist because the forms were not equally
decidable when their launcher died. A daemonized fire was
always decidable: its claim carries the deadline and the
child pid, and claims.claim_lost / daemon_orphan settle
it from those alone. A foreground fire carried nothing —
no pid, no form, no deadline — so a launcher killed after
the claim but before any launch stamp landed left a
record indistinguishable from a machinery freeze, and
the only verdict that could reach it was the
stale-starting clock: a two-hour time proxy over launcher
stamps, behind a venue session read. The specimen
(2026-12-04): three foreground fires of one job, killed
by the scheduler ops route's killpg during a minutes-long
pre-acquire stretch after a restart, froze at "starting"
with no evidence on the record that anything had died.

launch_lost is the birth face's verdict, and it is pid
evidence alone, no clock: a starting record whose birth
form is not the daemonize form, carrying no daemon child
stamp, no launch_at / launch_confirmed_at, and no
session stamp — the launch never began — whose birth
pid is provably dead is lost NOW, at any record age. A
live birth pid is never lost, at any age either: the
pre-acquire stretch that killed the specimens is
legitimately minutes long, and a launcher inside it is
healthy exactly as long as it lives. The boundaries are
the neighbouring classes': a record with any launch
stamp or a session is past this verdict — its truth is
the reconciles' and the stale-starting clock's; a
daemonize-form record is claims' classes' alone (its
birth pid is the parent's, dead by design the moment the
child spawns); a shard set's parent is excluded on its
shard_run_ids stamp — born at the seam in "starting" but
not a launch: its claiming process exits at submission
by design, and the set, not the submitter, drives its
state; and a pre-change record, carrying no
birth stamps, never settles here — the time proxy
remains its only verdict, as before.
"""

import json

from .claims import pid_alive
from .foundation import RUNS
from .records import is_shard_parent, mark_terminal


def launch_lost(rec: dict) -> bool:
    """True exactly when the record's birth face decides
    it lost: "starting", the launch never began (no
    launch_at, no launch_confirmed_at, no session stamp),
    a non-daemonize birth form declared, no daemon child
    stamp riding the record, and the birth pid provably
    dead. Any missing stamp is undecidable, never lost —
    a malformed pid is not a dead one."""
    if rec.get("state") != "starting":
        return False
    if is_shard_parent(rec):
        return False
    if rec.get("launch_at") or rec.get("launch_confirmed_at"):
        return False
    if rec.get("session"):
        return False
    form = rec.get("birth_form")
    if not form or form == "daemonize":
        return False
    if rec.get("daemon_child_pid") is not None:
        return False
    pid = rec.get("birth_pid")
    if not isinstance(pid, int) or pid <= 0:
        return False
    return not pid_alive(pid)


def settle_launch_lost(rec: dict) -> dict:
    """The birth-lost settle, claims.settle_daemon_
    orphan's twin: the record terminalizes failed /
    launch-lost naming its dead birth launcher and its
    form, and the finding names the re-drive."""
    mark_terminal(rec, "failed", launch_lost=True, error=f"record still 'starting' with its birth launcher (pid {rec.get('birth_pid')}, form '{rec.get('birth_form')}') dead and no launch begun: the launcher died after claiming the record, before the launch landed; relaunch with --resume {rec['run_id']} to retry")
    return {"run_id": rec["run_id"], "job": rec.get("job"), "action": "marked failed (launch-lost): birth-lost 'starting' record whose birth launcher died pre-launch; relaunch with --resume RUN_ID"}


def settle_launch_losts() -> list[dict]:
    """The birth-lost closing pass over the record store,
    claims.settle_daemon_orphans' sibling: every
    "starting" record the birth face decides as lost
    terminalizes through settle_launch_lost, on the
    record's own stamps alone — no venue read, no clock —
    so it rides the standing collector beside the
    daemon-orphan pass and closes the foreground records
    no census branch reaches promptly (a fire whose
    launcher died in pre-acquire, on a venue whose census
    cadence is the only other reader). Per-record
    non-raising: one bad record never stops the pass."""
    findings = []
    if not RUNS.exists():
        return findings
    for f in sorted(RUNS.glob("*.json")):
        try:
            rec = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if rec.get("state") != "starting":
            continue
        try:
            if launch_lost(rec):
                findings.append(settle_launch_lost(rec))
        except Exception:  # noqa: BLE001 — per-record isolation
            continue
    return findings
