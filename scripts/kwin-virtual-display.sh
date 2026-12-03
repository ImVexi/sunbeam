#!/usr/bin/env bash
# KWin virtual display for the iPad, the supported way.
#
# Why this exists: Plasma 6.8's KWin will create a virtual output for krfb/RDP clients, but a
# stale entry in ~/.config/kwinoutputconfig.json (a Virtual-* connector recorded as enabled while
# no such device exists) stops any new virtual output from configuring. Symptom: the request
# succeeds and nothing appears in `kscreen-doctor -o`. Removing the dead entries fixes it.
#
# Sunshine then captures with `capture = kwin` (NOT portal/kms/virtual) and
# `output_name = Virtual-Monitor`.
set -euo pipefail

CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}/kwinoutputconfig.json"

prune() {
    [ -f "$CONFIG" ] || { echo "no $CONFIG"; return 0; }
    local backup="$CONFIG.prune-bak-$(date +%s)"
    cp -a "$CONFIG" "$backup"
    python3 - "$CONFIG" <<'PY'
import json, sys
p = sys.argv[1]
d = json.load(open(p))
outs = next(x for x in d if x.get("name") == "outputs")
setups = next(x for x in d if x.get("name") == "setups")

keep, remap = [], {}
for i, o in enumerate(outs["data"]):
    if o.get("connectorName", "").startswith("Virtual-"):
        print("drop stale output:", o.get("connectorName"), i)
        continue
    remap[i] = len(keep)
    keep.append(o)
outs["data"] = keep

for s in setups["data"]:
    entries = []
    for e in s.get("outputs", []):
        idx = e.get("outputIndex")
        if idx not in remap:
            continue
        if remap[idx] != idx:
            e = dict(e, outputIndex=remap[idx])
        entries.append(e)
    s["outputs"] = entries

json.dump(d, open(p, "w"), indent=2)
print("kept:", [o.get("connectorName") for o in keep])
PY
    echo "backup: $backup"
}

install_unit() {
    # Resolution is never hardcoded here: delegate to vdisplay, which owns the size,
    # the stale-entry prune and the service unit.
    local vd="${VDISPLAY_BIN:-$HOME/.local/bin/vdisplay}"
    if [ ! -x "$vd" ]; then
        echo "vdisplay not found at $vd" >&2
        return 1
    fi
    "$vd" preset "${PRESET:-ipad}"
    # Deliberately not enabled: an enabled unit starts a phantom monitor at every login,
    # whether or not anyone is streaming, and that output then outlives the session that
    # asked for it. vdisplay starts it on connect and stops it on disconnect.
}

case "${1:-setup}" in
    prune) prune ;;
    unit) install_unit ;;
    setup) prune; install_unit ;;
    *) echo "usage: $0 [setup|prune|unit]" >&2; exit 2 ;;
esac
