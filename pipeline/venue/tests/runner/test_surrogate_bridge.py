"""The surrogate bridge's contract pins: the manifest
declaration is allowlist-bound at preflight, the proxy
URL retargets at the bridged port with its userinfo
riding through, port claims exclude live bridges and
reclaim dead ones, and the local adapter's launch
environment carries the bridge's stamps exactly when
the record carries a surrogate block.
"""

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402


def load_shape():
    return load_module(
        "manifest_shape_bridge_unit",
        REPO / "sync" / "runner" / "manifest_shape.py",
        register=True,
    )


def load_bridge():
    return load_module(
        "surrogate_bridge_unit",
        REPO / "sync" / "runner" / "surrogate_bridge.py",
        register=True,
    )


def test_surrogate_declaration_validates_against_the_allowlist():
    shape = load_shape()
    assert shape.manifest_shape_error({"surrogate": {"credential": "custom.openrouter"}}) is None
    # An unlisted credential refuses: it joins the bridge
    # by a runner change, not by declaration.
    err = shape.manifest_shape_error({"surrogate": {"credential": "custom.other"}})
    assert err is not None and "custom.other" in err
    # The form is exactly one key.
    for bad in ["custom.openrouter", {"credential": "custom.openrouter", "host": "x"}, {}, 42]:
        assert shape.manifest_shape_error({"surrogate": bad}) is not None, bad
    # Absent is the standing form: no bridge.
    assert shape.manifest_shape_error({}) is None


def test_proxy_url_retargets_and_preserves_userinfo():
    bridge = load_bridge()
    url = bridge.proxy_url(
        13207, environ={"HTTPS_PROXY": "http://user:pass@hatch-egress-proxy:3128"}
    )
    assert url == "http://user:pass@127.0.0.1:13207"
    # No source at all: no URL, and the adapter stamps no
    # proxy rather than a broken one.
    assert bridge.proxy_url(13207, environ={}, pin_files=[]) is None


def test_proxy_url_reads_pin_files(tmp_path):
    bridge = load_bridge()
    pin = tmp_path / ".local-fwd.env"
    pin.write_text("HTTPS_PROXY=http://u2:p2@hatch-egress-proxy:3130\n")
    url = bridge.proxy_url(13201, environ={}, pin_files=[pin])
    assert url == "http://u2:p2@127.0.0.1:13201"


def test_port_claims_exclude_live_and_reclaim_dead(tmp_path):
    bridge = load_bridge()
    repo = tmp_path / "venue"
    port = bridge.allocate_port(repo)
    assert port is not None
    # Stamp a live pid (this process): the port is held.
    claim = repo / "var" / "surrogate-bridges" / f"{port}.json"
    claim.write_text(json.dumps({"port": port, "bridge_pid": 1}) + "\n")  # pid 1 lives
    port2 = bridge.allocate_port(repo)
    assert port2 is not None and port2 != port
    # A dead pid's claim is reclaimed.
    claim.write_text(json.dumps({"port": port, "bridge_pid": 99999999}) + "\n")
    assert bridge.allocate_port(repo) == port


def test_stop_bridge_releases_the_claim(tmp_path):
    bridge = load_bridge()
    repo = tmp_path / "venue"
    port = bridge.allocate_port(repo)
    claim = repo / "var" / "surrogate-bridges" / f"{port}.json"
    assert claim.exists()
    bridge.stop_bridge(repo, {"surrogate": {"port": port}})
    assert not claim.exists()


def test_start_bridge_skips_a_port_held_venue_side(tmp_path, monkeypatch):
    bridge = load_bridge()
    repo = tmp_path / "venue"

    class R:
        def __init__(self, rc):
            self.returncode = rc
            self.stdout = b""
            self.stderr = b""

    def ssh_run(remote, input_bytes=None, timeout=30):
        # The bind test fails for the first candidate port
        # (an orphaned listener holds it venue-side) and
        # passes for any other — the hold is a property of
        # the port, not of the call count.
        import re

        port = int(re.search(r"127\.0\.0\.1\", (\d+)", remote).group(1))
        return R(1 if port == bridge.PORT_BASE else 0)

    spawned = {}

    class FakeProc:
        pid = 4242

    def fake_popen(argv, **kw):
        spawned["argv"] = argv
        return FakeProc()

    monkeypatch.setattr(bridge.subprocess, "Popen", fake_popen)
    out = bridge.start_bridge(
        repo, {"user": "agent"}, "run-x", 600,
        lambda repo_, target: ["ssh", "agent@127.0.0.1"],
        ssh_run=ssh_run,
    )
    assert "error" not in out, out
    first = bridge.PORT_BASE
    assert out["port"] == first + 1  # the held candidate was skipped
    assert f"127.0.0.1:{first + 1}:" in " ".join(spawned["argv"])
    # The skipped candidate's claim was released.
    assert not (repo / "var" / "surrogate-bridges" / f"{first}.json").exists()
