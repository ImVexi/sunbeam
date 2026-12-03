"""Rules that turn the hotspot on and off without anyone pressing a button.

Evaluation is deliberately pure: handed a context snapshot and a list of rules, it
returns the actions to take. That keeps the decisions testable and keeps the timer in
the app from being the only place the logic exists.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, asdict, field
from typing import Dict, List, Optional

DEFAULT_PATH = "~/.config/ipad-bridge/automation.json"

RULE_KINDS = {
    "lan_lost": "Turn the hotspot on when the wired link goes away",
    "lan_back": "Turn the hotspot off and restore the network when the wire returns",
    "schedule": "Turn the hotspot on inside a daily time window",
    "while_streaming": "Keep the hotspot on while a stream is running",
}


@dataclass
class Rule:
    id: str
    kind: str
    enabled: bool = True
    params: Dict[str, object] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(raw: dict) -> "Rule":
        return Rule(
            id=str(raw.get("id") or ""),
            kind=str(raw.get("kind") or ""),
            enabled=bool(raw.get("enabled", True)),
            params=dict(raw.get("params") or {}),
        )


def _minutes(value: str, fallback: int) -> int:
    try:
        hours, minutes = str(value).split(":")
        return int(hours) * 60 + int(minutes)
    except (ValueError, AttributeError):
        return fallback


def in_window(now: float, start: str, end: str) -> bool:
    """True when the local time falls inside start..end, handling a window over midnight."""
    stamp = time.localtime(now)
    current = stamp.tm_hour * 60 + stamp.tm_min
    begin = _minutes(start, 0)
    finish = _minutes(end, 24 * 60 - 1)
    if begin == finish:
        return True
    if begin < finish:
        return begin <= current < finish
    return current >= begin or current < finish


def evaluate(rules: List[Rule], context: dict) -> List[dict]:
    """Decide what to do. Returns [{rule, action, reason}], actions being
    'hotspot.enable' or 'hotspot.disable'."""
    actions: List[dict] = []
    hotspot_on = bool(context.get("hotspot_active"))
    lan = bool(context.get("lan_carrier"))

    for rule in rules:
        if not rule.enabled:
            continue
        if rule.kind == "lan_lost":
            if lan:
                continue
            if hotspot_on:
                continue
            grace = float(str(rule.params.get("grace_s", 30) or 0))
            since = float(str(context.get("lan_down_since") or 0))
            if since and (time.time() - since) < grace:
                continue
            actions.append({"rule": rule.id, "action": "hotspot.enable",
                            "reason": "wired link is down"})
        elif rule.kind == "lan_back":
            if not lan or not hotspot_on:
                continue
            actions.append({"rule": rule.id, "action": "hotspot.disable",
                            "reason": "wired link is back"})
        elif rule.kind == "schedule":
            start = str(rule.params.get("start") or "18:00")
            end = str(rule.params.get("end") or "23:00")
            now = float(context.get("now") or time.time())
            if not in_window(now, start, end):
                if hotspot_on and bool(rule.params.get("also_disable", True)):
                    actions.append({"rule": rule.id, "action": "hotspot.disable",
                                    "reason": f"outside {start}-{end}"})
                continue
            if not hotspot_on:
                actions.append({"rule": rule.id, "action": "hotspot.enable",
                                "reason": f"inside {start}-{end}"})
        elif rule.kind == "while_streaming":
            if context.get("stream_live") and not hotspot_on:
                actions.append({"rule": rule.id, "action": "hotspot.enable",
                                "reason": "a stream is running"})
            elif not context.get("stream_live") and hotspot_on and bool(rule.params.get("also_disable", False)):
                actions.append({"rule": rule.id, "action": "hotspot.disable",
                                "reason": "the stream ended"})
    return actions


def default_rules() -> List[Rule]:
    return [
        Rule(id="wired-fallback", kind="lan_lost", enabled=False,
             params={"grace_s": 30}),
        Rule(id="wired-return", kind="lan_back", enabled=True, params={}),
        Rule(id="evening", kind="schedule", enabled=False,
             params={"start": "18:00", "end": "23:00", "also_disable": True}),
        Rule(id="streaming", kind="while_streaming", enabled=False, params={}),
    ]


class AutomationStore:
    def __init__(self, path: Optional[str] = None):
        self.path = os.path.expanduser(path or DEFAULT_PATH)

    def load(self) -> List[Rule]:
        try:
            with open(self.path, "r", encoding="utf-8") as handle:
                raw = json.load(handle)
        except (OSError, ValueError):
            return default_rules()
        rules = [Rule.from_dict(item) for item in raw.get("rules", [])]
        return rules or default_rules()

    def save(self, rules: List[Rule]) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        payload = {"rules": [rule.to_dict() for rule in rules]}
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)

    def upsert(self, rule: Rule) -> List[Rule]:
        rules = self.load()
        for index, existing in enumerate(rules):
            if existing.id == rule.id:
                rules[index] = rule
                break
        else:
            rules.append(rule)
        self.save(rules)
        return rules

    def remove(self, rule_id: str) -> List[Rule]:
        rules = [rule for rule in self.load() if rule.id != rule_id]
        self.save(rules)
        return rules
