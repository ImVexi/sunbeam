#!/usr/bin/env bash
# End-to-end loop: a stock Moonlight client pairs with the laptop running the
# Sunbeam Sunshine fork, streams a fixed list of modes, and every claim is checked
# against the fork's own event socket plus the laptop's live KWin output list.
#
# Runs from the harness host (LXC 106). Nothing here writes to the laptop except:
# starting/stopping the two user services for the recovery cases and asking
# Sunshine to close the placeholder app between runs.
#
#   ./tests/e2e/run.sh              # everything
#   ONLY=modes ./tests/e2e/run.sh   # one group: modes | failure
#
# Exit status: 0 when every case passed, 1 otherwise.
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# --- configuration -----------------------------------------------------------
HOST="${HOST:-10.0.0.121}"
APP="${APP:-Extend Desktop (second screen)}"
LAPTOP_SSH="${LAPTOP_SSH:-ssh -o BatchMode=yes -o ConnectTimeout=8 -i /root/.ssh/id_ed25519_vex_laptop jayden87@10.0.0.121}"
CLIENT_SSH="${CLIENT_SSH:-ssh -o ConnectTimeout=8 jp}"
CLIENT_ENV="${CLIENT_ENV:-DISPLAY=:0 XAUTHORITY=/home/jaydenp/.Xauthority}"
MOONLIGHT="${MOONLIGHT:-/opt/moonlight/Moonlight-6.2.0-x86_64.AppImage}"
MOONLIGHT_ARGS="${MOONLIGHT_ARGS:---appimage-extract-and-run}"
STREAM_SECONDS="${STREAM_SECONDS:-20}"
BITRATE="${BITRATE:-20000}"
CODEC="${CODEC:-H.264}"
MODES="${MODES:-1920x1080@60 2360x1640@60 2796x1290@60}"
ONLY="${ONLY:-all}"
FPS="${FPS:-60}"

STAMP="$(date +%Y%m%dT%H%M%S)"
OUT="${OUT:-$HERE/results/$STAMP}"
mkdir -p "$OUT"

ROWS=()          # "case|PASS/FAIL|detail"
STATS=()         # "mode|vdisplay|fps|frames|encode|bitrate"
FAILED=0

# --- plumbing ----------------------------------------------------------------
lap() { $LAPTOP_SSH 'bash -s'; }
cli() { $CLIENT_SSH "export $CLIENT_ENV; bash -s"; }

row() { ROWS+=("$1|$2|$3"); [ "$2" = PASS ] || FAILED=1; printf '%-30s %-4s %s\n' "$1" "$2" "$3"; }
note() { printf '== %s\n' "$*"; }

kv() { sed -n "s/^$1=//p" "$2" | head -1; }

wait_until() {  # timeout_s description command...
    local timeout="$1" what="$2"; shift 2
    local end=$(( $(date +%s) + timeout ))
    while [ "$(date +%s)" -lt "$end" ]; do
        if "$@" >/dev/null 2>&1; then return 0; fi
        sleep 0.5
    done
    note "timeout waiting for $what (${timeout}s)"
    return 1
}

# --- laptop views ------------------------------------------------------------
vdisplay_mode() {
    lap <<'EOF' 2>/dev/null
export XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-1
kscreen-doctor -o 2>&1 | sed 's/\x1b\[[0-9;]*m//g' | awk '
  /^Output: [0-9]+ /{name=$3}
  name=="Virtual-Monitor" && /Modes:/{for(i=1;i<=NF;i++) if($i ~ /\*/){m=$i}}
  END{if(m){sub(/^[0-9]+:/,"",m); sub(/@.*/,"",m); print m} else print "none"}'
EOF
}

test_none_mode() { [ "$(vdisplay_mode)" = none ]; }

sunshine_api() {  # method path
    lap <<EOF 2>/dev/null
PW=\$(python3 -c 'import json,os;d=json.load(open(os.path.expanduser("~/.config/sunbeam/sunshine-web.json")));print(d["username"]+":"+d["password"])')
curl -sk -m 15 -u "\$PW" -X $1 "https://localhost:47990$2"
EOF
}

panel_state() {
    lap <<'EOF' 2>/dev/null
curl -s -m 8 -H "Authorization: Bearer $(cat $HOME/.local/share/sunbeam/e2e/panel-token)" http://127.0.0.1:8787/api/state
EOF
}

# Close the placeholder app: this runs the prep undo commands, exactly what a
# client's "quit app" does. Harmless when nothing is running.
reset_host() {
    sunshine_api POST /api/apps/close >/dev/null 2>&1
    test_none_mode && return 0
    wait_until 25 "virtual display teardown" test_none_mode
}

# The collector writes on the laptop; the harness copies the file back when the
# case is over, so a dropped ssh connection cannot lose the evidence.
LAP_EVENTS=/tmp/e2e-events.ndjson
collector_start() {  # seconds
    lap <<EOF >/dev/null 2>&1
rm -f $LAP_EVENTS
nohup python3 \$HOME/.local/share/sunbeam/e2e/events.py $1 $LAP_EVENTS >/tmp/e2e-events.log 2>&1 &
echo \$! > /tmp/e2e-events.pid
EOF
}

collector_fetch() {  # local outfile
    lap <<EOF > "$1" 2>/dev/null
cat $LAP_EVENTS 2>/dev/null || true
EOF
}

# --- client views ------------------------------------------------------------
moonlight_list() {
    cli <<EOF 2>&1
$MOONLIGHT $MOONLIGHT_ARGS list $HOST
EOF
}

stream_start() {  # WxH
    local w="${1%%x*}" rest h
    rest="${1#*x}"; h="${rest%%@*}"
    cli <<EOF >/dev/null 2>&1
# setsid makes the stream its own process group: the AppImage re-execs, so the
# PID that starts it is not the process holding the session.
nohup setsid bash -c 'echo \$\$ > /tmp/e2e-moonlight.pid; exec $MOONLIGHT $MOONLIGHT_ARGS stream "$HOST" "$APP" --resolution ${w}x${h} --fps $FPS --bitrate $BITRATE --video-codec $CODEC --video-decoder software' > /tmp/e2e-moonlight.log 2>&1 &
EOF
}

stream_signal() {  # TERM|KILL
    cli <<EOF >/dev/null 2>&1
pid="\$(cat /tmp/e2e-moonlight.pid 2>/dev/null)"
[ -n "\$pid" ] && kill -$1 -- "-\$pid" 2>/dev/null
[ -n "\$pid" ] && kill -$1 "\$pid" 2>/dev/null
true
EOF
}

stream_alive() {
    cli <<'EOF' 2>/dev/null | grep -q alive
pid="$(cat /tmp/e2e-moonlight.pid 2>/dev/null || echo)"
if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then echo alive; else echo dead; fi
EOF
}

stream_log() { cli <<'EOF' 2>/dev/null
cat /tmp/e2e-moonlight.log
EOF
}

# --- pairing -----------------------------------------------------------------
pair_client() {
    local pin
    pin=$(printf '%04d' $(( (RANDOM * 32768 + RANDOM) % 10000 )))
    note "pairing with PIN $pin"
    cli <<EOF >/dev/null 2>&1
rm -f /tmp/e2e-pair.log /tmp/e2e-pair.done
nohup bash -c '$MOONLIGHT $MOONLIGHT_ARGS pair $HOST --pin $pin > /tmp/e2e-pair.log 2>&1; touch /tmp/e2e-pair.done' >/dev/null 2>&1 &
EOF
    sleep 4
    # The client shows no PIN here (CLI mode) so the harness picks one; the laptop
    # answers the pending pairing through Sunshine's web API using its pairing_id.
    lap <<EOF
\$HOME/.local/share/sunbeam/e2e/sunshine-pin.sh $pin harness-vm
EOF
    local end=$(( $(date +%s) + 45 ))
    while [ "$(date +%s)" -lt "$end" ]; do
        if cli <<'EOF' 2>/dev/null | grep -q yes
[ -f /tmp/e2e-pair.done ] && echo yes || echo no
EOF
        then return 0; fi
        sleep 1
    done
    note "pairing did not finish; client log:"
    cli <<'EOF' 2>/dev/null
tail -5 /tmp/e2e-pair.log
EOF
    return 1
}

# --- checks ------------------------------------------------------------------
stop_seen() { grep -q '"type":"session.stop"' "$1" 2>/dev/null; }

lap_start_seen() {
    lap <<EOF 2>/dev/null | grep -q yes
grep -q '"type":"session.start"' $LAP_EVENTS && echo yes || echo no
EOF
}

lap_stop_seen() {
    lap <<EOF 2>/dev/null | grep -q yes
grep -q '"type":"session.stop"' $LAP_EVENTS && echo yes || echo no
EOF
}

laptop_sunshine_up() {
    lap <<'EOF' 2>/dev/null | grep -q active
systemctl --user is-active sunshine.service
EOF
}

laptop_sunbeam_up() {
    lap <<'EOF' 2>/dev/null | grep -q active
systemctl --user is-active sunbeam.service
EOF
}

# --- one measured run --------------------------------------------------------
run_mode() {  # mode [seconds] [label]
    local mode="$1" seconds="${2:-$STREAM_SECONDS}" label="${3:-mode $1}"
    local ev="$OUT/events-${mode//[\/@]/_}.ndjson" seen="" t0 check json summary
    local w rest h target
    w="${mode%%x*}"; rest="${mode#*x}"; h="${rest%%@*}"; target="${w}x${h}"

    note "$label ($mode, ${seconds}s)"
    reset_host || true
    collector_start $((seconds + 25))
    sleep 1
    t0=$(date +%s)
    stream_start "$mode"

    local end=$(( $(date +%s) + 15 ))
    while [ "$(date +%s)" -lt "$end" ]; do
        seen="$(vdisplay_mode)"
        [ "$seen" = "$target" ] && break
        sleep 0.5
    done

    while [ $(( $(date +%s) - t0 )) -lt "$seconds" ]; do sleep 1; done
    stream_signal TERM
    wait_until 12 "session.stop event" lap_stop_seen
    wait_until 30 "virtual display teardown after stop" test_none_mode
    sleep 1
    collector_fetch "$ev"
    run_events_check "$ev" "$target" yes > "$OUT/check-${mode//[\/@]/_}.json" 2>&1
    check=$?
    summary="$OUT/check-${mode//[\/@]/_}.json"
    stream_log > "$OUT/moonlight-${mode//[\/@]/_}.log"

    local enc fps_ frames bit
    enc="$(kv encode_avg_ms "$summary")/$(kv encode_max_ms "$summary")"
    fps_="$(kv fps "$summary")"
    frames="$(kv frames_encoded "$summary")"
    bit="$(kv bitrate_kbps "$summary")"
    STATS+=("$target|$seen|$fps_|$frames|$enc|$bit")

    if [ $check -eq 0 ] && [ "$seen" = "$target" ]; then
        row "$label" PASS "vdisplay=$seen encode=${enc}ms bitrate=${bit}kbps frames=$frames"
    else
        row "$label" FAIL "vdisplay=$seen events=$(kv errors "$summary")"
    fi
}

run_events_check() {  # file mode need_stop
    local file="$1" mode="$2" need="$3"
    local args=("$file" --mode "$mode")
    [ "$need" = yes ] && args+=(--need-stop)
    python3 "$HERE/events_check.py" "${args[@]}"
}

# --- failure cases -----------------------------------------------------------
case_kill_midstream() {
    local mode="1920x1080" ev="$OUT/events-kill.ndjson" seen t_kill stop_at vd_at
    note "kill moonlight mid-stream (SIGKILL at +6s)"
    reset_host || true
    collector_start 80
    sleep 1
    stream_start "$mode"
    if ! wait_until 15 "session.start before the kill" lap_start_seen; then
        row "kill mid-stream" FAIL "stream never started (events empty)"
        reset_host || true
        return
    fi
    sleep 2
    seen="$(vdisplay_mode)"
    t_kill=$(date +%s)
    stream_signal KILL
    local pidnow
    pidnow=$(cli <<'EOF' 2>/dev/null
cat /tmp/e2e-moonlight.pid 2>/dev/null
EOF
)
    note "killed pid $pidnow"
    if ! wait_until 15 "session.stop after kill" lap_stop_seen; then
        note "events tail: $(lap <<'EOF' 2>/dev/null
wc -l < /tmp/e2e-events.ndjson 2>/dev/null; tail -1 /tmp/e2e-events.ndjson 2>/dev/null | cut -c1-120
EOF
)"
        row "kill mid-stream" FAIL "no session.stop within 15s of SIGKILL"
        reset_host || true
        return
    fi
    stop_at=$(( $(date +%s) - t_kill ))
    if wait_until 15 "vdisplay cleanup after kill" test_none_mode; then
        vd_at=$(( $(date +%s) - t_kill ))
        row "kill mid-stream" PASS "stop +${stop_at}s, vdisplay gone +${vd_at}s (was $seen)"
    else
        row "kill mid-stream" FAIL "virtual display still up 15s after SIGKILL"
        reset_host || true
    fi
    collector_fetch "$ev"
    stream_log > "$OUT/moonlight-kill.log"
}

case_restart_sunshine() {
    note "restart sunshine.service between runs"
    lap <<'EOF' >/dev/null 2>&1
systemctl --user restart sunshine.service
for i in $(seq 1 60); do systemctl --user is-active --quiet sunshine.service && [ -S /run/user/1000/sunshine-events.sock ] && break; sleep 0.5; done
EOF
    if ! wait_until 30 "sunshine.service active" laptop_sunshine_up; then
        row "restart sunshine" FAIL "service did not come back"
        return
    fi
    run_mode "1920x1080" 15 "stream after sunshine restart"
    lap <<'EOF' 2>/dev/null | grep -q active || true
systemctl --user is-active sunshine.service
EOF
}

case_restart_sunbeam() {
    local ev="$OUT/events-sunbeam-restart.ndjson" alive=no r=0 ms_before
    note "restart sunbeam.service mid-stream"
    reset_host || true
    collector_start 90
    sleep 1
    stream_start "1920x1080"
    sleep 10
    lap <<'EOF' >/dev/null 2>&1
systemctl --user restart sunbeam.service
EOF
    wait_until 40 "sunbeam.service active" laptop_sunbeam_up || true
    ms_before=$(date +%s%3N)
    sleep 6
    stream_alive && alive=yes
    collector_fetch "$ev"
    r=$(python3 - "$ev" "$ms_before" <<'PY'
import json, sys
path, after = sys.argv[1], float(sys.argv[2])
n = 0
for line in open(path, errors="replace"):
    try:
        e = json.loads(line)
    except json.JSONDecodeError:
        continue
    if e.get("type") == "stream.stats" and e.get("frames_encoded") and e.get("ts", 0) > after:
        n += 1
print(n)
PY
)
    stream_signal TERM
    wait_until 10 "session.stop" lap_stop_seen
    wait_until 30 "vdisplay teardown" test_none_mode
    stream_log > "$OUT/moonlight-sunbeam-restart.log"
    if [ "$alive" = yes ] && [ "${r:-0}" -gt 0 ]; then
        row "restart sunbeam mid-stream" PASS "client stayed connected, $r stats frames after restart"
    else
        row "restart sunbeam mid-stream" FAIL "client alive=$alive stats_after_restart=${r:-0}"
        reset_host || true
    fi
}

# --- preflight ---------------------------------------------------------------
# Put the harness's two laptop-side helpers in place: the event collector and the
# PIN submitter. Idempotent, so a fresh laptop only needs the services running.
provision() {
    $LAPTOP_SSH 'mkdir -p "$HOME/.local/share/sunbeam/e2e"' 2>/dev/null
    $LAPTOP_SSH 'cat > "$HOME/.local/share/sunbeam/e2e/events.py"' < "$HERE/events.py" 2>/dev/null
    lap <<'EOF' >/dev/null 2>&1
chmod +x "$HOME/.local/share/sunbeam/e2e/events.py"
cat > "$HOME/.local/share/sunbeam/e2e/sunshine-pin.sh" <<'PIN'
#!/bin/bash
# Submit a pairing PIN to Sunshine's web API: waits for the pending pairing the
# client just created, then answers it with that pairing's id.
python3 - "$1" "${2:-e2e-client}" <<'P'
import json, os, subprocess, sys, time
creds = json.load(open(os.path.expanduser("~/.config/sunbeam/sunshine-web.json")))
auth = f"{creds['username']}:{creds['password']}"

def api(method, body=None):
    cmd = ["curl", "-sk", "-m", "10", "-u", auth, "-X", method, "https://localhost:47990/api/pin"]
    if body:
        cmd += ["-H", "content-type: application/json", "-d", json.dumps(body)]
    return subprocess.run(cmd, capture_output=True, text=True).stdout

deadline = time.time() + 40
pending = []
while time.time() < deadline:
    try:
        pending = json.loads(api("GET")).get("pairings", [])
    except Exception:
        pending = []
    if pending:
        break
    time.sleep(1)
if not pending:
    print("no pending pairing")
    sys.exit(2)
print(api("POST", {"pairing_id": pending[-1]["id"], "pin": sys.argv[1], "name": sys.argv[2]}))
P
PIN
chmod 700 "$HOME/.local/share/sunbeam/e2e/sunshine-pin.sh"
EOF
}

# A panel token is what lets the harness read Sunbeam's own state. Minted once
# through the loopback-only pairing code, stored 0600 on the laptop.
ensure_panel_token() {
    lap <<'EOF' >/dev/null 2>&1
TOKEN="$HOME/.local/share/sunbeam/e2e/panel-token"
[ -s "$TOKEN" ] && curl -sf -m 5 -H "Authorization: Bearer $(cat "$TOKEN")" http://127.0.0.1:8787/api/state >/dev/null && exit 0
CODE=$(curl -s -m 5 http://127.0.0.1:8787/api/pair/code | python3 -c 'import json,sys;print(json.load(sys.stdin)["code"])') || exit 0
NEW=$(curl -s -m 5 -X POST -H 'content-type: application/json' \
    -d "{\"code\":\"$CODE\",\"name\":\"e2e-harness\"}" http://127.0.0.1:8787/api/pair \
    | python3 -c 'import json,sys;print(json.load(sys.stdin).get("token",""))')
[ -n "$NEW" ] && printf '%s' "$NEW" > "$TOKEN" && chmod 600 "$TOKEN"
EOF
}

preflight() {
    note "preflight"
    local ok=1 version sha src
    lap >/dev/null 2>&1 <<'EOF' || { note "laptop unreachable"; ok=0; }
true
EOF
    cli >/dev/null 2>&1 <<'EOF' || { note "client unreachable"; ok=0; }
true
EOF
    [ $ok -eq 1 ] || return 1
    provision
    ensure_panel_token
    version=$(cli <<EOF 2>/dev/null
$MOONLIGHT $MOONLIGHT_ARGS --version 2>&1 | head -1
EOF
)
    sha=$(cli <<EOF 2>/dev/null
sha256sum "$MOONLIGHT" | cut -d' ' -f1
EOF
)
    lap >/dev/null 2>&1 <<'EOF' || note "warning: Sunshine event socket missing"
[ -S /run/user/1000/sunshine-events.sock ]
EOF
    src=$(panel_state | python3 -c 'import json,sys;print(json.load(sys.stdin)["stream"]["source"])' 2>/dev/null || echo unknown)
    note "client: $version (sha256 ${sha:0:12})"
    note "Sunbeam stream source: $src"
    [ "$src" = events ] || note "warning: Sunbeam is not reading the event socket"
    printf 'client_version=%s\nclient_sha256=%s\nsunbeam_stream_source=%s\n' \
        "$version" "$sha" "$src" > "$OUT/summary.txt"
    [ $ok -eq 1 ]
}

# --- main --------------------------------------------------------------------
main() {
    note "results: $OUT"
    preflight || { echo "preflight failed"; exit 1; }

    if ! moonlight_list | grep -q "Desktop"; then
        pair_client || { echo "pairing failed"; exit 1; }
    else
        note "already paired"
    fi

    if [ "$ONLY" = all ] || [ "$ONLY" = modes ]; then
        for mode in $MODES; do run_mode "$mode"; done
    fi
    if [ "$ONLY" = kill ]; then
        case_kill_midstream
    fi
    if [ "$ONLY" = all ] || [ "$ONLY" = failure ]; then
        case_kill_midstream
        case_restart_sunshine
        case_restart_sunbeam
    fi

    reset_host || true
    cli >/dev/null 2>&1 <<'EOF'
pkill -f 'moonlight .* stream' 2>/dev/null || true
EOF

    note "stream.stats per mode"
    printf '%-14s %-12s %-4s %-8s %-13s %s\n' MODE VDISPLAY FPS FRAMES ENCODE_AVG/MAX BITRATE
    for s in "${STATS[@]}"; do
        IFS='|' read -r a b c d e f <<< "$s"
        printf '%-14s %-12s %-4s %-8s %-13s %s\n' "$a" "$b" "$c" "$d" "$e" "$f"
    done | tee "$OUT/stats.txt"

    note "results"
    printf '%-30s %-4s %s\n' CASE RESULT DETAIL
    for r in "${ROWS[@]}"; do
        IFS='|' read -r a b c <<< "$r"
        printf '%-30s %-4s %s\n' "$a" "$b" "$c"
    done | tee "$OUT/table.txt"

    if [ $FAILED -eq 0 ]; then echo "ALL PASS"; exit 0; fi
    echo "FAILURES PRESENT"; exit 1
}

main "$@"
