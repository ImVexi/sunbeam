"""B03: auto-adopt must not trust a stranger's certificate from the shared log."""

import app.core.service as service_mod
from app.core.service import AppService


class StubController:
    host_address = "10.0.0.5"
    display_mode = "idle"
    resolution = ""


class FakePairer:
    def __init__(self, certs, peers):
        self._certs, self._peers, self.adopted = certs, peers, None

    def streaming(self): return False
    def pairings(self): return []
    def new_certificates(self): return self._certs
    def peers(self): return self._peers

    def adopt(self, certs, name):
        self.adopted = certs
        return {"ok": True, "added": [c[0] for c in certs]}


def make(tmp_path):
    svc = AppService(StubController(), theme=None, sunshine=None,
                     audit_path=str(tmp_path / "audit.log"))
    svc.trusted_link = lambda peer: "USB (x)" if peer == "10.42.1.50" else ""
    return svc


def test_two_unknown_certs_adopt_nothing(tmp_path):
    p = FakePairer([("a", "A"), ("attacker", "B")], ["10.42.1.50"])
    make(tmp_path)._adopt_trusted_clients(p, True)
    assert p.adopted is None


def test_single_cert_single_trusted_peer_adopted(tmp_path):
    p = FakePairer([("ipad", "A")], ["10.42.1.50"])
    make(tmp_path)._adopt_trusted_clients(p, True)
    assert p.adopted == [("ipad", "A")]


def test_untrusted_extra_peer_blocks_adopt(tmp_path):
    p = FakePairer([("ipad", "A")], ["10.42.1.50", "10.0.0.66"])
    make(tmp_path)._adopt_trusted_clients(p, True)
    assert p.adopted is None
