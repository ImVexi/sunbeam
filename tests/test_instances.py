"""Multi-client instance manager: ports, config rendering, pairing copy, fake systemctl."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core import instances as I
from app.core.instances import InstanceError, InstanceManager

SS_BUSY = """tcp LISTEN 0 4096 0.0.0.0:47989 0.0.0.0:*
tcp LISTEN 0 4096 [::]:47990 [::]:*
udp UNCONN 0 0 *:47998 *:*
tcp LISTEN 0 4096 127.0.0.1:48090 0.0.0.0:*
"""


class FakeSystemctl:
    def __init__(self):
        self.calls, self.active = [], set()

    def __call__(self, argv):
        self.calls.append(list(argv))
        if argv[:2] == ["systemctl", "--user"]:
            verb, unit = argv[2], argv[-1]
            if verb == "enable":
                self.active.add(unit)
            elif verb == "disable":
                self.active.discard(unit)
            elif verb == "is-active":
                return (0 if unit in self.active else 3), ""
        return 0, ""


def make(tmp_path, ss="", **kw):
    fake = FakeSystemctl()
    main = tmp_path / "main"
    main.mkdir(exist_ok=True)
    (main / "sunshine.conf").write_text("capture = kms\nencoder = vaapi\nport = 47989\nglobal_prep_cmd = []\n"
                                        "output_name = eDP-1\nadapter_name = /dev/dri/renderD128\n")
    mgr = InstanceManager(base_dir=str(tmp_path / "ss"), main_conf=str(main / "sunshine.conf"),
                          main_state=str(main / "state.json"), unit_dir=str(tmp_path / "units"),
                          run=fake, ss=lambda: ss, hostname="box", runtime_dir="/run/user/1000",
                          vdisplay="/u/vdisplay", sunshine_bin="/usr/bin/sunshine",
                          panel_size=lambda: (1536, 864),
                          panel_enabled=kw.pop("panel_enabled", lambda: True), **kw)
    return mgr, fake


def test_port_math_matches_offsets():
    p = I.slot_ports(2)
    assert p["base"] == 48189 and p["https"] == 48184 and p["web"] == 48190
    assert (p["video"], p["control"], p["audio"], p["rtsp"]) == (48198, 48199, 48200, 48210)


def test_parse_ss_handles_v4_v6_wildcard():
    assert I.parse_ss_ports(SS_BUSY) == {47989, 47990, 47998, 48090}


def test_allocation_skips_clashing_slot(tmp_path):
    mgr, _ = make(tmp_path, ss=SS_BUSY)   # 48090 = web port of slot 1 (48089+1)
    assert mgr.allocate_slot() == 2
    with pytest.raises(InstanceError, match="ports in use"):
        mgr.allocate_slot(1)


def test_limit_and_explicit_slot_bounds(tmp_path):
    mgr, _ = make(tmp_path, max_instances=2)
    mgr.add(); mgr.add()
    with pytest.raises(InstanceError):
        mgr.add()
    with pytest.raises(InstanceError, match="slot must be"):
        mgr.allocate_slot(3)


def test_config_rendering(tmp_path):
    mgr, fake = make(tmp_path)
    row = mgr.add(position="left")
    conf = I.parse_conf(mgr.conf_path(1).read_text())
    assert conf["port"] == "48089" and conf["sunshine_name"] == "box-second-screen-1"
    assert conf["output_name"] == "Virtual-Sunbeam-1" and conf["sunbeam_strict_output"] == "true"
    assert conf["sunbeam_events_socket"] == "/run/user/1000/sunshine-sunbeam-1.sock"
    assert conf["capture"] == "kms" and conf["encoder"] == "vaapi"
    assert conf["adapter_name"] == "/dev/dri/renderD128"
    prep = json.loads(conf["global_prep_cmd"])
    assert prep[0]["do"] == "/u/vdisplay start --name Sunbeam-1 --position left"
    # The output lives only while a client streams: undo removes it on disconnect.
    assert prep[0]["undo"] == "/u/vdisplay stop --name Sunbeam-1"
    assert "eDP-1" not in mgr.conf_path(1).read_text()
    assert row["unit"] == "sunshine-sunbeam@1.service" and row["active"] is True
    assert ["systemctl", "--user", "enable", "--now", "sunshine-sunbeam@1.service"] in fake.calls
    unit = (tmp_path / "units" / "sunshine-sunbeam@.service").read_text()
    assert "/usr/bin/sunshine %h/.config" in unit and "@SUNSHINE_BIN@" not in unit


def test_nothing_happens_until_add(tmp_path):
    mgr, fake = make(tmp_path)
    assert mgr.list() == []
    assert fake.calls == [] and not (tmp_path / "ss").exists()


def test_pairing_copy(tmp_path):
    mgr, _ = make(tmp_path)
    (tmp_path / "main" / "state.json").write_text(json.dumps(
        {"root": {"uniqueid": "X", "named_devices": [{"name": "iPad", "uuid": "u1", "cert": "C"}]}}))
    mgr.add(copy_pairing=True)
    st = json.loads((tmp_path / "ss" / "1" / "appdata" / "sunshine_state.json").read_text())
    assert st["root"]["named_devices"] == [{"name": "iPad", "uuid": "u1", "cert": "C"}]
    assert "uniqueid" not in st["root"]
    assert mgr.copy_pairing(1) == 1   # idempotent


def test_remove_stops_only_its_output(tmp_path):
    mgr, fake = make(tmp_path)
    mgr.add(); mgr.add()
    mgr.remove(1, purge=True)
    assert ["/u/vdisplay", "stop", "--name", "Sunbeam-1"] in fake.calls
    assert ["/u/vdisplay", "stop", "--name", "Sunbeam-2"] not in fake.calls
    assert [r["slot"] for r in mgr.list()] == [2]
    assert not (tmp_path / "ss" / "1").exists() and (tmp_path / "ss" / "2").exists()


def test_row_reports_client_from_events(tmp_path):
    ev = SimpleNamespace(snapshot=lambda: {"session": {"client": "iPad", "width": 2360, "height": 1640, "fps": 60}},
                         stop=lambda: None)
    mgr, _ = make(tmp_path, events_factory=lambda path: ev)
    mgr.add()
    r = mgr.list()[0]
    assert (r["client"], r["mode"], r["output"]) == ("iPad", "2360x1640@60", "Sunbeam-1")


def test_layout_set_saves_and_applies(tmp_path):
    mgr, fake = make(tmp_path)
    mgr.add(); mgr.add()
    res = mgr.set_layout({1: "left", 2: "right"})
    # KWin rejects negative positions, so "left" moves the panel instead of the output.
    assert res["argv"] == ["kscreen-doctor", "output.eDP-1.position.1920,0",
                           "output.Virtual-Sunbeam-1.position.0,0",
                           "output.Virtual-Sunbeam-2.position.3456,0"]
    assert res["applied"] and res["argv"] in fake.calls
    assert [r["xy"] for r in mgr.list()] == [[0, 0], [3456, 0]]
    assert all(x >= 0 and y >= 0 for x, y in (r["xy"] for r in mgr.list()))
    with pytest.raises(InstanceError):
        mgr.set_layout({1: "diag"})


def test_layout_left_refuses_when_panel_is_off(tmp_path):
    # Moving a disabled output is a silent no-op in KWin; say so instead of claiming success.
    mgr, _ = make(tmp_path, panel_enabled=lambda: False)
    mgr.add(slot=1)
    res = mgr.set_layout({1: "left"})
    assert res["applied"] is False and "panel is off" in res["reason"]


def test_ufw_commands_not_applied(tmp_path):
    mgr, fake = make(tmp_path)
    mgr.add(slot=1, start=False)
    cmds = mgr.ufw_commands(source="10.42.0.0/24")
    assert len(cmds) == 7 and all(c.startswith("ufw allow from 10.42.0.0/24 ") for c in cmds)
    assert any("port 48110 proto tcp" in c for c in cmds)
    assert not any("ufw" in " ".join(c) for c in fake.calls)


def test_template_unit_exists_and_has_placeholder():
    from pathlib import Path
    t = Path(I.__file__).resolve().parents[2] / "packaging/systemd" / I.UNIT_TEMPLATE
    text = t.read_text()
    assert "@SUNSHINE_BIN@" in text and "vdisplay stop --name Sunbeam-%i" in text


# -- service commands ----------------------------------------------------------------
def make_service(tmp_path):
    import app.core.sunshine as sunshine_module  # noqa: F401
    from app.core.service import AppService
    svc = AppService(SimpleNamespace(display_mode="idle"), theme=None,
                     sunshine=SimpleNamespace(status=lambda: SimpleNamespace(running=False)))
    mgr, fake = make(tmp_path)
    svc._instances = mgr
    return svc, fake


def test_service_instances_commands(tmp_path):
    svc, fake = make_service(tmp_path)
    assert svc.state()["instances"] == []
    r = svc.execute("instances.add", {"position": "left"})
    assert r["ok"] and r["data"]["slot"] == 1
    snap = svc.state()["instances"]
    assert snap[0]["slot"] == 1 and snap[0]["active"] and snap[0]["position"] == "left"
    assert set(snap[0]) >= {"slot", "unit", "ports", "active", "client", "mode", "output", "position"}
    assert svc.execute("instances.list")["data"]["max"] == 3
    r = svc.execute("instances.layout.set", {"positions": {"1": "above"}})
    # "above" moves the panel down; the output itself is never at a negative coordinate.
    assert r["ok"] and r["data"]["layout"][0]["y"] >= 0 and r["data"]["layout"][0]["x"] >= 0
    assert not svc.execute("instances.layout.set", {})["ok"]
    assert not svc.execute("instances.remove", {})["ok"]
    assert not svc.execute("instances.remove", {"slot": 9})["ok"]
    assert svc.execute("instances.remove", {"slot": 1})["ok"]
    assert svc.state()["instances"] == []


def test_reconcile_refreshes_a_conf_whose_undo_never_removed_the_output(tmp_path):
    mgr, fake = make(tmp_path)
    mgr.add(slot=1)
    path = mgr.conf_path(1)
    path.write_text(path.read_text().replace("/u/vdisplay stop --name Sunbeam-1", ""))
    assert '"undo":""' in path.read_text()
    fake.calls.clear()
    mgr.reconcile()
    assert '"undo":"/u/vdisplay stop --name Sunbeam-1"' in path.read_text()
    assert ["systemctl", "--user", "restart", "sunshine-sunbeam@1.service"] in fake.calls
    fake.calls.clear()
    mgr.reconcile()
    assert ["systemctl", "--user", "restart", "sunshine-sunbeam@1.service"] not in fake.calls


def test_awk_programs_in_vdisplay_use_posix_equality():
    text = (Path(__file__).resolve().parent.parent / "scripts" / "vdisplay").read_text()
    assert "===" not in text
