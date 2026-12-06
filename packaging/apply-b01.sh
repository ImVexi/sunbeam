#!/usr/bin/env bash
# apply-b01.sh - install the narrow display-priv grant and repoint Sunshine's prep hooks.
#
# Why: Sunshine runs scripts/vdisplay as its prep command. That script used to call
# `sudo -n sh -c "printf ... > /sys/..."`, which no exact-argv sudoers rule can authorise.
# This installer:
#   1. backs up /etc/sudoers.d/sunbeam-display, the helper and Sunshine's prep commands,
#   2. installs packaging/display-priv at /usr/local/lib/sunbeam/display-priv,
#   3. writes an exact-argv sudoers drop-in for the connectors this machine has,
#   4. rewrites apps.json / sunshine.conf so every vdisplay hook uses one absolute path
#      and `elevated` is a boolean,
#   5. validates the sudoers file with `visudo -c`, and restores everything on failure.
#
# Run it on the laptop; do not run it from CI. Safe dry-run/root-prefix testing:
#   DESTDIR=/tmp/root SUDO_BIN= HOME=/tmp/home ./packaging/apply-b01.sh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SOURCE_HELPER="${SCRIPT_DIR}/display-priv"
SOURCE_SUDOERS="${SCRIPT_DIR}/sudoers.d/sunbeam"

DESTDIR="${DESTDIR:-}"
SUDO_BIN="${SUDO_BIN-sudo}"
VISUDO="${VISUDO:-visudo}"

# Running under `sudo` must still edit the desktop user's config, not /root/.config.
if [ "$(id -u)" -eq 0 ] && [ -n "${SUDO_USER:-}" ] && [ -z "${SUNSHINE_DIR:-}" ]; then
    _user_home="$(getent passwd "${SUDO_USER}" 2>/dev/null | cut -d: -f6)"
    [ -n "${_user_home}" ] && HOME="${_user_home}"
fi

HELPER="/usr/local/lib/sunbeam/display-priv"
SUDOERS="/etc/sudoers.d/sunbeam-display"
BACKUP_ROOT="${BACKUP_ROOT:-/var/backups/sunbeam}"
SUNSHINE_DIR="${SUNSHINE_DIR:-${HOME}/.config/sunshine}"
SUNSHINE_CONF="${SUNSHINE_CONF:-${SUNSHINE_DIR}/sunshine.conf}"
SUNSHINE_APPS="${SUNSHINE_APPS:-${SUNSHINE_DIR}/apps.json}"
VDISPLAY_BIN="${VDISPLAY_BIN:-$(command -v vdisplay 2>/dev/null || true)}"
[ -n "${VDISPLAY_BIN}" ] || VDISPLAY_BIN="${HOME}/.local/bin/vdisplay"

die() { printf 'apply-b01: %s\n' "$*" >&2; exit 1; }
note() { printf 'apply-b01: %s\n' "$*"; }

sudo_cmd() {
    if [ -n "${SUDO_BIN}" ]; then "${SUDO_BIN}" "$@"; else "$@"; fi
}

[ -f "${SOURCE_HELPER}" ] || die "display-priv not found at ${SOURCE_HELPER}"
[ -f "${SOURCE_SUDOERS}" ] || die "sudoers template not found at ${SOURCE_SUDOERS}"

STAMP="$(date +%Y%m%d-%H%M%S)"
BACKUP_DIR="${DESTDIR}${BACKUP_ROOT}/b01-${STAMP}"
sudo_cmd mkdir -p "${BACKUP_DIR}"
MANIFEST="${BACKUP_DIR}/manifest"

# record PATH STATE, where STATE is a backup file name or MISSING. PATH is the final
# on-disk path (already including DESTDIR where it applies).
record() {
    local path="$1" name="$2"
    if sudo_cmd test -e "${path}"; then
        sudo_cmd cp -a "${path}" "${BACKUP_DIR}/${name}"
        printf '%s|%s\n' "${path}" "${name}" | sudo_cmd tee -a "${MANIFEST}" >/dev/null
    else
        printf '%s|MISSING\n' "${path}" | sudo_cmd tee -a "${MANIFEST}" >/dev/null
    fi
}

restore_all() {
    [ -f "${MANIFEST}" ] || return 0
    local line path state
    while IFS='|' read -r path state; do
        [ -n "${path}" ] || continue
        if [ "${state}" = "MISSING" ]; then
            sudo_cmd rm -f "${path}"
        else
            sudo_cmd install -D -m "$(stat -c %a "${BACKUP_DIR}/${state}")" \
                "${BACKUP_DIR}/${state}" "${path}"
        fi
    done < "${MANIFEST}"
}

restored=0
on_exit() {
    local status=$?
    if [ "${status}" -ne 0 ] && [ "${restored}" -eq 0 ]; then
        restored=1
        printf 'apply-b01: failed (status %s); restoring the previous files\n' "${status}" >&2
        restore_all || true
    fi
    return "${status}"
}
trap on_exit EXIT

note "backup directory: ${BACKUP_DIR}"
record "${DESTDIR}${SUDOERS}" sudoers-display
record "${DESTDIR}${HELPER}" display-priv
record "${SUNSHINE_CONF}" sunshine.conf
record "${SUNSHINE_APPS}" apps.json

# --- 1. helper ---------------------------------------------------------------
sudo_cmd install -D -m 0755 "${SOURCE_HELPER}" "${DESTDIR}${HELPER}"
note "installed ${HELPER}"

# --- 2. connectors and sudoers ----------------------------------------------
connectors=()
shopt -s nullglob
for status in "${DESTDIR}/sys/class/drm/"card*-*/status; do
    name="${status%/status}"
    name="${name##*/}"
    name="${name#card*-}"
    [[ "${name}" =~ ^[A-Za-z][A-Za-z0-9_-]{0,63}$ ]] || continue
    connectors+=("${name}")
done
shopt -u nullglob

if [ "${#connectors[@]}" -eq 0 ]; then
    # No DRM in this root (a container or a chroot). Keep the shipped exact set so the
    # file is still valid; a real laptop always has at least one card-* connector.
    mapfile -t connectors < <(sed -n 's|^[^#]*display-priv connector \([A-Za-z][A-Za-z0-9_-]*\) on.*|\1|p' "${SOURCE_SUDOERS}" | sort -u)
fi
[ "${#connectors[@]}" -gt 0 ] || die "no DRM connectors found and no fallback in ${SOURCE_SUDOERS}"

TARGET_USER="${SUNBEAM_USER:-${SUDO_USER:-${USER:-}}}"
[ -n "${TARGET_USER}" ] || die "cannot determine the desktop user; set SUNBEAM_USER"
[[ "${TARGET_USER}" =~ ^[A-Za-z_][A-Za-z0-9_.-]*$ ]] || die "refusing odd user name: ${TARGET_USER}"

rendered="$(mktemp)"
{
    echo "# sunbeam: generated by packaging/apply-b01.sh on $(date -u +%Y-%m-%dT%H:%M:%SZ)."
    echo "# Exact argv only. Regenerate on hardware changes; do not hand-edit in a wildcard."
    for name in "${connectors[@]}"; do
        printf '%s ALL=(root) NOPASSWD: %s connector %s on, %s connector %s off\n' \
            "${TARGET_USER}" "${HELPER}" "${name}" "${HELPER}" "${name}"
    done
    printf '%s ALL=(root) NOPASSWD: %s backlight 0, %s backlight 4\n' \
        "${TARGET_USER}" "${HELPER}" "${HELPER}"
} > "${rendered}"

validate_sudoers() {
    local file="$1"
    # Reject the shapes that made the old grant broad, even where visudo is unavailable.
    if grep -Eq '(^|[[:space:]])(sh|bash|ALL)[[:space:]]*$|NOPASSWD:[[:space:]]*ALL' "${file}"; then
        return 1
    fi
    if grep -Eq 'display-priv.*(\*|\[|\$)' "${file}"; then
        return 1
    fi
    if command -v "${VISUDO}" >/dev/null 2>&1; then
        "${VISUDO}" -cf "${file}" >/dev/null
        return $?
    fi
    # Structural fallback: every active line must be an exact display-priv directive.
    local line
    while IFS= read -r line; do
        case "${line}" in ''|'#'*) continue ;; esac
        printf '%s\n' "${line}" | grep -Eq \
            "^[A-Za-z_][A-Za-z0-9_.-]* ALL=\(root\) NOPASSWD: (/usr/local/lib/sunbeam/display-priv (connector [A-Za-z][A-Za-z0-9_-]* (on|off)|backlight (0|4))(, )?)+$" \
            || return 1
    done < "${file}"
    return 0
}

validate_sudoers "${rendered}" || die "generated sudoers file did not validate"
sudo_cmd install -D -m 0440 "${rendered}" "${DESTDIR}${SUDOERS}"
rm -f "${rendered}"
note "installed ${SUDOERS} for: ${connectors[*]}"

# --- 3. Sunshine prep commands ----------------------------------------------
if [ -f "${SUNSHINE_APPS}" ]; then
    python3 - "${SUNSHINE_APPS}" "${VDISPLAY_BIN}" <<'PY'
import json
import os
import re
import sys

path, vdisplay = sys.argv[1], sys.argv[2]
with open(path, encoding="utf-8") as handle:
    data = json.load(handle)


def fix(command):
    if not isinstance(command, str) or not command.strip():
        return command
    # Replace the executable token wherever it sits in a shell chain ("a && b"), not
    # just at the start: shlex-then-rejoin turned "&&" into a quoted argument.
    return re.sub(r"(?<![\w./-])(?:[~\w./-]*/)?vdisplay(?=\s|$)", vdisplay, command)


changed = False
for app in data:
    if not isinstance(app, dict):
        continue
    for key in ("prep-cmd", "prep", "undo-cmd", "undo"):
        value = app.get(key)
        if isinstance(value, list):
            for entry in value:
                if isinstance(entry, dict):
                    for field in ("do", "undo"):
                        if field in entry:
                            fixed = fix(entry[field])
                            changed = changed or fixed != entry[field]
                            entry[field] = fixed
    if isinstance(app.get("elevated"), str):
        app["elevated"] = app["elevated"].strip().lower() == "true"
        changed = True

if changed:
    tmp = path + ".b01-tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)
        handle.write("\n")
    json.load(open(tmp, encoding="utf-8"))
    os.replace(tmp, path)
    print("apply-b01: rewrote prep commands in", path)
else:
    print("apply-b01: prep commands in", path, "already use", vdisplay)
PY
else
    note "no ${SUNSHINE_APPS}; skipping app prep commands"
fi

if [ -f "${SUNSHINE_CONF}" ]; then
    python3 - "${SUNSHINE_CONF}" "${VDISPLAY_BIN}" <<'PY'
import os
import re
import shlex
import sys

path, vdisplay = sys.argv[1], sys.argv[2]
with open(path, encoding="utf-8") as handle:
    lines = handle.read().splitlines()

hook = re.compile(r'^(global_prep_cmd\s*=\s*)(.*)$')
found = False
out = []
for line in lines:
    match = hook.match(line)
    if not match:
        out.append(line)
        continue
    found = True
    body = match.group(2)
    # The value is a list of {do,undo} objects. Repoint only vdisplay commands and keep
    # every other prep hook byte-for-byte where it was.
    body = re.sub(r'/[\w./-]*/vdisplay\b', vdisplay.replace('\\', r'\\'), body)
    out.append(match.group(1) + body)

if not found:
    out.append(
        'global_prep_cmd = [{"do": "%s start", "undo": "%s stop"}]'
        % (vdisplay, vdisplay)
    )

new = "\n".join(out) + "\n"
if new != "\n".join(lines) + "\n":
    tmp = path + ".b01-tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write(new)
    if "global_prep_cmd" not in new:
        raise SystemExit("apply-b01: refusing to write a config without a prep hook")
    os.replace(tmp, path)
    print("apply-b01: repointed global_prep_cmd in", path)
else:
    print("apply-b01: global_prep_cmd already uses", vdisplay)
PY
else
    note "no ${SUNSHINE_CONF}; skipping global_prep_cmd"
fi

if [ "$(id -u)" -eq 0 ] && [ -n "${SUDO_USER:-}" ] && id -u "${SUDO_USER}" >/dev/null 2>&1; then
    # Writing as root must not leave the desktop user unable to edit its own config.
    for path in "${SUNSHINE_CONF}" "${SUNSHINE_APPS}"; do
        [ -e "${path}" ] && chown "${SUDO_USER}" "${path}"
    done
fi

trap - EXIT
note "done. The grant is exact-argv; verify with: sudo -n ${HELPER} connector <name> off"
note "revert with: ${SCRIPT_DIR}/revert-b01.sh"
