

def test_state_build_failure_serves_the_last_good_state(tmp_path):
    """One broken card used to kill the websocket handshake and every broadcast with it."""
    from app.core.remote import RemoteServer

    class FlakyService:
        fail = False

        def state(self):
            if self.fail:
                raise AttributeError("'SunshineSettings' object has no attribute 'recommend_settings'")
            return {"ok": True}

    service = FlakyService()
    server = RemoteServer(service, config_dir=str(tmp_path))

    assert server._safe_state() == {"ok": True}

    service.fail = True
    stale = server._safe_state()

    assert stale["ok"] is True
    assert stale["stale"] is True
    assert "recommend_settings" in stale["stale_reason"]
