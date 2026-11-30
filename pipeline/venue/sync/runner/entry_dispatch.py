#!/usr/bin/env python3
"""Venue-kind classification for the unified bin/venue-run
entry: which kind's main an invocation belongs to.

The two historical entries were record-compatible twins
over this package — a thin form (this package's main) and
a fat form (its own main in the entry) — and venue-run is
their union: one entry whose main classifies the
invocation and hands it, untouched, to the kind's own
main, so each kind keeps its exact flag surface, defaults,
and refusal forms. Classification reads only the core args
(everything before "--": what follows is the job's own
argv on the Colab form and never classifies). A flag
token's kind is read from its head (the part before any
"="), so an equals-form flag classifies as its bare form
does.

The classification, in order:

- A local-only token (--seal, --verify-sealed, --envelope,
  --union, --check-path) routes local; a Colab-only token
  (--sweep, --collect-stale, plant-git-identity, --resume,
  --seed, --daemonize, --session) routes Colab. Each set is
  a form the other kind's parser refuses, so the token is
  the caller's own declaration of the kind.
- An attach (--poll / --wait — the shared spellings whose
  grammars differ: a value flag on the Colab form, a
  boolean flag with a positional target on the local form,
  the target token the same in both) resolves its target:
  a run record under that id decides by its venue field;
  else a job manifest in one adapter tree decides by the
  tree (a name in both trees is decided by a manifest's
  declared venue — the local smoke job declares "local"
  against the Colab tree's undeclared default); else the
  record store's own scan (the core store's resolution:
  a record whose job or run id the target names). An
  attach nothing resolves refuses venue-indeterminate:
  there is no default kind for a dead target — the
  unified attach resolves run ids and job names in the
  core store for both kinds, so a target no evidence
  resolves has no venue to route to, and the refusal
  names that rather than borrowing one kind's.
- A bare dispatch (a job name with no mode token) resolves
  by the manifest trees as above; a name in neither tree
  determines no venue, and neither does an invocation
  with no positional at all — both refuse
  venue-indeterminate (below) instead of defaulting to a
  kind whose refusal they would borrow. A record likewise
  decides only by a venue field it actually carries:
  "local" or "colab"; a record carrying neither (or
  another value) determines no venue.

Loaded by path from bin/venue-run (the entry's
_load_runner_leaf form, like local_attach): everything it
needs arrives in the seams dict — the two job trees, the
record store, and the record reader — bound from the
entry module's globals at call time, so a monkeypatched
entry global is the binding classification reads.
"""

import json
from pathlib import Path


class VenueIndeterminate(Exception):
    """The invocation's (or a record's) venue cannot be
    determined from the evidence classification reads —
    no kind token, no resolvable target, no manifest, no
    carried venue field. Routing refuses with this named
    error instead of silently defaulting to a kind: a
    default would hand the invocation to a main whose
    refusals and defaults are the wrong kind's, and the
    misroute reads as that kind's verdict. The entry
    serves it as a refusal (exit 2, "venue-indeterminate:
    <detail>")."""

LOCAL_ONLY_TOKENS = (
    "--seal", "--verify-sealed", "--envelope", "--union", "--check-path",
)
COLAB_ONLY_TOKENS = (
    "--sweep", "--collect-stale", "plant-git-identity",
    "--resume", "--seed", "--daemonize", "--session",
)
ATTACH_TOKENS = ("--poll", "--wait")
# Shared value flags whose values the positional scan must
# not mistake for a target. (The kind-only value flags —
# --union, --envelope, --session, --resume — classify by
# their token before the scan ever runs.)
_VALUE_FLAGS = ("--caller", "--max")


def _core_args(args):
    core = []
    for token in args:
        if token == "--":
            break
        core.append(token)
    return core


def _head(token):
    return token.split("=", 1)[0]


def _positionals(core):
    """The core args' positional tokens, in order: every
    token that is not a flag and not a shared value flag's
    value. The attach flags scan as booleans here — on the
    Colab form the target is the value after --poll/--wait,
    on the local form it is the positional; in both forms
    that token is the first positional this scan serves. An
    equals-form attach flag (--poll=<id>) contributes its
    value as that positional."""
    out = []
    i = 0
    while i < len(core):
        token = core[i]
        if _head(token) in ATTACH_TOKENS and "=" in token:
            out.append(token.split("=", 1)[1])
            i += 1
            continue
        if token in _VALUE_FLAGS:
            i += 2
            continue
        if token.startswith("-"):
            i += 1
            continue
        out.append(token)
        i += 1
    return out


def _manifest_venue(path):
    try:
        job = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    return job.get("venue") if isinstance(job, dict) else None


def _job_kind(name, seams):
    """The kind a job name belongs to, by its manifests:
    the tree that holds it, with a declared venue deciding
    a name both trees hold. None when neither tree holds
    it."""
    local_manifest = seams["local_jobs"] / name / "job.json"
    colab_manifest = seams["colab_jobs"] / name / "job.json"
    local_has = local_manifest.exists()
    colab_has = colab_manifest.exists()
    if local_has and colab_has:
        if _manifest_venue(local_manifest) == "local":
            return "local"
        if _manifest_venue(colab_manifest) == "colab":
            return "colab"
        return "colab"
    if local_has:
        return "local"
    if colab_has:
        return "colab"
    return None


def _record_kind(rec):
    """The kind a record's venue field decides: "local"
    or "colab", the two values a record can carry. Any
    other value — a missing field, a legacy face —
    decides nothing (None): the record's venue cannot
    be determined, and the caller refuses
    venue-indeterminate rather than defaulting."""
    venue = rec.get("venue")
    if venue == "local":
        return "local"
    if venue == "colab":
        return "colab"
    return None


def _attach_kind(target, seams):
    rec = seams["load_run_record"](target)
    if rec is not None:
        kind = _record_kind(rec)
        if kind is None:
            raise VenueIndeterminate(
                f"run record {target!r} carries no determinate venue "
                f"(venue={rec.get('venue')!r})")
        return kind
    kind = _job_kind(target, seams)
    if kind is not None:
        return kind
    # The core store's own resolution, mirrored: scan the
    # store's stems through the record reader for a record
    # whose run id or job the target names.
    runs = seams["runs"]
    try:
        stems = sorted(p.stem for p in Path(runs).glob("*.json"))
    except OSError:
        stems = []
    for stem in stems:
        rec = seams["load_run_record"](stem)
        if rec is None:
            continue
        if rec.get("run_id") == target or rec.get("job") == target:
            kind = _record_kind(rec)
            if kind is None:
                raise VenueIndeterminate(
                    f"run record {rec.get('run_id')!r} carries no determinate "
                    f"venue (venue={rec.get('venue')!r})")
            return kind
    raise VenueIndeterminate(
        f"attach target {target!r} resolves to no run record and "
        "no job manifest; its venue cannot be determined")


def classify(args, seams):
    """Route one invocation: "local" or "colab". Pure over
    the seams — no state of its own, no writes. Raises
    VenueIndeterminate when no evidence determines the
    venue; the entry serves that as the refusal."""
    core = _core_args(list(args))
    heads = [_head(token) for token in core]
    if any(head in LOCAL_ONLY_TOKENS for head in heads):
        return "local"
    if any(head in COLAB_ONLY_TOKENS for head in heads):
        return "colab"
    positionals = _positionals(core)
    if any(head in ATTACH_TOKENS for head in heads):
        if not positionals:
            raise VenueIndeterminate(
                "the attach invocation names no target; its venue "
                "cannot be determined")
        return _attach_kind(positionals[0], seams)
    if not positionals:
        option_like = next((h for h in heads if h.startswith("--")), None)
        if option_like is not None:
            # A lone option-like token is the refusal's own
            # specimen (a flag consumed as a value elsewhere
            # is the claim seam's refusal; here nothing was
            # named at all): the message names the token, as
            # the option-like refusal the kinds serve does.
            raise VenueIndeterminate(
                f"the invocation names no job and no target; its "
                f"option-like token {option_like!r} determines no venue")
        raise VenueIndeterminate(
            "the invocation names no job and no target; its venue "
            "cannot be determined")
    kind = _job_kind(positionals[0], seams)
    if kind is None:
        raise VenueIndeterminate(
            f"job {positionals[0]!r} is in neither adapter's manifest "
            "tree; its venue cannot be determined")
    return kind
