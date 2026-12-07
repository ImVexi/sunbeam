"""Approve Moonlight-style streaming clients without typing their PIN.

Sunshine asks the user to copy a four-digit PIN from the client into its web page. That
is the right protection when the request could come from anywhere; it is noise when the
client is on a cable or on the access point this machine is running, because possession
of that link is already proof of who is asking.

So: watch Sunshine's log for the PIN it prints, check where the requesting peers sit, and
submit the PIN through Sunshine's own API when — and only when — every peer is on a link
we own. The client still has to complete its half; we are only saving the typing.
"""
from __future__ import annotations

import base64
import json
import os
import re
import ssl
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

PIN_RE = re.compile(r"Pin:\s*(\d{4,9})")
PEM_RE = re.compile(r"-----BEGIN CERTIFICATE-----\n(.*?)\n-----END CERTIFICATE-----", re.S)
PORTS = ("47984", "47989")


def local_port(address: str) -> Optional[int]:
    """Port of an ``ss`` endpoint such as ``10.0.0.1:47989``, ``[::1]:47989`` or
    ``*:47989``. Exact integer, so ``...:147989`` never matches."""
    _, _, port = address.rpartition(":")
    return int(port) if port.isdigit() else None


def atomic_write(path: Path, text: str, mode: Optional[int] = None) -> None:
    """Write via a temp file in the same directory and os.replace, so a crash never
    leaves a truncated file. With ``mode`` the file is created with those permissions
    from the start (no window at the default umask)."""
    path = Path(path)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
                 mode if mode is not None else 0o644)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        if mode is None:
            try:
                os.chmod(tmp, path.stat().st_mode & 0o7777)
            except OSError:
                pass
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class SunshinePairing:
    def __init__(self, config_dir: Optional[Path] = None,
                 log_path: Optional[Path] = None,
                 base_url: str = "https://127.0.0.1:47990",
                 creds_path: Optional[Path] = None, state_path: Optional[Path] = None,
                 control_ports: Optional[tuple] = None, video_ports: Optional[tuple] = None,
                 unit: str = "sunshine"):
        self._dir = Path(config_dir or os.path.expanduser("~/.config/sunbeam"))
        self._creds_path = Path(creds_path) if creds_path else self._dir / "sunshine-web.json"
        self._log_path = Path(log_path or os.path.expanduser("~/.config/sunshine/sunshine.log"))
        self._state_path = Path(state_path or os.path.expanduser("~/.config/sunshine/sunshine_state.json"))
        # One pairer per Sunshine instance: the main one by default, or an extra slot
        # (own web port, own log, own ports, own systemd unit).
        self.unit = unit
        if control_ports:
            self.CONTROL_PORTS = tuple(control_ports)
            self._peer_ports = tuple(control_ports)
        else:
            self._peer_ports = PORTS
        if video_ports:
            self.VIDEO_PORTS = tuple(video_ports)
        # The last PIN the log showed, kept in memory only, for a one-tap Approve.
        self.last_pin = ""
        self._base = base_url
        self._offset = 0
        self._ssl = ssl.create_default_context()
        self._ssl.check_hostname = False
        self._ssl.verify_mode = ssl.CERT_NONE

    # ---------------------------------------------------------------- credentials

    def credentials(self) -> Tuple[str, str]:
        # Repair a file an older build (or a manual copy) left group/world readable.
        try:
            if self._creds_path.stat().st_mode & 0o077:
                os.chmod(self._creds_path, 0o600)
        except OSError:
            pass
        try:
            data = json.loads(self._creds_path.read_text())
            return data.get("username", "admin"), data.get("password", "")
        except (OSError, ValueError):
            return "admin", ""

    def has_credentials(self) -> bool:
        return bool(self.credentials()[1])

    def set_credentials(self, username: str, password: str) -> None:
        """Store Sunshine's web credentials atomically with mode 0600.

        Sunshine's API uses HTTP Basic, so the password has to be recoverable in
        plaintext; it must never be group/world readable. Writing to a temp file that
        already has the final mode and renaming it removes the window where the old
        `write_text` left the password in a umask-default 0644 file.
        """
        self._dir.mkdir(parents=True, exist_ok=True)
        atomic_write(self._creds_path,
                     json.dumps({"username": username, "password": password}), mode=0o600)

    def check_credentials(self) -> dict:
        """Verify the stored web login with a read-only call (never submits a PIN)."""
        username, password = self.credentials()
        if not password:
            return {"ok": False, "error": "No Sunshine web password stored."}
        token = base64.b64encode(f"{username}:{password}".encode()).decode()
        request = urllib.request.Request(
            f"{self._base}/api/clients/list", headers={"Authorization": f"Basic {token}"})
        try:
            with urllib.request.urlopen(request, timeout=8, context=self._ssl) as response:
                return {"ok": True, "status": response.status}
        except urllib.error.HTTPError as error:
            reason = "wrong password" if error.code in (401, 403) else f"HTTP {error.code}"
            return {"ok": False, "error": reason, "status": error.code}
        except (urllib.error.URLError, OSError) as error:
            return {"ok": False, "error": f"Sunshine is not answering: {error}"}

    # ---------------------------------------------------------------- pairing

    def pairings(self) -> List[dict]:
        """Pairing sessions Sunshine is holding right now."""
        request = self._authed("GET")
        try:
            with urllib.request.urlopen(request, timeout=8, context=self._ssl) as response:
                data = json.loads(response.read().decode(errors="replace") or "{}")
        except (urllib.error.URLError, OSError, ValueError):
            return []
        return data.get("pairings", [])

    def _authed(self, method: str, payload: Optional[dict] = None):
        username, pass_value = self.credentials()
        token = base64.b64encode(f"{username}:{pass_value}".encode()).decode()
        body = json.dumps(payload).encode() if payload is not None else None
        return urllib.request.Request(
            f"{self._base}/api/pin", data=body, method=method,
            headers={"Content-Type": "application/json", "Authorization": f"Basic {token}"})

    def submit(self, pin: str, name: str = "") -> dict:
        """Hand a PIN to Sunshine the same way its own web page does."""
        username, password = self.credentials()
        if not password:
            return {"ok": False, "error": "No Sunshine web password stored."}
        # Sunshine matches the PIN against a named session; a made-up name gets
        # "no active request" even while the client sits there showing its digits.
        sessions = self.pairings()
        if not sessions:
            return {"ok": False, "error": "Sunshine is holding no pairing request"}
        match = None
        if name:
            match = next((row for row in sessions if row.get("name") == name), None)
        match = match or (sessions[0] if len(sessions) == 1 else None)
        if match is None:
            return {"ok": False, "error": "more than one client is asking; name it",
                    "pairings": [row.get("name") for row in sessions]}
        # Sunshine's own page posts the session under "pairing_id" (32 hex). Sending
        # "id" gets a 400 back before the PIN is even looked at.
        payload = {"pin": str(pin), "name": match.get("name", "")}
        if match.get("id"):
            payload["pairing_id"] = match["id"]

        # Sunshine keeps one session per client id, and Moonlight always sends the same
        # id. An abandoned attempt therefore blocks the next one with "a pairing
        # session with this uniqueid already exists" until Sunshine restarts. Clearing
        # and retrying once turns a dead end into a working second attempt.
        for attempt in (1, 2):
            request = self._authed("POST", payload)
            try:
                with urllib.request.urlopen(request, timeout=10, context=self._ssl) as response:
                    body = response.read().decode(errors="replace")
                    return {"ok": True, "status": response.status, "body": body[:200]}
            except urllib.error.HTTPError as error:
                body = error.read().decode(errors="replace")
                if attempt == 1 and "already exists" in body.lower():
                    self.clear_sessions()
                    fresh = self.pairings()
                    if fresh:
                        payload = {"pin": str(pin), "name": fresh[0].get("name", "")}
                        if fresh[0].get("id"):
                            payload["pairing_id"] = fresh[0]["id"]
                    continue
                reason = "wrong password" if error.code in (401, 403) else f"HTTP {error.code}"
                return {"ok": False, "error": reason, "body": body[:200], "status": error.code}
            except (urllib.error.URLError, OSError) as error:
                return {"ok": False, "error": f"Sunshine is not answering: {error}"}

    # ---------------------------------------------------------------- certificates

    @staticmethod
    def _fingerprint(pem: str) -> str:
        body = re.sub(r"-----[^-]+-----", "", pem)
        der = base64.b64decode("".join(body.split()))
        import hashlib

        return hashlib.sha256(der).hexdigest()[:16]

    def clients(self) -> List[str]:
        """Names Sunshine has already accepted, from its own client list."""
        username, pass_value = self.credentials()
        token = base64.b64encode(f"{username}:{pass_value}".encode()).decode()
        request = urllib.request.Request(
            f"{self._base}/api/clients/list", headers={"Authorization": f"Basic {token}"})
        try:
            with urllib.request.urlopen(request, timeout=8, context=self._ssl) as response:
                data = json.loads(response.read().decode(errors="replace") or "{}")
        except (urllib.error.URLError, OSError, ValueError):
            return []
        return [row.get("name", "") for row in data.get("named_certs", []) if row.get("name")]

    def paired_fingerprints(self) -> List[str]:
        try:
            data = json.loads(self._state_path.read_text())
        except (OSError, ValueError):
            return []
        rows = data.get("root", {}).get("named_devices", [])
        return [self._fingerprint(row.get("cert", "")) for row in rows]

    def new_certificates(self) -> List[Tuple[str, str]]:
        """Client certificates Sunshine has seen that it does not trust yet."""
        try:
            text = self._log_path.read_text(errors="replace")
        except OSError:
            return []
        trusted = set(self.paired_fingerprints())
        found: List[Tuple[str, str]] = []
        seen = set()
        for match in PEM_RE.finditer(text):
            pem = ("-----BEGIN CERTIFICATE-----\n" + match.group(1)
                   + "\n-----END CERTIFICATE-----\n")
            fp = self._fingerprint(pem)
            if fp in trusted or fp in seen:
                continue
            seen.add(fp)
            found.append((fp, pem))
        return found

    def clear_sessions(self, force: bool = False) -> dict:
        """Drop half-finished pairing sessions.

        Sunshine keeps one session per client id, and Moonlight always sends the same
        id, so an abandoned attempt blocks every later one with "a pairing session with
        this uniqueid already exists". Sessions live in memory only: a restart clears
        them. Refused while video is flowing, because that would end the stream.
        """
        # Sunshine has no API to cancel a pairing session, so a restart is the only way.
        # An idle client sitting in Moonlight's app list holds a control connection but no
        # media sockets: restarting then drops its session and the virtual display.
        if self.streaming():
            return {"ok": False, "error": "a stream is running; not restarting Sunshine"}
        if not force:
            attached, peers = self.client_attached()
            if attached:
                return {"ok": False, "error": "a client is connected; not restarting Sunshine",
                        "peers": peers}
        subprocess.run(["systemctl", "--user", "restart", self.unit], timeout=40,
                       capture_output=True)
        time.sleep(3)
        remaining = self.pairings()
        return {"ok": not remaining, "remaining": remaining}

    def adopt(self, certificates: List[Tuple[str, str]], name: str) -> dict:
        """Trust a client certificate without a PIN.

        Sunshine only reads its state at startup, so this stops the service, appends to
        the device list and starts it again. Callers must therefore refuse while a
        session is live — a restart would end the stream it is trying to authorise.
        """
        if not certificates:
            return {"ok": False, "error": "nothing to adopt"}
        try:
            state = json.loads(self._state_path.read_text())
        except (OSError, ValueError):
            return {"ok": False, "error": "Sunshine state file is unreadable"}
        devices = state.setdefault("root", {}).setdefault("named_devices", [])
        existing = {self._fingerprint(row.get("cert", "")) for row in devices}
        added = []
        for fp, pem in certificates:
            if fp in existing:
                continue
            devices.append({"name": name, "cert": pem, "uuid": fp, "enabled": True})
            added.append(fp)
        if not added:
            return {"ok": True, "added": [], "note": "already paired"}
        backup = self._state_path.with_suffix(".json.bak")
        try:
            atomic_write(backup, json.dumps(state, indent=4))
        except Exception:
            pass
        # Stop first: Sunshine rewrites its state on the way out and would drop the entry.
        subprocess.run(["systemctl", "--user", "stop", self.unit], timeout=25,
                       capture_output=True)
        try:
            atomic_write(self._state_path, json.dumps(state, indent=4))
        except Exception as error:  # never leave Sunshine stopped, whatever failed
            subprocess.run(["systemctl", "--user", "start", self.unit], timeout=25,
                           capture_output=True)
            return {"ok": False, "error": f"cannot write Sunshine state: {error}"}
        subprocess.run(["systemctl", "--user", "reset-failed", self.unit], timeout=10,
                       capture_output=True)
        subprocess.run(["systemctl", "--user", "start", self.unit], timeout=25,
                       capture_output=True)
        return {"ok": True, "added": added, "backup": str(backup)}

    # ---------------------------------------------------------------- watching

    def new_pins(self) -> List[str]:
        """PINs Sunshine printed since the last look."""
        try:
            size = self._log_path.stat().st_size
        except OSError:
            return []
        if size < self._offset:
            self._offset = 0
        try:
            with open(self._log_path, "r", errors="replace") as handle:
                handle.seek(self._offset)
                chunk = handle.read()
                self._offset = handle.tell()
        except OSError:
            return []
        pins = PIN_RE.findall(chunk)
        if pins:
            self.last_pin = pins[-1]
        return pins

    def peers(self) -> List[str]:
        """Addresses currently holding a connection to Sunshine."""
        try:
            out = subprocess.run(["ss", "-tnH", "state", "established"], capture_output=True,
                                 text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return []
        found = []
        for line in out.splitlines():
            parts = line.split()
            if len(parts) < 4:
                continue
            local, remote = parts[2], parts[3]
            if local_port(local) not in {int(p) for p in self._peer_ports}:
                continue
            address = remote.rsplit(":", 1)[0].strip("[]")
            if address and address not in found:
                found.append(address)
        return found

    VIDEO_PORTS = ("47998", "47999", "48000", "48010")
    CONTROL_PORTS = ("47984", "47989")

    def streaming(self) -> bool:
        """Is video actually flowing? A session does not survive the restart that
        adopting a certificate requires, so this decides whether it is safe."""
        try:
            out = subprocess.run(["ss", "-unH"], capture_output=True, text=True,
                                 timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return True
        for line in out.splitlines():
            parts = line.split()
            if len(parts) < 4:
                continue
            # Only our own (listening) side: a peer's ephemeral port landing in the
            # range is somebody else's traffic.
            if local_port(parts[2]) in {int(p) for p in self.VIDEO_PORTS}:
                return True
        return False

    def client_attached(self) -> tuple:
        """Is a client holding a control connection right now?

        A pairing attempt lives on that connection: the client shows a PIN and waits.
        Restarting Sunshine to tidy up a session destroys the attempt mid-handshake and
        the client comes back with a fresh PIN, which looks like the PIN being wrong.
        Returns (attached, peers) so the caller can log who.
        """
        try:
            out = subprocess.run(["ss", "-tnH", "state", "established"],
                                 capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return True, []  # unknown: assume yes, do not restart
        peers = []
        for line in out.splitlines():
            parts = line.split()
            if len(parts) < 4:
                continue
            if local_port(parts[2]) in {int(p) for p in self.CONTROL_PORTS}:
                if parts[3] not in peers:
                    peers.append(parts[3])
        return bool(peers), peers

    def approve_if_trusted(self, trusted: Callable[[str], str], auto: bool = True,
                           name: str = "") -> List[dict]:
        """Submit any new PIN when every connected peer sits on a link we own."""
        results = []
        pins = self.new_pins()
        if not pins:
            return results
        peers = self.peers()
        if not auto:
            return [{"pin": pin, "ok": False, "error": "auto-approval is off"} for pin in pins]
        if not peers:
            return [{"pin": pin, "ok": False, "error": "no connected peer to trust"} for pin in pins]
        labels = {peer: trusted(peer) for peer in peers}
        if not all(labels.values()):
            return [{"pin": pin, "ok": False,
                     "error": "client is not on a trusted link",
                     "peers": labels} for pin in pins]
        link = next(iter(labels.values()))
        for pin in pins:
            outcome = self.submit(pin, name or f"auto-approved on {link}")
            outcome.update({"pin": pin, "link": link})
            results.append(outcome)
        return results
