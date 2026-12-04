#!/bin/bash

#######################################
# Sunbeam - Uninstall Script
# Reverses the installation and cleans up all related files, configs, and system state
# Usage: ./packaging/uninstall.sh [--purge]
#   --purge: Also remove user configs and cache (default: keep configs)
#
# Run as your normal desktop user; the script uses sudo for root-owned artifacts.
#######################################

set -uo pipefail

# Color codes for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'  # No Color

PURGE_MODE=false
REMOVED_COUNT=0
SKIPPED_COUNT=0
FAILED_COUNT=0

# System-wide paths. SUNBEAM_SYSTEM_ROOT is a test hook only; see install.sh.
SYSTEM_ROOT="${SUNBEAM_SYSTEM_ROOT:-}"
HELPER_DIR="${SYSTEM_ROOT}/usr/local/lib/sunbeam"
SUDOERS_FILE="${SYSTEM_ROOT}/etc/sudoers.d/sunbeam-display"
FIREWALL_SCRIPT="${SYSTEM_ROOT}/usr/local/sbin/sunbeam-firewall"
FIREWALL_HOOK="${SYSTEM_ROOT}/etc/NetworkManager/dispatcher.d/90-sunbeam-firewall"

# Parse command-line arguments
while [[ $# -gt 0 ]]; do
  case "$1" in
    --purge)
      PURGE_MODE=true
      shift
      ;;
    *)
      echo "Unknown argument: $1"
      echo "Usage: $0 [--purge]"
      exit 1
      ;;
  esac
done

# Never uninstall "as root": all user paths below derive from HOME, so a root run
# would delete /root files and leave the real user's install untouched.
if [[ "${EUID:-$(id -u)}" -eq 0 ]]; then
  if [[ "${SUNBEAM_ALLOW_ROOT:-0}" != "1" || -z "${SYSTEM_ROOT}" ]]; then
    echo -e "${RED}Do not run this uninstaller with sudo or as root.${NC}" >&2
    echo "Run it as your normal desktop user: bash packaging/uninstall.sh" >&2
    echo "It invokes sudo itself for the system-wide files." >&2
    exit 1
  fi
fi

if ! command -v sudo >/dev/null 2>&1; then
  echo -e "${RED}sudo is required to remove system-wide files.${NC}" >&2
  exit 1
fi

# Authenticate once so the non-interactive existence checks below mean "absent"
# rather than "sudo could not prompt". A piped/cron run without cached credentials
# used to report every root-owned file as "not found" and leave it on disk.
if ! sudo -n true 2>/dev/null; then
  if [[ -t 0 ]]; then
    sudo -v || echo -e "${YELLOW}Warning: sudo authentication failed; root-owned files may remain.${NC}" >&2
  else
    echo -e "${YELLOW}Warning: sudo needs a password and stdin is not a terminal.${NC}" >&2
    echo -e "${YELLOW}Root-owned files may remain; rerun from a terminal if so.${NC}" >&2
  fi
fi

# Is a path present? Echoes one of: present, absent, error.
# Root-owned directories cannot be stat'ed by the user, so use sudo -n rather than a
# bare test; any stderr from sudo means the check itself failed, not that the path is
# absent.
path_state() {
  local path="$1" err rc
  if [[ -e "$path" ]]; then
    echo "present"
    return 0
  fi
  err=$(sudo -n test -e "$path" 2>&1)
  rc=$?
  if [[ $rc -eq 0 ]]; then
    echo "present"
  elif [[ -z "$err" ]]; then
    echo "absent"
  else
    echo "error"
  fi
}

# Helper function to safely remove files/directories
remove_path() {
  local path="$1"
  local description="$2"
  local state
  state="$(path_state "$path")"

  case "$state" in
    absent)
      echo "Skipping ${description} (not found)"
      SKIPPED_COUNT=$((SKIPPED_COUNT + 1))
      return 0
      ;;
    error)
      echo -e "${RED}Could not determine whether ${description} exists: ${path}${NC}" >&2
      FAILED_COUNT=$((FAILED_COUNT + 1))
      return 1
      ;;
  esac

  echo -ne "Removing ${description}... "
  if rm -rf "$path" 2>/dev/null; then
    if [[ "$(path_state "$path")" == "absent" ]]; then
      echo -e "${GREEN}✓${NC}"
      REMOVED_COUNT=$((REMOVED_COUNT + 1))
      return 0
    fi
  fi

  # Try with sudo if the first attempt was not enough.
  if sudo -n rm -rf "$path" 2>/dev/null && [[ "$(path_state "$path")" == "absent" ]]; then
    echo -e "${GREEN}✓ (with sudo)${NC}"
    REMOVED_COUNT=$((REMOVED_COUNT + 1))
    return 0
  fi

  echo -e "${RED}✗ (failed)${NC}"
  FAILED_COUNT=$((FAILED_COUNT + 1))
  return 1
}

# Helper function to run commands with error handling
run_command() {
  local description="$1"
  shift

  echo -ne "$description... "
  if "$@" > /dev/null 2>&1; then
    echo -e "${GREEN}✓${NC}"
    REMOVED_COUNT=$((REMOVED_COUNT + 1))
  else
    # Silently skip if command fails (e.g., process not running)
    echo -e "${YELLOW}skipped${NC}"
    SKIPPED_COUNT=$((SKIPPED_COUNT + 1))
  fi
}

echo -e "${YELLOW}=====================================${NC}"
echo -e "${YELLOW}Sunbeam - Uninstall${NC}"
echo -e "${YELLOW}=====================================${NC}"

# Phase 1: Stop running processes and services
echo ""
echo "Phase 1: Stopping processes and services..."
# Target only this user's launcher. `killall sunbeam` also needed psmisc and could
# match an unrelated binary with the same name.
if command -v pkill >/dev/null 2>&1; then
  run_command "  Stopping sunbeam process" pkill -f -- "${HOME}/.local/bin/sunbeam"
fi
if [[ -f "${HOME}/.config/systemd/user/sunbeam.service" ]]; then
  run_command "  Stopping sunbeam systemd user service" systemctl --user stop sunbeam.service
  run_command "  Disabling sunbeam systemd user service" systemctl --user disable sunbeam.service
fi
# Sunshine is not installed or owned by Sunbeam: stopping it here killed a streaming
# server the user may still be using. Leave it alone.

# Phase 2: Remove system-level files (requires sudo)
echo ""
echo "Phase 2: Removing system-level files..."

# If solo mode left the laptop panel switched off, light it again while the helper and
# its sudoers grant still exist; afterwards nothing could.
PANEL_RECORD="${XDG_CONFIG_HOME:-$HOME/.config}/sunshine/vd-panel.state"
if [[ -f "$PANEL_RECORD" ]]; then
  echo -ne "Restoring the laptop panel (undo record found)... "
  if [[ -x "${HOME}/.local/bin/vdisplay" ]] && "${HOME}/.local/bin/vdisplay" panel-restore >/dev/null 2>&1; then
    echo -e "${GREEN}✓${NC}"
  else
    echo -e "${RED}✗${NC}"
    echo -e "${YELLOW}Warning: could not restore the panel; it may still be dark. Record kept at ${PANEL_RECORD}.${NC}" >&2
    echo -e "${YELLOW}panel may still be dark: run 'vdisplay panel-restore' or reboot.${NC}" >&2
  fi
fi

# Remove the live firewall rules before deleting the script that knows how to do it.
if [[ -x "$FIREWALL_SCRIPT" ]]; then
  echo -ne "Removing sunbeam ufw rules... "
  if sudo -n "$FIREWALL_SCRIPT" --remove >/dev/null 2>&1; then
    echo -e "${GREEN}✓${NC}"
    REMOVED_COUNT=$((REMOVED_COUNT + 1))
  else
    echo -e "${YELLOW}skipped (no matching rules or ufw unavailable)${NC}"
    SKIPPED_COUNT=$((SKIPPED_COUNT + 1))
  fi
fi
remove_path "$SUDOERS_FILE" "Display helper sudoers grant"
remove_path "$HELPER_DIR" "Display helper and manifest"
remove_path "$FIREWALL_SCRIPT" "Firewall rule script"
remove_path "$FIREWALL_HOOK" "Firewall link hook"

# Phase 2b: Remove systemd user units
echo ""
echo "Phase 2b: Removing systemd user units..."
if [[ -f "${HOME}/.config/systemd/user/sunbeam-guard.timer" ]]; then
  run_command "  Disabling virtual display guard timer" systemctl --user disable --now sunbeam-guard.timer
fi
remove_path "${HOME}/.config/systemd/user/sunbeam.service" "Systemd user unit"
remove_path "${HOME}/.config/systemd/user/sunbeam-guard.timer" "Virtual display guard timer"
remove_path "${HOME}/.config/systemd/user/sunbeam-guard.service" "Virtual display guard service"
remove_path "${HOME}/.config/systemd/user/sunshine.service.d/sunbeam-recover.conf" "Sunshine recovery hook"
# Drop the drop-in directory only if it is now empty (it may hold the user's own files).
rmdir "${HOME}/.config/systemd/user/sunshine.service.d" 2>/dev/null || true

# Phase 3: Remove application files
echo ""
echo "Phase 3: Removing application files..."
# The installer has written this file under two names; remove whichever exists.
remove_path "${HOME}/.local/share/applications/sunbeam.desktop" "Desktop entry"
remove_path "${HOME}/.local/share/applications/org.sunbeam.desktop" "Desktop entry (legacy)"
remove_path "${HOME}/.local/bin/sunbeam" "Launcher"
remove_path "${HOME}/.local/bin/vdisplay" "Virtual display helper"

# The virtual monitor is a transient unit the app creates. Only disable it when the
# unit file exists, so a user's own krfb unit is not stopped by an unrelated uninstall.
if [[ -f "${HOME}/.config/systemd/user/krfb-virtualmonitor.service" ]]; then
  run_command "  Disabling virtual monitor unit" systemctl --user disable --now krfb-virtualmonitor.service
fi
remove_path "${HOME}/.config/systemd/user/krfb-virtualmonitor.service" "Virtual monitor unit"
remove_path "${HOME}/.local/share/sunbeam" "User app data (venv, source, backups)"

# Phase 4: Remove configuration and cache files (optional with --purge)
echo ""
if [[ "$PURGE_MODE" == true ]]; then
  echo "Phase 4: Purging user configuration and cache (--purge mode)..."
  remove_path "${HOME}/.config/sunbeam" "Configuration directory"
  remove_path "${HOME}/.cache/sunbeam" "Cache directory"
else
  echo "Phase 4: Skipping user configuration (use --purge to remove)"
  echo "  Configuration directory: ${HOME}/.config/sunbeam"
  echo "  Cache directory: ${HOME}/.cache/sunbeam"
fi

# Phase 5: Optional cleanup - NetworkManager profiles
echo ""
echo "Phase 5: Cleaning up network profiles (optional)..."
echo "  To remove NetworkManager profiles created by the app, run:"
echo "    nmcli connection delete sunbeam-usb-ncm"
echo "    nmcli connection delete sunbeam-hotspot"

# Summary
echo ""
echo -e "${YELLOW}=====================================${NC}"
echo "Uninstall Summary:"
echo -e "  ${GREEN}Removed: $REMOVED_COUNT${NC} items"
echo -e "  ${YELLOW}Skipped: $SKIPPED_COUNT${NC} items"
if [[ "$FAILED_COUNT" -gt 0 ]]; then
  echo -e "  ${RED}Failed:  $FAILED_COUNT${NC} items (listed above)"
fi
echo -e "${YELLOW}=====================================${NC}"

if [[ "$PURGE_MODE" == false ]]; then
  echo ""
  echo -e "${YELLOW}Note:${NC} User configuration files were preserved."
  echo "Run with ${YELLOW}--purge${NC} flag to remove them as well."
fi

if [[ "$FAILED_COUNT" -gt 0 ]]; then
  echo ""
  echo -e "${RED}Uninstall incomplete: some paths could not be removed.${NC}" >&2
  exit 1
fi

echo ""
echo -e "${GREEN}✓ Uninstall complete!${NC}"
