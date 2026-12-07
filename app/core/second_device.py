"""One plain-language summary of the 'second device' (extra Sunshine, slot 1) for UIs.

The web panel renders the same states from the raw snapshot; the Qt app asks here, so
the words match and are unit-tested in one place.
"""
from __future__ import annotations

from typing import Optional

SLOT = 1


def summarize(snapshot: dict, busy: Optional[str] = None, error: str = "") -> dict:
    snapshot = snapshot or {}
    row = next((r for r in snapshot.get("instances") or [] if int(r.get("slot", 0)) == SLOT), None)
    pairing = next((r for r in (snapshot.get("pairing") or {}).get("slots") or []
                    if int(r.get("slot", 0)) == SLOT), None)
    state, reason = "off", error
    if row:
        state = row.get("state") or ("waiting" if row.get("active") else "error")
        if state == "error":
            reason = row.get("reason") or reason or "the service is not running"
    if busy == "adding" and not row:
        state = "starting"
    elif busy == "removing" and row:
        state = "stopping"
    elif not row and not busy and error:
        state = "error-off"
    client = (row or {}).get("client") or ""
    mode = (row or {}).get("mode") or ""
    words = {
        "off": "Off: every device sees the same screen.",
        "error-off": f"Could not turn it on: {reason}",
        "starting": "Starting the second screen…",
        "stopping": "Turning it off…",
        "waiting": "On: waiting for the second device to connect.",
        "connected": f"On: {client or 'a device'} is connected" + (f" ({mode})" if mode else "") + ".",
        "error": f"Problem: {reason}",
    }
    pending = (pairing or {}).get("pending") or []
    waiting = pending[0] if pending else None
    return {
        "on": bool(row) or state == "starting",
        "state": state,
        "status": words.get(state, words["off"]),
        "reason": reason if state in ("error", "error-off") else "",
        "name": (row or {}).get("name", ""),
        "addresses": [f"{a.get('text')} ({a.get('label')})" if a.get("label") else str(a.get("text"))
                      for a in (row or {}).get("addresses") or []],
        "client": client,
        "mode": mode,
        "position": (row or {}).get("position", "right"),
        "busy": state in ("starting", "stopping"),
        "pair_waiting": bool(waiting),
        "pair_text": ("" if not waiting else
                      f"{waiting.get('name') or 'A device'} ({waiting.get('address') or 'unknown address'}) "
                      "is asking to pair." + ("" if (pairing or {}).get("pin_known")
                                              else " Type the digits it is showing.")),
        "pin_known": bool((pairing or {}).get("pin_known")),
    }
