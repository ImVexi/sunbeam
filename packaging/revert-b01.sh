#!/usr/bin/env bash
# revert-b01.sh - put back the sudoers drop-in, helper and Sunshine prep commands that
# packaging/apply-b01.sh replaced. Uses the newest backup under /var/backups/sunbeam.
#
#   DESTDIR=/tmp/root SUDO_BIN= HOME=/tmp/home ./packaging/revert-b01.sh
set -euo pipefail

DESTDIR="${DESTDIR:-}"
SUDO_BIN="${SUDO_BIN-sudo}"
BACKUP_ROOT="${BACKUP_ROOT:-/var/backups/sunbeam}"

die() { printf 'revert-b01: %s\n' "$*" >&2; exit 1; }
note() { printf 'revert-b01: %s\n' "$*"; }

sudo_cmd() {
    if [ -n "${SUDO_BIN}" ]; then "${SUDO_BIN}" "$@"; else "$@"; fi
}

mapfile -t backups < <(ls -1d "${DESTDIR}${BACKUP_ROOT}"/b01-* 2>/dev/null | sort)
[ "${#backups[@]}" -gt 0 ] || die "no backup found under ${DESTDIR}${BACKUP_ROOT}"
backup="${backups[-1]}"
manifest="${backup}/manifest"
[ -f "${manifest}" ] || die "backup ${backup} has no manifest"

while IFS='|' read -r path state; do
    [ -n "${path}" ] || continue
    if [ "${state}" = "MISSING" ]; then
        sudo_cmd rm -f "${path}"
        note "removed ${path} (it did not exist before apply)"
    else
        sudo_cmd install -D -m "$(stat -c %a "${backup}/${state}")" \
            "${backup}/${state}" "${path}"
        note "restored ${path}"
    fi
done < "${manifest}"

note "reverted from ${backup}"
