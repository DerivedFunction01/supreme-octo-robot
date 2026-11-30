#!/usr/bin/env python3
"""Run records: persistence, terminal states, the outbox event.

A run's record (results/runs/<run_id>.json) is the runner's
state of record; this leaf owns writing it, reading it back,
and the exactly-one run-terminal event a terminal transition
appends to the UI outbox.
"""

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from .foundation import REPO, RUNS, VENUE, now, staged_write
from .outcome import classify_outcome


def _prepare(rec: dict) -> None:
    # Shape uniformity: last_evidence_at exists
    # on every record from its first save — initialized to
    # the record's birth, so a never-collected record's
    # evidence age reads as its whole life (the orphan
    # signal the restart-reconciliation sweep keys on)
    # instead of the field being absent and indistinguishable
    # from a reader's bug. Successful session reads are its
    # only later writers; a failed read never freshens it.
    if not rec.get("last_evidence_at") and rec.get("started_at"):
        rec["last_evidence_at"] = rec["started_at"]
    # Venue key (S5, plan §7 V1): stamped at write time, like
    # the lease records'; no reader defaults it (§10.3).
    rec.setdefault("venue", VENUE)
    # Outcome class (wall-clock plan, step 2): derived on
    # every save from the record's own evidence through the
    # one classifier (outcome.classify_outcome), so a
    # terminal record from either venue's writer carries the
    # same separation of never-ran causes from ran verdicts.
    # A non-terminal record carries no class — a resumed run
    # sheds its prior attempt's class with its state.
    outcome = classify_outcome(rec)
    if outcome is not None:
        rec["outcome_class"] = outcome
    else:
        rec.pop("outcome_class", None)


def save_record(rec: dict) -> None:
    _prepare(rec)
    RUNS.mkdir(parents=True, exist_ok=True)
    # Through the unified writer (S5, plan §4.15): the plain
    # in-place write this was is exactly the truncate-then-
    # denied class the writer's protocol makes impossible —
    # a denied save now leaves the standing record intact.
    staged_write(RUNS / f"{rec['run_id']}.json", json.dumps(rec, indent=2).encode())


# A fresh launch's id is minted from a second-resolution
# timestamp, so two launches of the same job inside one second
# mint the same id — and with unconditional saves, the second
# run silently absorbed the first's record and results dir
# (specimen: parallel shards of one job launched in
# the same second; one record survived, the other shard's
# outputs were lost, no error at either launch). The first
# save therefore CLAIMS the id: an exclusive-create write that
# never overwrites an existing record file (live, terminal,
# or torn), suffixing -2, -3, … until a free id answers. The
# claim is the first save — no placeholder window — and the
# common case keeps the unsuffixed id byte-identical.
#
# The claim itself is atomic (Chair VIII
# commission): the original exclusive-create wrote the bytes
# directly into the claimed file, so a write denied mid-write
# by the host's flap — or a process killed mid-write — left
# a 0-byte or torn file AT the claimed name: the id stayed
# consumed, the record read as a phantom run, and a
# dispositioned record zeroed this way had to be
# reconstructed by hand (specimens: specimen-gate
# …T072747Z born 0-byte; this seat's clone-probe …T092512Z
# likewise). The claim now stages the complete bytes beside
# the target through the unified writer, then claims the
# name with os.link — a hard link is an exclusive create
# whose content is already complete: the name either appears
# with the full record or not at all. A rename would
# silently overwrite the very occupant the claim exists to
# refuse; a link refuses it (FileExistsError) exactly as
# O_EXCL did. A DENIED link creates nothing and consumes no
# id — the same candidate retries a few times against the
# wave's single-operation denials, then the launch fails
# loudly with the id still free for its retry.
CLAIM_ATTEMPTS = 100
CLAIM_LINK_RETRIES = 3
CLAIM_LINK_RETRY_S = 0.3


def claim_first_save(rec: dict) -> str:
    """Write a fresh run's record for the first time, claiming
    its run_id atomically; returns the claimed id (rec updated
    to match). Raises RuntimeError when no suffix within
    CLAIM_ATTEMPTS is free — loud, never an overwrite."""
    _prepare(rec)
    RUNS.mkdir(parents=True, exist_ok=True)
    base = rec["run_id"]
    for n in range(1, CLAIM_ATTEMPTS + 1):
        candidate = base if n == 1 else f"{base}-{n}"
        rec["run_id"] = candidate
        payload = json.dumps(rec, indent=2).encode()
        stage = RUNS / f".{candidate}.json.claim-{os.getpid()}"
        target = RUNS / f"{candidate}.json"
        try:
            staged_write(stage, payload)
            for attempt in range(CLAIM_LINK_RETRIES + 1):
                try:
                    os.link(stage, target)
                    break
                except FileExistsError:
                    raise
                except PermissionError:
                    if attempt == CLAIM_LINK_RETRIES:
                        raise
                    time.sleep(CLAIM_LINK_RETRY_S)
        except FileExistsError:
            continue
        finally:
            stage.unlink(missing_ok=True)
        return candidate
    rec["run_id"] = base
    raise RuntimeError(f"no free run id for {base} in {CLAIM_ATTEMPTS} attempts")


TERMINAL_STATES = ("complete", "failed", "orphaned")

# A non-terminal record whose collector has not touched it
# in this bound reads as unattended (collector_stale) —
# the display bound; the scheduler's restart sweep applies
# its own longer escalation bound to the same stamps.
COLLECTOR_STALE_S = 600


def stamp_collector(rec: dict, caller: "str | None" = None) -> None:
    """One collector touch: the launching poll loop, a --poll
    reconcile, a finalize — every process that works the
    record toward its terminal state stamps when it touched
    the record and, when it knows its name, who it is. A
    record frozen after its collector's death (the VM
    restart class) is then self-describing: who was
    collecting, and when they stopped."""
    rec["collector_at"] = now()
    if caller:
        rec["collector"] = caller


def collector_stale(rec: dict, at: "float | None" = None) -> bool:
    """Derived, never stored: a non-terminal record is
    collector-stale when its freshest collector stamp
    (collector_at, falling back through last_evidence_at
    to started_at for pre-cure records) is older than
    COLLECTOR_STALE_S. Staleness names ATTENDANCE only —
    the job's truth stays session-side, resolved by a poll."""
    if rec.get("state") in TERMINAL_STATES:
        return False
    stamp = rec.get("collector_at") or rec.get("last_evidence_at") or rec.get("started_at")
    if not stamp:
        return False
    try:
        epoch = datetime.fromisoformat(str(stamp)).timestamp()
    except ValueError:
        return False
    return (time.time() if at is None else at) - epoch > COLLECTOR_STALE_S


def load_run_record(run_id: str) -> dict | None:
    try:
        rec = json.loads((RUNS / f"{run_id}.json").read_text())
    except (OSError, json.JSONDecodeError):
        return None
    return rec if isinstance(rec, dict) else None


def newest_record_for_job(job_name: str) -> dict | None:
    """The newest run record a job name resolves to, across
    every venue kind in the core store: greatest started_at
    wins, run id breaks a tie. The attach verb's target
    resolution lives here — an attach addressed by job name
    names the job's latest run wherever it ran; the
    venue-specific leaves keep their own scoped forms for
    their own guards. None when the job has no record."""
    if not RUNS.exists():
        return None
    best = None
    best_key = None
    for path in RUNS.glob("*.json"):
        rec = load_run_record(path.stem)
        if rec is None or rec.get("job") != job_name:
            continue
        key = (str(rec.get("started_at") or ""), str(rec.get("run_id") or ""))
        if best_key is None or key > best_key:
            best, best_key = rec, key
    return best


# Shard composition: a long job's work splits into a SET of
# solo runs under one parent record, so the set fails — and
# re-fires — at shard granularity. The stamps are the
# composition's whole contract, defined here so every
# reader (the set's submission leaf, the parent reading in
# the attach path, and the callers building against the
# set) reads one shape:
#
# - a SHARD record carries shard_parent (the parent's run
#   id), shard_index (0-based within the set), and
#   shard_count (the set's size);
# - the PARENT record carries shard_run_ids (the shard run
#   ids in index order) and shard_count;
# - a plain run carries neither.
#
# The stamps enter a solo run through the dispatch
# environment — the VENUE_SHARD_* trio the shard-set leaf
# exports for each fire — read here so the entry, the
# leaf, and the tests share one reader. A shard's own
# script reads the same indices back as SHARD_PARENT /
# SHARD_INDEX / SHARD_COUNT in its launch environment
# (the launch wrapper stamps them from the record).
SHARD_ENV_KEYS = (
    "VENUE_SHARD_PARENT",
    "VENUE_SHARD_INDEX",
    "VENUE_SHARD_COUNT",
)


# Venue fragility classes: the shard form's trigger is
# the venue's fragility, never job length alone. A
# persistent venue — the local machines: standing hosts,
# no session deadline, no drop horizon — never triggers
# the form, whatever a job's duration; native local work
# fires whole and the machinery does not tax it with a
# shard form. A fragile venue — a Colab-class session,
# with a deadline and observed drop/restart behaviour —
# is where a caller declares granularity, priced against
# that horizon. Venue kinds outside the mapping are
# persistent by default: the form is opt-in per class,
# never assumed.
VENUE_FRAGILITY = {"local": "persistent", "colab": "fragile"}


def venue_fragility(venue) -> str:
    """The fragility class of a venue kind: "fragile" for
    the session-deadline classes, "persistent" otherwise."""
    return VENUE_FRAGILITY.get(venue or "", "persistent")


# Failure-history pricing: the venue class is the prior;
# the run-record store's own history is the evidence, and
# evidence outranks the prior. A venue or session that
# has dropped similar work repeatedly prices as fragile
# whatever its class; a clean recent history prices down.
# The seam serves the reading — counts, rates, and a
# derived class with its thresholds named here — and the
# caller's granularity price stands on it; the price is
# never a guess where a record exists.
HISTORY_WINDOW_DAYS = 7
HISTORY_FRAGILE_MIN_EVENTS = 2
HISTORY_FRAGILE_MIN_RATE = 0.25
HISTORY_STEADY_MIN_RUNS = 3


def job_family(job_name: str) -> str:
    """A job's family: its name with a trailing variant
    number stripped (gate2 -> gate), so sibling jobs of
    one commission read as one family's history."""
    stem = job_name.rstrip("0123456789")
    return stem[:-1] if stem.endswith("-") and stem != job_name else stem


def failure_history(records, *, job=None, venue=None, session=None,
                    target=None, days=HISTORY_WINDOW_DAYS, now_dt=None) -> dict:
    """The failure-history reading over a record set:
    records in scope (same job family; venue, session, or
    target when named) inside the recent window, counted
    by outcome. Orphaned records are the pure drop signal
    — the venue vanished under the run; failed records
    count as events beside them. The derived class:
    fragile when the event count and rate both clear
    their floors, steady when enough runs completed with
    no events, no-history when the window holds nothing,
    mixed otherwise."""
    if now_dt is None:
        now_dt = datetime.now(timezone.utc)
    cutoff = now_dt.timestamp() - days * 86400
    family = job_family(job) if job else None
    runs = complete = failed = orphaned = running = 0
    for rec in records:
        if family is not None and job_family(str(rec.get("job") or "")) != family:
            continue
        if venue is not None and rec.get("venue") != venue:
            continue
        if session is not None and rec.get("session") != session:
            continue
        if target is not None and rec.get("target") != target:
            continue
        started = rec.get("started_at")
        try:
            started_ts = datetime.fromisoformat(str(started)).timestamp()
        except (TypeError, ValueError):
            continue
        if started_ts < cutoff:
            continue
        runs += 1
        state = rec.get("state")
        if state == "complete":
            complete += 1
        elif state == "failed":
            failed += 1
        elif state == "orphaned":
            orphaned += 1
        elif state not in TERMINAL_STATES:
            running += 1
    events = failed + orphaned
    rate = round(events / runs, 3) if runs else 0.0
    if runs == 0:
        history_class = "no-history"
    elif events >= HISTORY_FRAGILE_MIN_EVENTS and rate >= HISTORY_FRAGILE_MIN_RATE:
        history_class = "fragile"
    elif runs >= HISTORY_STEADY_MIN_RUNS and events == 0:
        history_class = "steady"
    else:
        history_class = "mixed"
    return {
        "history_class": history_class,
        "job_family": family,
        "venue": venue,
        "session": session,
        "target": target,
        "window_days": days,
        "runs": runs,
        "complete": complete,
        "failed": failed,
        "orphaned": orphaned,
        "running": running,
        "events": events,
        "event_rate": rate,
    }


def store_failure_history(**scope) -> dict:
    """failure_history over the run-record store itself:
    every record the store carries, read for the reading
    (an unreadable record is skipped, never fatal)."""
    records = []
    if RUNS.exists():
        for path in RUNS.glob("*.json"):
            try:
                records.append(json.loads(path.read_text()))
            except (ValueError, OSError):
                continue
    return failure_history(records, **scope)


def shard_stamp_from_env(env) -> "dict | None":
    """The shard stamp a dispatch environment declares, or
    None when it declares none. A partial trio, an empty
    parent, a non-integer index or count, a count under 1,
    or an index outside the set is a defective declaration
    and raises ValueError naming the defect — a shard
    stamp is never half-applied."""
    present = {key: env.get(key) for key in SHARD_ENV_KEYS}
    if all(value is None for value in present.values()):
        return None
    missing = [key for key, value in present.items() if value is None]
    if missing:
        raise ValueError(
            f"shard env incomplete: missing {', '.join(missing)}")
    parent = present["VENUE_SHARD_PARENT"]
    if not parent:
        raise ValueError("shard env incomplete: VENUE_SHARD_PARENT is empty")
    try:
        index = int(present["VENUE_SHARD_INDEX"])
        count = int(present["VENUE_SHARD_COUNT"])
    except (TypeError, ValueError):
        raise ValueError(
            "shard env: VENUE_SHARD_INDEX and VENUE_SHARD_COUNT "
            "must be integers") from None
    if count < 1:
        raise ValueError(
            f"shard env: VENUE_SHARD_COUNT must be at least 1, got {count}")
    if not 0 <= index < count:
        raise ValueError(
            f"shard env: VENUE_SHARD_INDEX {index} is outside "
            f"a set of {count}")
    return {"shard_parent": parent, "shard_index": index,
            "shard_count": count}


def is_shard(rec: dict) -> bool:
    """A record is a shard when it carries its parent's id."""
    return bool(rec.get("shard_parent"))


def is_shard_parent(rec: dict) -> bool:
    """A record is a set's parent when it carries the
    shard run ids (in index order)."""
    return isinstance(rec.get("shard_run_ids"), list)


def stamp_parent(rec: dict, shard_run_ids) -> None:
    """Carry the set on the parent record: the shard run
    ids in index order, and the set's size."""
    rec["shard_run_ids"] = list(shard_run_ids)
    rec["shard_count"] = len(shard_run_ids)


def shard_set_state(shard_records) -> dict:
    """The set's derived state over its shard records in
    index order (None where a record does not load): the
    set is complete only when every shard is complete;
    failed when every shard has settled and at least one
    settled short of complete — the failed indices named,
    so a set's failure reads "shard k of M failed" from
    its own record set; running otherwise, with the
    counts a reader serves. A missing record never
    settles a set: it reads running with its index named
    in missing_indices, and re-fire is its cure."""
    complete = 0
    settled = 0
    running = 0
    failed_indices = []
    missing_indices = []
    for index, rec in enumerate(shard_records):
        if rec is None:
            missing_indices.append(index)
            continue
        state = rec.get("state")
        if state == "complete":
            complete += 1
            settled += 1
        elif state in TERMINAL_STATES:
            failed_indices.append(index)
            settled += 1
        else:
            running += 1
    if missing_indices or running:
        derived = "running"
    elif failed_indices:
        derived = "failed"
    else:
        derived = "complete"
    return {
        "state": derived,
        "count": len(shard_records),
        "complete": complete,
        "settled": settled,
        "running": running,
        "failed_indices": failed_indices,
        "missing_indices": missing_indices,
    }


def outbox_path() -> Path:
    # The UI outbox lives in the runner var dir (the panel's own
    # var_dir() convention: $VENUE_RUNNER_VAR, else the repo's var).
    return Path(os.environ.get("VENUE_RUNNER_VAR", REPO / "var")) / "ui-outbox.jsonl"


def emit_terminal_event(rec: dict) -> bool:
    """Append the run's one run-terminal event to the UI outbox.

    The lease core already appends its own kinds there (the
    lease-extended chain the adoption census reads is the
    precedent); a run's terminal transition is the runner's kind.
    Guarded on the record: terminal_event_state stamps the state
    the event announced, so a second terminal observation of the
    same run (a --poll after the foreground poller finished, a
    sweep after a finalize) never double-announces — while a
    resumed run, whose resume clears the stamp, announces its new
    terminal state afresh. Best-effort: a failed append stamps
    nothing, so a later transition may retry it. Returns True
    when it appended."""
    if rec.get("terminal_event_state") == rec.get("state"):
        return False
    path = outbox_path()
    seq = 0
    try:
        lines = path.read_text().splitlines()
        for line in reversed(lines):
            if line.strip():
                try:
                    seq = int(json.loads(line).get("seq", 0))
                except (ValueError, json.JSONDecodeError):
                    seq = len(lines)
                break
    except OSError:
        seq = 0
    event = {
        "seq": seq + 1,
        "ts": now(),
        "kind": "run-terminal",
        "detail": {"run_id": rec["run_id"], "job": rec.get("job"), "caller": rec.get("caller"), "state": rec["state"], "session": rec.get("session"), "venue": rec.get("venue")},
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as fh:
            fh.write(json.dumps(event) + "\n")
    except OSError:
        return False
    rec["terminal_event_state"] = rec["state"]
    rec["terminal_event_at"] = event["ts"]
    return True


# Post-terminal hooks: work a terminal transition itself
# triggers, registered by the module that owns the work
# (pull registers the collection contention re-offer). A
# hook runs after the transition's saves, on the terminal
# record; a hook that raises never breaks the transition
# it rides — the terminal write already landed.
_TERMINAL_HOOKS: list = []


def register_terminal_hook(hook) -> None:
    """Register a callable(rec) run on every terminal
    transition mark_terminal performs."""
    _TERMINAL_HOOKS.append(hook)


def mark_terminal(rec: dict, state: str, **fields) -> None:
    """Move a launched run to a terminal state: record update,
    save, and its exactly-one run-terminal outbox event."""
    rec.update(state=state, **fields)
    save_record(rec)
    if emit_terminal_event(rec):
        save_record(rec)
    for hook in list(_TERMINAL_HOOKS):
        try:
            hook(rec)
        except Exception:  # noqa: BLE001 — a hook never breaks the terminal write it rides
            pass
