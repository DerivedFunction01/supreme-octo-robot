#!/usr/bin/env python3
"""The local dispatch's venue-state legs (venue-state
mechanism, step 4): the shape's target resolution, the
--target pin, and the saturation read, composed before
the lease registration in bin/venue-run's local main.

The shape's target names the venue, and its state file —
read here, before the lease registration or any SSH
step — carries the saturation verdict refused on below
and the free fraction the share stamp sizes from. A
stale or absent file refuses nothing: the surface's
silence is not a verdict.

The pin doctrine (census 1.6/5.2 — the Colab form's
--session discipline, ported): the named target binds,
or the launch refuses here, before the lease
registration, any record birth, or any SSH step beyond
the transport's own ensure — naming the pin and the
reason, never substituting the shape's machine. A
binding pin also names the venue-state surface the legs
read.
"""


def venue_state_legs(job_name, job, target_pin, seams):
    """Resolve the dispatch's venue-state legs. Returns
    (error, legs): error is the refusal text (the caller
    fails with it), legs carries {shape_id, shape_entry,
    target_id, venue_state} for the dispatch tail."""
    shape_id = job.get("shape") or "local"
    shape_entry, target_id, _shape_target = seams["shape_target"](shape_id)
    if target_pin is not None:
        pinned_target = seams["local_targets"]().get(target_pin)
        if pinned_target is None:
            return (f"job {job_name}: --target {target_pin!r} names no local target (config/lease.json venue_targets.local) — a pin is honoured or refused, never substituted", None)
        if not seams["ensure_transport"](pinned_target):
            return (f"job {job_name}: pin-unavailable: target {target_pin!r} does not answer — its transport could not be ensured; refusing the pinned launch rather than substituting another target", None)
        target_id = target_pin
    venue_state = None
    if target_id:
        venue_state = seams["load_state"](target_id)
        saturation = seams["saturation_refusal"](venue_state)
        if saturation:
            return (f"job {job_name}: {saturation}", None)
    return (None, {"shape_id": shape_id, "shape_entry": shape_entry, "target_id": target_id, "venue_state": venue_state})
