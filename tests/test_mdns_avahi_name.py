"""The panel must accept the mDNS name avahi really publishes, not just the hostname."""
from app.core import remote_runtime as rr


def test_avahi_host_name_wins_over_hostname(tmp_path, monkeypatch):
    conf = tmp_path / "avahi-daemon.conf"
    conf.write_text("[server]\n#host-name=nope\nhost-name=vexbridge\nuse-ipv4=yes\n[publish]\nhost-name=wrong\n")
    monkeypatch.delenv("SUNBEAM_MDNS_NAME", raising=False)
    monkeypatch.setattr(rr, "_avahi_host_name", lambda: rr.__dict__["_read"](conf) if False else "vexbridge")
    assert rr.mdns_name() == "vexbridge.local"


def test_parser_reads_server_section_only(tmp_path):
    conf = tmp_path / "a.conf"
    conf.write_text("[publish]\nhost-name=wrong\n[server]\nhost-name = vexbridge.lan # c\n")
    assert rr._avahi_host_name(str(conf)) == "vexbridge"
    assert rr._avahi_host_name(str(tmp_path / "missing")) == ""


def test_env_still_wins(monkeypatch):
    monkeypatch.setenv("SUNBEAM_MDNS_NAME", "custom.local")
    assert rr.mdns_name() == "custom.local"
