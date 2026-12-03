#!/bin/bash

#######################################
# iPad Bridge - Uninstall Script
# Reverses the installation and cleans up all related files, configs, and system state
# Usage: ./packaging/uninstall.sh [--purge]
#   --purge: Also remove user configs and cache (default: keep configs)
#######################################

set -euo pipefail

# Color codes for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'  # No Color

PURGE_MODE=false
REMOVED_COUNT=0
SKIPPED_COUNT=0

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

# Helper function to safely remove files/directories
remove_path() {
  local path="$1"
  local description="$2"
  
  # Root-only directories cannot be stat'ed by the user running this, so a plain
  # existence test reports "not found" and the file is silently left behind.
  if [[ -e "$path" ]] || sudo test -e "$path"; then
    echo -ne "Removing ${description}... "
    if rm -rf "$path" 2>/dev/null; then
      echo -e "${GREEN}✓${NC}"
      REMOVED_COUNT=$((REMOVED_COUNT + 1))
    else
      # Try with sudo if first attempt fails
      echo "attempting with sudo..."
      if sudo rm -rf "$path" 2>/dev/null; then
        echo -e "  ${GREEN}✓ (with sudo)${NC}"
        REMOVED_COUNT=$((REMOVED_COUNT + 1))
      else
        echo -e "  ${RED}✗ (failed)${NC}"
      fi
    fi
  else
    echo "Skipping ${description} (not found)"
    SKIPPED_COUNT=$((SKIPPED_COUNT + 1))
  fi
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
echo -e "${YELLOW}iPad Bridge - Uninstall${NC}"
echo -e "${YELLOW}=====================================${NC}"

# Phase 1: Stop running processes and services
echo ""
echo "Phase 1: Stopping processes and services..."
run_command "  Stopping ipad-bridge process" killall ipad-bridge || true
run_command "  Stopping ipad-bridge systemd user service" systemctl --user stop ipad-bridge.service || true
run_command "  Disabling ipad-bridge systemd user service" systemctl --user disable ipad-bridge.service || true
run_command "  Stopping Sunshine service" systemctl --user stop sunshine.service || true

# Phase 2: Remove system-level files (requires sudo)
echo ""
echo "Phase 2: Removing system-level files..."
remove_path "/etc/sudoers.d/ipad-bridge-display" "Display helper sudoers grant"
remove_path "/usr/local/lib/ipad-bridge" "Display helper"
remove_path "/usr/local/sbin/ipad-bridge-firewall" "Firewall rule script"
remove_path "/etc/NetworkManager/dispatcher.d/90-ipad-bridge-firewall" "Firewall link hook"

# Phase 2b: Remove systemd user unit
echo ""
echo "Phase 2b: Removing systemd user unit..."
remove_path "${HOME}/.config/systemd/user/ipad-bridge.service" "Systemd user unit"
# The crash-recovery guard must go too: left enabled it would keep reconciling state
# for an app that no longer exists.
systemctl --user disable --now ipad-bridge-guard.timer 2>/dev/null || true
remove_path "${HOME}/.config/systemd/user/ipad-bridge-guard.timer" "Virtual display guard timer"
remove_path "${HOME}/.config/systemd/user/ipad-bridge-guard.service" "Virtual display guard service"
remove_path "${HOME}/.config/systemd/user/sunshine.service.d/ipad-bridge-recover.conf" "Sunshine recovery hook"

# Phase 3: Remove application files
echo ""
echo "Phase 3: Removing application files..."
# The installer has written this file under two names; remove whichever exists.
remove_path "${HOME}/.local/share/applications/ipad-bridge.desktop" "Desktop entry"
remove_path "${HOME}/.local/share/applications/org.ipadbridge.desktop" "Desktop entry (legacy)"
remove_path "${HOME}/.local/bin/ipad-bridge" "Launcher"
remove_path "${HOME}/.local/bin/vdisplay" "Virtual display helper"

# The virtual monitor is a transient: if a previous version enabled it for autostart it
# would keep starting a phantom output after the app is gone.
systemctl --user disable --now krfb-virtualmonitor.service 2>/dev/null || true
remove_path "${HOME}/.config/systemd/user/krfb-virtualmonitor.service" "Virtual monitor unit"
remove_path "${HOME}/.local/share/ipad-bridge" "User app data"

# Phase 4: Remove virtual environment (if present)
echo ""
echo "Phase 4: Removing virtual environment..."
if [[ -d "$(dirname "${BASH_SOURCE[0]}")/../venv" ]]; then
  VENV_PATH="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/venv"
  remove_path "$VENV_PATH" "Virtual environment"
fi
# Deliberately no fallback to ./.venv: running this from a source checkout used to
# delete the developer's virtualenv along with the app.

# Phase 5: Remove configuration and cache files (optional with --purge)
echo ""
if [[ "$PURGE_MODE" == true ]]; then
  echo "Phase 5: Purging user configuration and cache (--purge mode)..."
  remove_path "${HOME}/.config/ipad-bridge" "Configuration directory"
  remove_path "${HOME}/.cache/ipad-bridge" "Cache directory"
else
  echo "Phase 5: Skipping user configuration (use --purge to remove)"
  echo "  Configuration directory: ${HOME}/.config/ipad-bridge"
  echo "  Cache directory: ${HOME}/.cache/ipad-bridge"
fi

# Phase 6: Optional cleanup - NetworkManager profiles
echo ""
echo "Phase 6: Cleaning up network profiles (optional)..."
echo "  To remove NetworkManager profiles created by the app, run:"
echo "    nmcli connection delete ipad-bridge-usb-ncm"
echo "    nmcli connection delete ipad-bridge-hotspot"

# Phase 7: Optional cleanup - Firewall rules
echo ""
echo "Phase 7: Cleaning up firewall rules (optional)..."
echo "  To remove ufw firewall rules (if configured), run:"
echo "    sudo ufw delete allow 47989/tcp"
echo "    sudo ufw delete allow 47989/udp"
echo "    sudo ufw delete allow 48000:48010/udp"

# Phase 8: Optional cleanup - Display settings
echo ""
echo "Phase 8: Display mode restoration (optional)..."
echo "  To disable virtual display, run:"
echo "    kscreen-doctor output Virtual-virtual-xdp-kde- disable"
echo "  To restore laptop display to normal, run:"
echo "    kscreen-doctor output [primary-output] enable"

# Summary
echo ""
echo -e "${YELLOW}=====================================${NC}"
echo "Uninstall Summary:"
echo -e "  ${GREEN}Removed: $REMOVED_COUNT${NC} items"
echo -e "  ${YELLOW}Skipped: $SKIPPED_COUNT${NC} items"
echo -e "${YELLOW}=====================================${NC}"

if [[ "$PURGE_MODE" == false ]]; then
  echo ""
  echo -e "${YELLOW}Note:${NC} User configuration files were preserved."
  echo "Run with ${YELLOW}--purge${NC} flag to remove them as well."
fi

echo ""
echo -e "${GREEN}✓ Uninstall complete!${NC}"
