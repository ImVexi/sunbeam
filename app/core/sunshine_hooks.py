"""Validate and repair Sunshine's prep hooks.

Sunbeam is only told that a stream started because Sunshine runs `vdisplay` from
`global_prep_cmd` (sunshine.conf) and from each app's `prep-cmd` (apps.json). Nothing
checked that those files still call a vdisplay that exists, and a hardcoded home path
plus the string `"elevated": "false"` is what the field installation actually had.
A missing hook silently aborts every connect.

Pure functions only: parsing, checking and rewriting dictionaries. The caller decides
whether to write. `repair_apps` is idempotent.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, List, Optional, Tuple

VDisplay_RE = re.compile(r"(?<![\w./-])(?:[~\w./-]*/)?vdisplay(?=\s|$)")
GLOBAL_PREP_RE = re.compile(r"^global_prep_cmd\s*=\s*(.*)$", re.MULTILINE)


@dataclass
class HookReport:
    ok: bool
    problems: List[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"ok": self.ok, "problems": list(self.problems)}


def _commands(app: dict) -> Iterable[Tuple[str, Any]]:
    """Yield (field, string) for every prep/undo command in one app entry."""
    for key in ("prep-cmd", "undo-cmd", "prep", "undo"):
        value = app.get(key)
        if isinstance(value, list):
            for entry in value:
                if isinstance(entry, dict):
                    for field_name in ("do", "undo"):
                        if isinstance(entry.get(field_name), str):
                            yield field_name, entry[field_name]
        elif isinstance(value, str):
            yield key, value


def _first_token(command: str) -> str:
    return command.strip().split(None, 1)[0] if command.strip() else ""


def check_hooks(
    sunshine_conf: str,
    apps: Optional[list],
    vdisplay_path: os.PathLike | str,
) -> HookReport:
    """Return every reason Sunshine's hooks would fail, with a fixable description."""
    problems: List[str] = []
    vdisplay = Path(vdisplay_path)

    match = GLOBAL_PREP_RE.search(sunshine_conf or "")
    if not match:
        problems.append("sunshine.conf has no global_prep_cmd: Sunshine never creates the display")
    else:
        body = match.group(1)
        if "vdisplay" not in body:
            problems.append("global_prep_cmd does not call vdisplay")
        if '"undo"' not in body and "'undo'" not in body:
            problems.append("global_prep_cmd has no undo command: the panel can stay dark")

    if not vdisplay.exists():
        problems.append(f"vdisplay is not installed at {vdisplay}")
    elif not os.access(vdisplay, os.X_OK):
        problems.append(f"vdisplay at {vdisplay} is not executable")

    if apps is None:
        problems.append("apps.json is missing")
    elif not isinstance(apps, list):
        problems.append("apps.json is not a list of applications")
    else:
        for index, app in enumerate(apps):
            if not isinstance(app, dict):
                problems.append(f"apps.json entry {index} is not an object")
                continue
            name = str(app.get("name") or f"entry {index}")
            if isinstance(app.get("elevated"), str):
                problems.append(
                    f"{name}: elevated is the string {app['elevated']!r}, not a boolean"
                )
            commands = list(_commands(app))
            if not commands:
                problems.append(f"{name}: no prep command")
            for field_name, command in commands:
                token = _first_token(command)
                if Path(token).name == "vdisplay" and "/" in token and token != str(vdisplay):
                    problems.append(f"{name}: {field_name} calls {token}, not {vdisplay}")
                if Path(token).name == "vdisplay" and "/" in token and not Path(token).exists():
                    problems.append(f"{name}: {field_name} calls a missing {token}")

    return HookReport(not problems, problems)


def repair_apps(apps: list, vdisplay_path: os.PathLike | str) -> Tuple[list, List[str]]:
    """Return a copy of apps.json with canonical vdisplay paths and boolean elevated.

    Only commands whose executable is already `vdisplay` are touched; unrelated prep
    commands are preserved byte-for-byte. The returned change list is human-readable.
    """
    vdisplay = str(vdisplay_path)
    changes: List[str] = []
    repaired: list = []

    for app in apps if isinstance(apps, list) else []:
        if not isinstance(app, dict):
            repaired.append(app)
            continue
        item = dict(app)
        name = str(item.get("name") or "app")
        if isinstance(item.get("elevated"), str):
            item["elevated"] = item["elevated"].strip().lower() == "true"
            changes.append(f"{name}: elevated -> {item['elevated']}")

        for key in ("prep-cmd", "undo-cmd", "prep", "undo"):
            value = item.get(key)
            if isinstance(value, list):
                entries = []
                for entry in value:
                    if isinstance(entry, dict):
                        updated = dict(entry)
                        for field_name in ("do", "undo"):
                            command = updated.get(field_name)
                            if isinstance(command, str) and _first_token(command):
                                token = _first_token(command)
                                if Path(token).name == "vdisplay" and token != vdisplay:
                                    new = VDisplay_RE.sub(lambda _m: vdisplay, command)
                                    updated[field_name] = new
                                    changes.append(f"{name}: {field_name} -> {new}")
                        entries.append(updated)
                    else:
                        entries.append(entry)
                item[key] = entries
            elif isinstance(value, str) and _first_token(value):
                if Path(_first_token(value)).name == "vdisplay":
                    new = VDisplay_RE.sub(lambda _m: vdisplay, value)
                    if new != value:
                        item[key] = new
                        changes.append(f"{name}: {key} -> {new}")
        repaired.append(item)

    return repaired, changes


def ensure_global_prep(sunshine_conf: str, vdisplay_path: os.PathLike | str) -> Tuple[str, bool]:
    """Add a global prep/undo pair when the config has none. Returns (text, changed)."""
    text = sunshine_conf or ""
    if GLOBAL_PREP_RE.search(text):
        return text, False
    line = 'global_prep_cmd = [{"do": "%s start", "undo": "%s stop"}]' % (
        vdisplay_path,
        vdisplay_path,
    )
    if text and not text.endswith("\n"):
        text += "\n"
    return text + line + "\n", True


def write_json_atomic(path: os.PathLike | str, data: Any) -> None:
    """Write apps.json without leaving a truncated file on a crash."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)
        handle.write("\n")
    json.load(open(tmp, encoding="utf-8"))
    os.replace(tmp, target)


def doctor_lines(report: HookReport) -> List[str]:
    """Lines a doctor check can print verbatim."""
    if report.ok:
        return ["Sunshine prep hooks: ok"]
    return ["Sunshine prep hooks: broken"] + ["  - " + problem for problem in report.problems]
