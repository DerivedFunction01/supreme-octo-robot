"""Pins for bin/derivative-watcher, a programme's SPEC
S8 external watcher: fixture programme
trees in scratch, fixed clocks, fake poster/sender seams —
the zero-staffed clean run, the past-interval replacement,
the hand-back checklist returns, the next-step commission,
and the missed-cycle escalation.
"""

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

BIN = Path(__file__).resolve().parents[1] / "bin" / "derivative-watcher"
SPEC = importlib.util.spec_from_loader("derivative_watcher", loader=None)
MOD = importlib.util.module_from_spec(SPEC)
MOD.__dict__["__file__"] = str(BIN)
with open(BIN, encoding="utf-8") as fh:
    code = fh.read()
exec(compile(code, str(BIN), "exec"), MOD.__dict__)

NOW = datetime(2026, 11, 28, 12, 0, 0, tzinfo=timezone.utc)


def iso(dt):
    return dt.astimezone(timezone.utc).isoformat()


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class FakeSeams:
    def __init__(self):
        self.items = []
        self.sends = []

    def poster(self, payload, at):
        self.items.append(payload)

    def sender(self, chat_id, text, envelope_id):
        self.sends.append((chat_id, text, envelope_id))
        return {"ok": True}


class WatcherCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(self._cleanup_env)
        self._old_env = dict(os.environ)
        self.prog = self.tmp / "programme"
        self.state = self.tmp / "watcher-state"
        write(self.prog / "lanes" / "01-coordinator.md",
              "# Lane 01-coordinator — Coordinator / watcher seat\n")
        write(self.prog / "lanes" / "04-ir-cascade.md",
              "# Lane 04-ir-cascade — IR cascade\n")
        # Goal files predate the programme's start: aged, so
        # both lanes read dormant until a record or a fresh
        # checkpoint staffs them.
        aged = (NOW - timedelta(hours=2)).timestamp()
        for slug in ("01-coordinator", "04-ir-cascade"):
            os.utime(self.prog / "lanes" / ("%s.md" % slug),
                     (aged, aged))
        write(self.prog / "register" / "knowns.csv",
              "id,term\n1,a\n2,b\n3,c\n")
        write(self.prog / "register" / "FEATURES.md",
              "# Features\n| `a` | x |\n| `b` | y |\n")
        write(self.prog / "data" / "oracle" / "panel.csv", "x\n")
        os.environ["DERIVATIVE_WATCHER_PROGRAMME"] = str(self.prog)
        os.environ["DERIVATIVE_WATCHER_STATE"] = str(self.state)
        os.environ["DERIVATIVE_WATCHER_ROUTES"] = str(
            self.state / "routes.json"
        )
        self.seams = FakeSeams()

    def _cleanup_env(self):
        os.environ.clear()
        os.environ.update(self._old_env)

    def cycle(self, now=NOW):
        return MOD.run_cycle(
            now, poster=self.seams.poster, sender=self.seams.sender
        )

    def test_zero_staffed_lanes_run_clean(self):
        hb = self.cycle()
        self.assertEqual(hb["lanes_total"], 2)
        self.assertEqual(hb["lanes_staffed"], 0)
        self.assertEqual(hb["actuations"], [])
        self.assertEqual(hb["register_counts"]["knowns_rows"], 3)
        self.assertEqual(hb["store_counts"]["oracle"], 1)
        lines = (self.state / "heartbeat.jsonl").read_text(
            encoding="utf-8"
        ).splitlines()
        self.assertEqual(len(lines), 1)

    def test_cycle_mirrors_into_the_programme_repo(self):
        hb = self.cycle()
        mirror = self.prog / "harvest" / "watcher-status.jsonl"
        lines = mirror.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        mirrored = json.loads(lines[0])
        self.assertEqual(mirrored["ts"], hb["ts"])
        self.assertEqual(
            mirrored["lanes_staffed"], hb["lanes_staffed"])

    def test_dormant_lanes_are_counted_not_chased(self):
        hb = self.cycle()
        states = {e["slug"]: e["state"] for e in hb["lanes"]}
        self.assertEqual(
            states,
            {"01-coordinator": "dormant", "04-ir-cascade": "dormant"},
        )
        self.assertEqual(hb["actuations"], [])

    def test_pricing_report_staffs_lane_by_family_token(self):
        report = self.prog / "pricing" / "ir-pass1.md"
        write(report, "# IR pass 1\n")
        stamp = (NOW - timedelta(minutes=5)).timestamp()
        os.utime(report, (stamp, stamp))
        hb = self.cycle()
        lane = {e["slug"]: e for e in hb["lanes"]}["04-ir-cascade"]
        self.assertTrue(lane["staffed"])
        self.assertEqual(lane["state"], "live")
        self.assertEqual(lane["records"], 1)
        self.assertEqual(hb["actuations"], [])

    def test_goal_file_checkpoint_keeps_lane_live(self):
        write(
            self.prog / "harvest" / "04-ir-cascade-checkpoint.json",
            json.dumps({
                "lane": "04-ir-cascade",
                "kind": "checkpoint",
                "ts": iso(NOW - timedelta(minutes=40)),
            }),
        )
        stamp = (NOW - timedelta(minutes=5)).timestamp()
        goal = self.prog / "lanes" / "04-ir-cascade.md"
        os.utime(goal, (stamp, stamp))
        hb = self.cycle()
        lane = {e["slug"]: e for e in hb["lanes"]}["04-ir-cascade"]
        self.assertEqual(lane["state"], "live")
        self.assertEqual(
            lane["last_record_at"], iso(NOW - timedelta(minutes=5)))
        self.assertEqual(hb["actuations"], [])

    def test_past_interval_lane_is_replaced_once(self):
        write(
            self.prog / "harvest" / "04-ir-cascade-checkpoint.json",
            json.dumps({
                "lane": "04-ir-cascade",
                "kind": "checkpoint",
                "ts": iso(NOW - timedelta(minutes=20)),
            }),
        )
        hb = self.cycle()
        kinds = [a["kind"] for a in hb["actuations"]]
        self.assertEqual(kinds, ["replace-lane"])
        self.assertEqual(len(self.seams.items), 1)
        hb2 = self.cycle(NOW + timedelta(minutes=15))
        self.assertEqual(hb2["actuations"], [])

    def test_below_bar_handback_missing_residue_is_returned(self):
        write(
            self.prog / "harvest" / "handback-04.json",
            json.dumps({
                "lane": "04-ir-cascade",
                "kind": "hand-back",
                "verdict": "below-bar",
                "ts": iso(NOW - timedelta(minutes=2)),
                "forms_tried": ["invented sideways probe"],
                "next_exploration": "era splits",
            }),
        )
        hb = self.cycle()
        kinds = [a["kind"] for a in hb["actuations"]]
        self.assertEqual(kinds, ["return-incomplete"])
        title = self.seams.items[0]["title"]
        self.assertIn("residue", title)
        self.assertIn("not from S7's enumerated list", title)

    def test_single_feature_exhaustion_is_returned_on_sight(self):
        write(
            self.prog / "harvest" / "handback-04.json",
            json.dumps({
                "lane": "04-ir-cascade",
                "kind": "hand-back",
                "verdict": "exhausted",
                "ts": iso(NOW - timedelta(minutes=2)),
                "forms_tried": ["new anchor families"],
                "residue": {
                    "specimens": ["s1"],
                    "killed_by": "anchor veto",
                    "pricing": "0.71 / 0.88",
                },
                "undecidability_proof": "specimen s1 inseparable",
                "pricing_features": "single",
            }),
        )
        hb = self.cycle()
        kinds = [a["kind"] for a in hb["actuations"]]
        self.assertEqual(kinds, ["return-incomplete"])
        title = self.seams.items[0]["title"]
        self.assertIn("single-feature", title)
        self.assertIn("combination_pricing", title)

    def test_complete_below_bar_handback_stands(self):
        write(
            self.prog / "harvest" / "handback-04.json",
            json.dumps({
                "lane": "04-ir-cascade",
                "kind": "hand-back",
                "verdict": "below-bar",
                "ts": iso(NOW - timedelta(minutes=2)),
                "forms_tried": ["era splits", "threshold recalibrations"],
                "residue": {
                    "specimens": ["s1", "s2"],
                    "killed_by": "spanning veto",
                    "pricing": "0.62 / 0.81",
                },
                "next_exploration": "class splits",
            }),
        )
        hb = self.cycle()
        self.assertEqual(hb["actuations"], [])
        lane = [e for e in hb["lanes"] if e["slug"] == "04-ir-cascade"]
        self.assertEqual(lane[0]["state"], "finished")

    def test_finished_lane_next_step_is_commissioned_once(self):
        write(
            self.prog / "harvest" / "handback-04.json",
            json.dumps({
                "lane": "04-ir-cascade",
                "kind": "hand-back",
                "verdict": "at-bar",
                "ts": iso(NOW - timedelta(minutes=2)),
                "next_step": "era-split re-price on the enlarged set",
            }),
        )
        hb = self.cycle()
        kinds = [a["kind"] for a in hb["actuations"]]
        self.assertEqual(kinds, ["commission-next-step"])
        hb2 = self.cycle(NOW + timedelta(minutes=15))
        self.assertEqual(hb2["actuations"], [])

    def test_missed_cycles_escalate(self):
        self.state.mkdir(parents=True, exist_ok=True)
        write(
            self.state / "heartbeat.jsonl",
            json.dumps({"ts": iso(NOW - timedelta(minutes=61))}) + "\n",
        )
        hb = self.cycle()
        self.assertEqual(len(hb["escalations"]), 1)
        kinds = [a["kind"] for a in hb["actuations"]]
        self.assertEqual(kinds, ["watcher-defect"])


class DefaultSeamTests(unittest.TestCase):
    """The default actuation seams bind the live APIs they
    name: the attention ingest as services.writes, ridden
    through the folded store's posting seam (lib/attention
    posting, over attention.db), and the bridge
    connector client as Client(token=...) with
    call(tool, args, envelope_id=). The cycle pins inject
    fakes, so these two pins are the only guard against a
    seam going stale against a renamed API — the failure
    the first non-vacuous cycle recorded."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self._old_env = dict(os.environ)
        self.addCleanup(self._cleanup_env)

    def _cleanup_env(self):
        os.environ.clear()
        os.environ.update(self._old_env)

    def test_default_poster_posts_through_the_current_ingest(self):
        # The folded store form: a fixture state migrated
        # once into a scratch attention.db, the poster
        # writing through the lib/attention posting seam
        # (the ingest validation + dedupe, in the store).
        source_path = self.tmp / "attention-state.json"
        write(source_path, json.dumps(
            {"handlers": [{"handle": "main"}], "items": []}))
        store_path = self.tmp / "attention.db"
        sys.path.insert(0, str(MOD.PIPELINE_ROOT / "workrecord"))
        try:
            from lib.attention import migrate as _migrate
            from lib import attention as _att
        finally:
            sys.path.pop(0)
        _migrate.migrate(source_path, store_path)
        os.environ["DERIVATIVE_WATCHER_ATTENTION"] = str(store_path)
        poster = MOD.default_poster()
        self.assertIsNotNone(poster)
        poster(
            {
                "handle": "main",
                "source_ref": "watcher-pin:lane-04",
                "kind": "defect",
                "title": "pin post",
                "provenance": "commission",
                "clears_at_source": False,
                "routing": {
                    "workhorse": "scheduler",
                    "thread": "04-ir-cascade",
                    "evidence": "watcher-pin:lane-04",
                },
                "repo": "programme",
            },
            iso(NOW),
        )
        refs = [i["source_ref"] for i in _att.list_items(
            store_path, include_archived=True)]
        self.assertIn("watcher-pin:lane-04", refs)

    def test_default_sender_binds_the_current_client(self):
        import importlib.util as iu

        real_spec = iu.spec_from_file_location(
            "connector_client",
            MOD.SCHED_ROOT / "ops" / "bridge" / "connector_client.py")
        real = iu.module_from_spec(real_spec)
        real_spec.loader.exec_module(real)
        self.assertTrue(hasattr(real, "Client"))
        self.assertFalse(hasattr(real, "ConnectorClient"))

        calls = {}

        class FakeClient:
            def __init__(self, token=None, poll_seconds=None):
                calls["token"] = token
                calls["poll_seconds"] = poll_seconds

            def call(self, tool, args, envelope_id=None):
                calls["call"] = (tool, args, envelope_id)
                return {"ok": True}

        class FakeModule:
            Client = FakeClient

        root = self.tmp / "sched"
        write(root / "ops-tokens" / "derivative-watcher.token",
              "pin-token\n")
        old_root, old_load = MOD.SCHED_ROOT, MOD._load_module
        MOD.SCHED_ROOT = root
        MOD._load_module = lambda name, path: FakeModule()
        try:
            sender = MOD.default_sender()
        finally:
            MOD.SCHED_ROOT, MOD._load_module = old_root, old_load
        self.assertIsNotNone(sender)
        out = sender("chat-1", "hello", "env-1")
        self.assertEqual(out, {"ok": True})
        self.assertEqual(calls["token"], "pin-token")
        # The cycle's budget is the job's 300 s; the client's
        # default patience is 1200 s. The sender binds a
        # patience that fits the cycle.
        self.assertEqual(calls["poll_seconds"], 10)
        self.assertEqual(
            calls["call"],
            ("chat_send", {"chat_id": "chat-1", "text": "hello"}, "env-1"))

    def test_actuate_records_an_undrained_send_as_queued(self):
        state = {"now_iso": iso(NOW)}
        routes = {"lanes": {"04-ir-cascade": "chat-1"}}

        def undrained(chat_id, text, envelope_id):
            return {"undrained": True, "request_id": "r1"}

        outcome = MOD.actuate(
            state, None, undrained, kind="replace",
            lane_slug="04-ir-cascade", title="t", text="x",
            source_ref="watcher-pin:undrained", routes=routes)
        self.assertEqual(outcome["send"], "queued:lane")

        def drained(chat_id, text, envelope_id):
            return {"ok": True}

        outcome = MOD.actuate(
            state, None, drained, kind="replace",
            lane_slug="04-ir-cascade", title="t", text="x",
            source_ref="watcher-pin:drained", routes=routes)
        self.assertEqual(outcome["send"], "sent:lane")


if __name__ == "__main__":
    unittest.main()
