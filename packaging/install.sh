#!/bin/bash

# Sunbeam Installer - Non-Arch Manual venv Installation
# Installs app into ~/.local/share/sunbeam/ with desktop entry
# Usage: bash install.sh [install|uninstall] [--autostart]

set -o pipefail

readonly SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# The source tree sits one level above packaging/. Detection and staging must use the
# repo root, not the directory this script happens to live in.
readonly SOURCE_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
readonly APP_NAME="sunbeam"
readonly APP_DIR="${HOME}/.local/share/${APP_NAME}"
readonly VENV_DIR="${APP_DIR}/venv"
readonly BIN_DIR="${HOME}/.local/bin"
readonly DESKTOP_DIR="${HOME}/.local/share/applications"
readonly DESKTOP_FILE="${DESKTOP_DIR}/${APP_NAME}.desktop"
readonly PYTHON_MIN_VERSION="3.8"
readonly SYSTEMD_USER_UNIT_DIR="${HOME}/.config/systemd/user"
readonly SYSTEMD_UNIT_FILE="${SYSTEMD_USER_UNIT_DIR}/sunbeam.service"

# Install flags
AUTOSTART_MODE=false

# Color output for readability
readonly RED='\033[0;31m'
readonly GREEN='\033[0;32m'
readonly YELLOW='\033[1;33m'
readonly NC='\033[0m' # No Color

# Logging functions
log_info() {
    echo -e "${GREEN}[INFO]${NC} $*"
}

log_warn() {
    echo -e "${YELLOW}[WARN]${NC} $*" >&2
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $*" >&2
}

# Check if Python is available and meets minimum version
check_python() {
    if ! command -v python3 &> /dev/null; then
        log_error "Python3 not found. Please install Python ${PYTHON_MIN_VERSION}+"
        return 1
    fi

    local py_version
    py_version=$(python3 -c 'import sys; print(".".join(map(str, sys.version_info[:2])))' 2>/dev/null)
    
    if [[ -z "$py_version" ]]; then
        log_error "Could not determine Python version"
        return 1
    fi

    log_info "Found Python ${py_version}"
    return 0
}

# Check for required build tools
check_build_tools() {
    # A system pip3 is not required: the venv brings its own. Only ensurepip has to
    # work, which Arch's python does out of the box. Demanding pip3 blocked installs
    # on hosts where it is a separate package for no reason.
    if ! python3 -c 'import ensurepip' &> /dev/null; then
        log_error "ensurepip missing; install python-pip or python3-venv"
        return 1
    fi

    if ! python3 -m venv --help &> /dev/null; then
        log_error "venv module not found. Please install python3-venv"
        return 1
    fi

    return 0
}

# Check for system dependencies
check_system_dependencies() {
    log_info "Checking system dependencies..."
    
    # List of tools to check with their package names by distro
    declare -A tools_pacman
    declare -A tools_apt
    declare -A tools_dnf
    
    tools_pacman[kscreen-doctor]="kscreen"
    tools_pacman[nmcli]="networkmanager"
    tools_pacman[iw]="iw"
    tools_pacman[sunshine]="sunshine"
    tools_pacman[vainfo]="libva-utils"
    
    tools_apt[kscreen-doctor]="kscreen"
    tools_apt[nmcli]="network-manager"
    tools_apt[iw]="iw"
    tools_apt[sunshine]="sunshine"
    tools_apt[vainfo]="vainfo"
    
    tools_dnf[kscreen-doctor]="kscreen"
    tools_dnf[nmcli]="NetworkManager"
    tools_dnf[iw]="iw"
    tools_dnf[sunshine]="sunshine"
    tools_dnf[vainfo]="libva-utils"
    
    # Detect package manager
    local pkg_manager=""
    local pkg_map_name=""
    
    if command -v pacman &> /dev/null; then
        pkg_manager="pacman"
        pkg_map_name="tools_pacman"
    elif command -v apt &> /dev/null; then
        pkg_manager="apt"
        pkg_map_name="tools_apt"
    elif command -v dnf &> /dev/null; then
        pkg_manager="dnf"
        pkg_map_name="tools_dnf"
    fi
    
    # Print dependency table
    echo ""
    echo "System Dependency Status:"
    printf "%-20s %-10s %-40s\n" "Tool" "Status" "Package"
    printf "%-20s %-10s %-40s\n" "---" "---" "---"
    
    for tool in kscreen-doctor nmcli iw sunshine vainfo; do
        if command -v "$tool" &> /dev/null; then
            printf "%-20s %-10s %-40s\n" "$tool" "✓" "installed"
        else
            if [[ -n "$pkg_map_name" ]]; then
                # Get the package name from the appropriate map
                eval "pkg=\${${pkg_map_name}[$tool]}"
                if [[ -z "$pkg" ]]; then
                    pkg="unknown"
                fi
            else
                pkg="unknown (install with your package manager)"
            fi
            printf "%-20s %-10s %-40s\n" "$tool" "✗" "$pkg"
        fi
    done
    
    echo ""
    log_warn "Some tools may be missing. The app will work but some features may be limited."
    log_warn "You can install missing tools later and re-run --self-check."
    
    return 0
}

# Create installation directories
create_directories() {
    log_info "Creating installation directories..."
    
    if ! mkdir -p "${APP_DIR}" 2>/dev/null; then
        log_error "Failed to create app directory: ${APP_DIR}"
        return 1
    fi
    
    if ! mkdir -p "${BIN_DIR}" 2>/dev/null; then
        log_error "Failed to create bin directory: ${BIN_DIR}"
        return 1
    fi
    
    if ! mkdir -p "${DESKTOP_DIR}" 2>/dev/null; then
        log_error "Failed to create desktop directory: ${DESKTOP_DIR}"
        return 1
    fi
    
    log_info "Directories created successfully"
    return 0
}

# Create Python virtual environment
create_venv() {
    log_info "Creating virtual environment at ${VENV_DIR}..."
    
    if [[ -d "${VENV_DIR}" ]]; then
        log_warn "Virtual environment already exists. Removing old installation..."
        if ! rm -rf "${VENV_DIR}" 2>/dev/null; then
            log_error "Failed to remove old venv"
            return 1
        fi
    fi
    
    if ! python3 -m venv "${VENV_DIR}" 2>/dev/null; then
        log_error "Failed to create virtual environment"
        return 1
    fi
    
    log_info "Virtual environment created successfully"
    return 0
}

# Activate and upgrade pip
upgrade_pip() {
    log_info "Upgrading pip, setuptools, and wheel..."
    
    # shellcheck disable=SC1091
    if ! source "${VENV_DIR}/bin/activate" 2>/dev/null; then
        log_error "Failed to activate virtual environment"
        return 1
    fi
    
    if ! pip install --no-cache-dir --upgrade pip setuptools wheel 2>/dev/null; then
        log_error "Failed to upgrade pip"
        deactivate 2>/dev/null || true
        return 1
    fi
    
    deactivate 2>/dev/null || true
    return 0
}

# Install the application from current directory or PyPI
install_app() {
    log_info "Installing Sunbeam application..."
    
    # shellcheck disable=SC1091
    if ! source "${VENV_DIR}/bin/activate" 2>/dev/null; then
        log_error "Failed to activate virtual environment for app installation"
        return 1
    fi
    
    # Try installing from current directory first (if setup.py exists)
    if [[ -f "${SOURCE_ROOT}/setup.py" ]] || [[ -f "${SOURCE_ROOT}/pyproject.toml" ]]; then
        log_info "Installing from local source..."
        # Stage the source under APP_DIR before installing: an editable install that
        # points at wherever the tarball was unpacked stops working the moment that
        # directory is cleaned up.
        local staged="${APP_DIR}/src"
        rm -rf "${staged}"
        mkdir -p "${staged}"
        if ! tar -cf - \
                --exclude=.git --exclude=.venv --exclude=__pycache__ \
                --exclude=.pytest_cache --exclude='*.pyc' \
                -C "${SOURCE_ROOT}" . | tar -xf - -C "${staged}"; then
            log_error "Failed to stage source into ${staged}"
            deactivate 2>/dev/null || true
            return 1
        fi
        if ! pip install --no-cache-dir -e "${staged}" 2>/dev/null; then
            log_error "Failed to install from local source"
            deactivate 2>/dev/null || true
            return 1
        fi
    else
        # Otherwise try to install from PyPI
        log_info "Installing from PyPI..."
        if ! pip install --no-cache-dir sunbeam 2>/dev/null; then
            # Say it plainly. The previous version warned and then reported success,
            # which is how a machine ended up with a venv and no application in it.
            log_error "No installable package: no pyproject.toml/setup.py here and 'sunbeam' is not on PyPI"
            deactivate 2>/dev/null || true
            return 1
        fi
    fi

    # Prove the entry point exists before reporting success.
    if [[ ! -x "${VENV_DIR}/bin/sunbeam" ]]; then
        log_error "Install finished but ${VENV_DIR}/bin/sunbeam is missing"
        deactivate 2>/dev/null || true
        return 1
    fi
    
    deactivate 2>/dev/null || true
    log_info "Application installed successfully"
    return 0
}

# Create desktop entry
install_vdisplay() {
    local src="${SOURCE_ROOT}/scripts/vdisplay"
    if [[ ! -f "$src" ]]; then
        return 1
    fi
    mkdir -p "${BIN_DIR}"
    install -m 0755 "$src" "${BIN_DIR}/vdisplay" || return 1
    log_info "Virtual display helper installed at: ${BIN_DIR}/vdisplay"
    # The guard timer and the Sunshine ExecStopPost drop-in are what make recovery
    # survive a crash or a reboot. Installing the script without them leaves a session
    # that only ends cleanly when it ends politely.
    if "${BIN_DIR}/vdisplay" install >/dev/null 2>&1; then
        log_info "Crash-recovery guard installed (sunbeam-guard.timer)"
        # The tracked units poll every 30 s instead of 5 s (recovery is event-driven
        # through Sunshine's ExecStopPost); they replace what `vdisplay install` wrote.
        local unit_dir="${XDG_CONFIG_HOME:-${HOME}/.config}/systemd/user"
        if [[ -f "${SOURCE_ROOT}/packaging/systemd/sunbeam-guard.timer" ]]; then
            install -m 0644 "${SOURCE_ROOT}/packaging/systemd/sunbeam-guard.timer" \
                "${unit_dir}/sunbeam-guard.timer" \
                && install -m 0644 "${SOURCE_ROOT}/packaging/systemd/sunbeam-guard.service" \
                    "${unit_dir}/sunbeam-guard.service" \
                && systemctl --user daemon-reload 2>/dev/null \
                && systemctl --user restart sunbeam-guard.timer 2>/dev/null || true
        fi
        # B36: KWIN_WAYLAND_NO_PERMISSION_CHECKS is required by the kwin capture
        # backend. It ships as a Sunshine-scoped drop-in, never as a session-wide
        # environment variable, so only Sunshine's process tree is exempt.
        local grab="${SOURCE_ROOT}/packaging/systemd/sunshine.service.d/10-kwin-grab.conf"
        if [[ -f "${grab}" ]]; then
            mkdir -p "${unit_dir}/sunshine.service.d"
            install -m 0644 "${grab}" "${unit_dir}/sunshine.service.d/10-kwin-grab.conf" \
                && systemctl --user daemon-reload 2>/dev/null || true
        fi
    else
        log_warn "Could not install the crash-recovery guard"
    fi
    return 0
}

create_desktop_entry() {
    log_info "Creating desktop entry at ${DESKTOP_FILE}..."
    
    local wrapper_script="${BIN_DIR}/${APP_NAME}"
    
    # Create wrapper script for launching from desktop.
    # Call the venv's entry point by absolute path: `sunbeam` after activation
    # resolves to this wrapper first (BIN_DIR is already on PATH), so a bare name
    # re-executes the wrapper and recurses until bash refuses.
    if ! cat > "${wrapper_script}" << 'EOF'
#!/bin/bash
APP_DIR="${HOME}/.local/share/sunbeam"
VENV_DIR="${APP_DIR}/venv"
ENTRY="${VENV_DIR}/bin/sunbeam"
if [[ -x "${ENTRY}" ]]; then
    exec "${ENTRY}" "$@"
elif [[ -f "${VENV_DIR}/bin/activate" ]]; then
    # Fall back to the module form if the console script is missing.
    exec "${VENV_DIR}/bin/python" -m app.main "$@"
else
    echo "Error: virtual environment not found at ${VENV_DIR}" >&2
    echo "Reinstall with: bash packaging/install.sh install" >&2
    exit 1
fi
EOF
    then
        log_error "Failed to create wrapper script"
        return 1
    fi
    
    if ! chmod +x "${wrapper_script}" 2>/dev/null; then
        log_error "Failed to make wrapper script executable"
        return 1
    fi
    
    # Create desktop entry file
    if ! cat > "${DESKTOP_FILE}" << EOF
[Desktop Entry]
Type=Application
Name=Sunbeam
Comment=Connect and control devices via iPad
Exec=${wrapper_script}
Icon=applications-internet
Categories=Utility;
Terminal=false
Version=1.0
EOF
    then
        log_error "Failed to create desktop entry"
        return 1
    fi
    
    if ! chmod 644 "${DESKTOP_FILE}" 2>/dev/null; then
        log_error "Failed to set desktop file permissions"
        return 1
    fi
    
    log_info "Desktop entry created successfully"
    return 0
}

# Install the firewall rules the app advertises: the USB tether and hotspot subnets
# must be reachable on the panel and Sunshine ports, and the rules must survive a
# cable being moved to another port.
install_firewall_rules() {
    local script_src="${SOURCE_ROOT}/scripts/sunbeam-firewall"
    local hook_src="${SOURCE_ROOT}/scripts/90-sunbeam-firewall"

    if ! command -v ufw >/dev/null 2>&1; then
        log_warn "ufw not found; skipping firewall rules (Sunshine and the panel may be unreachable over the cable)"
        return 0
    fi
    if [[ ! -f "${script_src}" || ! -f "${hook_src}" ]]; then
        log_warn "firewall scripts missing from the source tree; skipping"
        return 0
    fi

    log_info "Installing firewall rules (needs sudo)..."
    sudo install -m 0755 "${script_src}" /usr/local/sbin/sunbeam-firewall || return 1
    sudo install -m 0755 -o root -g root "${hook_src}" \
        /etc/NetworkManager/dispatcher.d/90-sunbeam-firewall || return 1
    sudo /usr/local/sbin/sunbeam-firewall || log_warn "firewall script reported an error"

    log_info "Firewall rules installed; they reassert themselves on every link change"
}

# Install the privileged display helper and its sudoers grant.
#
# Needed because /sys/class/drm/*/status is root-writable only, and kscreen-doctor
# cannot switch the last panel off (it reports success and changes nothing). The
# helper is the sole escalation path: it accepts one connector name already present
# under /sys/class/drm and one of on|off, or backlight 0|4.
install_display_privilege() {
    local helper_dir="/usr/local/lib/sunbeam"
    local helper="${helper_dir}/display-priv"
    local sudoers="/etc/sudoers.d/sunbeam-display"
    local source_helper="${SCRIPT_DIR}/display-priv"

    if [[ ! -f "${source_helper}" ]]; then
        log_warn "display-priv not found next to install.sh; skipping display privilege setup"
        return 0
    fi

    log_info "Installing privileged display helper (needs sudo)..."

    if ! sudo install -d -m 0755 "${helper_dir}"; then
        log_warn "Could not create ${helper_dir}; solo mode will not be able to switch the panel off"
        return 1
    fi
    if ! sudo install -m 0755 "${source_helper}" "${helper}"; then
        log_warn "Could not install ${helper}"
        return 1
    fi

    # Enumerate the connectors THIS machine actually has. Naming a fixed list meant the
    # grant was correct on the machine it was written on and silently useless everywhere
    # else - solo mode would fail with no error because the permit named a connector
    # that did not exist.
    local connectors=()
    local status name
    for status in /sys/class/drm/card*-*/status; do
        [[ -e "${status}" ]] || continue
        name="${status%/status}"
        name="${name##*/}"
        name="${name#card*-}"
        [[ "${name}" =~ ^[A-Za-z0-9-]+$ ]] || continue
        connectors+=("${name}")
    done
    # One entry per connector even when a card exposes duplicates.
    mapfile -t connectors < <(printf '%s\n' "${connectors[@]}" | sort -u)

    if [[ ${#connectors[@]} -eq 0 ]]; then
        log_warn "No DRM connectors found under /sys/class/drm; solo mode will not be able to switch a panel off"
        return 1
    fi
    log_info "Granting display control for: ${connectors[*]}"

    # Exact command lines, one per connector: no wildcard, no shell, no free arguments.
    local rule lines=""
    for name in "${connectors[@]}"; do
        lines+="${helper} connector ${name} on, \\
    ${helper} connector ${name} off, \\
"
    done

    local backlight=""
    if [[ -d /sys/class/backlight/intel_backlight ]]; then
        backlight="${helper} backlight 0, \\
    ${helper} backlight 4"
    else
        backlight="${helper} backlight 0"
    fi

    rule=$(cat <<EOF
# sunbeam: switch one display connector on or off, and the intel backlight.
# Generated for this machine on $(date +%Y-%m-%d) by packaging/install.sh.
${SUDO_USER:-$USER} ALL=(root) NOPASSWD: ${lines}    ${backlight}
EOF
)

    if ! printf '%s\n' "${rule}" | sudo tee "${sudoers}" >/dev/null; then
        log_warn "Could not write ${sudoers}"
        return 1
    fi
    sudo chmod 0440 "${sudoers}"

    if ! sudo visudo -cf "${sudoers}" >/dev/null 2>&1; then
        log_error "Generated sudoers file is invalid; removing it"
        sudo rm -f "${sudoers}"
        return 1
    fi

    log_info "Display helper installed with a narrow sudoers grant for ${#connectors[@]} connector(s)"
}

# Install systemd user unit for autostart
install_systemd_user_unit() {
    if [[ "${AUTOSTART_MODE}" != true ]]; then
        return 0
    fi
    
    log_info "Installing systemd user unit for autostart..."
    
    mkdir -p "${SYSTEMD_USER_UNIT_DIR}" 2>/dev/null
    
    if ! cat > "${SYSTEMD_UNIT_FILE}" << EOF
[Unit]
Description=Sunbeam
After=network.target

[Service]
Type=simple
ExecStart=${VENV_DIR}/bin/python -m app.main
Restart=on-failure
RestartSec=10

[Install]
WantedBy=default.target
EOF
    then
        log_error "Failed to create systemd user unit"
        return 1
    fi
    
    # Enable the unit
    if ! systemctl --user daemon-reload 2>/dev/null; then
        log_warn "Failed to reload systemd user daemon"
    fi
    
    if ! systemctl --user enable sunbeam.service 2>/dev/null; then
        log_warn "Failed to enable sunbeam.service (may not support user units)"
    fi
    
    log_info "Systemd user unit installed at ${SYSTEMD_UNIT_FILE}"
    log_info "To disable autostart: systemctl --user disable sunbeam.service"
    return 0
}

# Run environment self-check
run_self_check() {
    log_info "Running environment self-check..."
    echo ""
    
    # shellcheck disable=SC1091
    if ! source "${VENV_DIR}/bin/activate" 2>/dev/null; then
        log_warn "Could not run self-check (failed to activate venv)"
        return 0
    fi
    
    if ! QT_QPA_PLATFORM=offscreen python -m app.main --self-check 2>&1; then
        log_warn "Some required tools are missing. The app will have limited functionality."
        log_warn "See the report above for details on how to install missing tools."
    fi
    
    deactivate 2>/dev/null || true
    echo ""
    return 0
}

# Perform installation
do_install() {
    log_info "Starting Sunbeam installation..."
    
    if ! check_python; then
        return 1
    fi
    
    if ! check_build_tools; then
        return 1
    fi

    install_firewall_rules

    # The display control path talks to the running compositor. An X11 session installs
    # without complaint and then fails at the first solo-mode switch, with nothing in
    # the installer's output to explain it.
    if [[ "${XDG_SESSION_TYPE:-}" != "wayland" ]]; then
        log_warn "This is not a Wayland session (XDG_SESSION_TYPE=${XDG_SESSION_TYPE:-unset})."
        log_warn "Display switching needs KDE Plasma on Wayland; everything else will work."
    fi
    
    # Check system dependencies (warning only, not fatal)
    check_system_dependencies
    
    if ! create_directories; then
        return 1
    fi
    
    if ! create_venv; then
        return 1
    fi
    
    if ! upgrade_pip; then
        return 1
    fi
    
    if ! install_app; then
        return 1
    fi

    # The app looks this up with shutil.which(); nothing put it on PATH before, so the
    # virtual display was dead on every fresh install unless the script had been copied
    # there by hand.
    if ! install_vdisplay; then
        log_warn "Virtual display helper not installed; the iPad will capture the laptop panel"
    fi
    
    if ! create_desktop_entry; then
        return 1
    fi
    
    # Install systemd user unit if requested
    if ! install_systemd_user_unit; then
        log_warn "Failed to install systemd user unit (optional feature)"
    fi

    # Privileged helper for solo mode; without it the panel cannot be switched off.
    if ! install_display_privilege; then
        log_warn "Solo mode will not be able to switch a display off until this is fixed"
    fi
    
    # Run self-check
    run_self_check
    
    log_info "Installation completed successfully!"
    log_info "App installed to: ${APP_DIR}"
    log_info "Launcher created at: ${BIN_DIR}/${APP_NAME}"
    log_info "Desktop entry created at: ${DESKTOP_FILE}"
    
    if [[ "${AUTOSTART_MODE}" == true ]]; then
        log_info "Autostart enabled. To disable: systemctl --user disable sunbeam.service"
    fi
    
    log_info "To uninstall, run: bash install.sh uninstall"
    
    return 0
}

# Perform uninstallation.
#
# There used to be two uninstallers: this one, which removed only user files and
# reported "no installation found" when the app directory was already gone, and
# packaging/uninstall.sh, which also removes the helper, the sudoers grant and the
# firewall hook. Delegating means one implementation and no leftovers.
do_uninstall() {
    local script="${SCRIPT_DIR}/uninstall.sh"

    if [[ ! -f "${script}" ]]; then
        log_error "uninstall.sh not found next to install.sh"
        return 1
    fi

    HOME="${HOME}" bash "${script}"
}

# Display usage information
show_usage() {
    cat << EOF
Sunbeam Installer (Non-Arch Manual venv Installation)

Usage: bash install.sh [COMMAND] [--autostart]

Commands:
  install     Install Sunbeam to ~/.local/share/sunbeam/ (default)
  uninstall   Remove Sunbeam and all associated files
  help        Show this message

Options:
  --autostart Install a systemd user unit so the panel starts with your session

Examples:
  bash install.sh install
  bash install.sh install --autostart
  bash install.sh uninstall
  bash install.sh help

Installation Details:
  - Target Directory: ${APP_DIR}
  - Virtual Environment: ${VENV_DIR}
  - Launcher Script: ${BIN_DIR}/${APP_NAME}
  - Desktop Entry: ${DESKTOP_FILE}

EOF
}

# Main entry point
main() {
    local action="${1:-install}"
    
    # Parse all arguments for flags
    shift || true
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --autostart)
                AUTOSTART_MODE=true
                ;;
            *)
                log_error "Unknown flag: $1"
                show_usage
                exit 1
                ;;
        esac
        shift
    done
    
    case "${action}" in
        install)
            do_install
            ;;
        uninstall)
            do_uninstall
            ;;
        help|--help|-h)
            show_usage
            exit 0
            ;;
        *)
            log_error "Unknown command: ${action}"
            echo ""
            show_usage
            exit 1
            ;;
    esac
}

main "$@"
exit $?
