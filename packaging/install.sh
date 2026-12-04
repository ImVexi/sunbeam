#!/bin/bash

# Sunbeam Installer - Non-Arch Manual venv Installation
# Installs app into ~/.local/share/sunbeam/ with desktop entry
# Usage: bash install.sh [install|uninstall] [--autostart] [--purge]
#
# Run this as your normal desktop user, NOT with sudo. The script asks for sudo
# itself for the few system-wide files it installs (display helper, sudoers rule,
# firewall hook). Running the whole script under sudo used to install the venv and
# the desktop entry into /root and grant the sudoers rule to the wrong account.

set -o pipefail
# ERR traps must fire inside functions too, otherwise a failed `install` in a helper
# would be invisible to the rollback handler.
set -o errtrace

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly SCRIPT_DIR
# The source tree sits one level above packaging/. Detection and staging must use the
# repo root, not the directory this script happens to live in.
SOURCE_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
readonly SOURCE_ROOT
readonly APP_NAME="sunbeam"
readonly APP_DIR="${HOME}/.local/share/${APP_NAME}"
readonly VENV_DIR="${APP_DIR}/venv"
readonly BIN_DIR="${HOME}/.local/bin"
readonly DESKTOP_DIR="${HOME}/.local/share/applications"
readonly DESKTOP_FILE="${DESKTOP_DIR}/${APP_NAME}.desktop"
readonly PYTHON_MIN_VERSION="3.10"
readonly SYSTEMD_USER_UNIT_DIR="${HOME}/.config/systemd/user"
readonly SYSTEMD_UNIT_FILE="${SYSTEMD_USER_UNIT_DIR}/sunbeam.service"

# System-wide destinations.
#
# SUNBEAM_SYSTEM_ROOT exists only so the packaging tests can exercise the installer
# against a throwaway tree. It is never set in normal use; everything below resolves
# to the real paths when it is empty. Root is additionally refused unless that test
# root is set (see require_normal_user), so this cannot turn a real install into a
# write somewhere unexpected.
readonly SYSTEM_ROOT="${SUNBEAM_SYSTEM_ROOT:-}"
readonly HELPER_DIR="${SYSTEM_ROOT}/usr/local/lib/sunbeam"
readonly HELPER_FILE="${HELPER_DIR}/display-priv"
readonly MANIFEST_FILE="${HELPER_DIR}/install-manifest"
readonly SUDOERS_FILE="${SYSTEM_ROOT}/etc/sudoers.d/sunbeam-display"
readonly FIREWALL_SCRIPT="${SYSTEM_ROOT}/usr/local/sbin/sunbeam-firewall"
readonly FIREWALL_HOOK="${SYSTEM_ROOT}/etc/NetworkManager/dispatcher.d/90-sunbeam-firewall"
readonly DRM_ROOT="${SUNBEAM_DRM_ROOT:-/sys/class/drm}"
readonly BACKLIGHT_ROOT="${SUNBEAM_BACKLIGHT_ROOT:-/sys/class/backlight}"

# Install flags
AUTOSTART_MODE=false
PURGE_MODE=false

# Rollback bookkeeping. Each flag records an artifact this run created, so an
# interrupted install removes exactly those and never a file that predated it.
SYSTEM_PHASE=false
CREATED_HELPER_DIR=false
CREATED_HELPER=false
CREATED_SUDOERS=false
# Set when an operator-owned sudoers file was moved aside; rollback puts it back.
SUDOERS_BACKUP=""
CREATED_FIREWALL_SCRIPT=false
CREATED_FIREWALL_HOOK=false

# User-level rollback bookkeeping: files/dirs created by THIS run are removed, files
# that existed before are backed up and restored. Nothing pre-existing is deleted.
USER_PHASE=false
USER_NEW_FILES=()
USER_NEW_DIRS=()
USER_BACKUPS=()
USER_BACKUP_DIR=""
USER_UNITS_CREATED=()
VENV_TOUCHED=false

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

# Refuse to run under sudo/root. Paths below are derived from HOME, so a root run
# installs into /root and writes a sudoers grant for the invoking user who then owns
# nothing the grant points at.
require_normal_user() {
    if [[ "${EUID:-$(id -u)}" -eq 0 ]]; then
        # Test hook: only honoured together with an explicit throwaway system root.
        if [[ "${SUNBEAM_ALLOW_ROOT:-0}" == "1" && -n "${SYSTEM_ROOT}" ]]; then
            return 0
        fi
        log_error "Do not run this installer with sudo or as root."
        log_error "Run it as your normal desktop user instead:"
        log_error "    bash packaging/install.sh ${1:-install}"
        log_error "The script invokes sudo itself for the system-wide parts."
        return 1
    fi
    return 0
}

# Check if Python is available and meets the minimum version.
# pyproject.toml requires >=3.10 and several modules use PEP 585 generics that fail
# to import on 3.8/3.9, so merely printing the version was not enough.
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

    if ! python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
        log_error "Python ${py_version} is too old; Sunbeam requires Python ${PYTHON_MIN_VERSION}+"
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

# Resolve the distro's package name for a tool. The table only contains names that
# actually exist in each archive; Sunshine is not packaged by any of them and is
# reported separately with its upstream/AUR install path.
package_for() {
    local manager="$1" tool="$2"
    case "${manager}:${tool}" in
        pacman:kscreen-doctor)   echo "kscreen" ;;
        pacman:nmcli)            echo "networkmanager" ;;
        pacman:iw)               echo "iw" ;;
        pacman:vainfo)           echo "libva-utils" ;;
        pacman:hostapd)          echo "hostapd" ;;
        pacman:dnsmasq)          echo "dnsmasq" ;;
        pacman:krfb-virtualmonitor) echo "krfb" ;;
        pacman:qdbus6)           echo "qt6-tools" ;;
        pacman:kreadconfig6)     echo "kconfig" ;;
        pacman:pw-dump)          echo "pipewire" ;;
        pacman:ss)               echo "iproute2" ;;
        pacman:flock)            echo "util-linux" ;;
        pacman:visudo)           echo "sudo" ;;
        pacman:systemd-run)      echo "systemd" ;;
        pacman:ps)               echo "procps-ng" ;;
        pacman:ufw)              echo "ufw" ;;
        apt:kscreen-doctor)      echo "kscreen" ;;
        apt:nmcli)               echo "network-manager" ;;
        apt:iw)                  echo "iw" ;;
        apt:vainfo)              echo "vainfo" ;;
        apt:hostapd)             echo "hostapd" ;;
        apt:dnsmasq)             echo "dnsmasq" ;;
        apt:krfb-virtualmonitor) echo "krfb" ;;
        apt:qdbus6)              echo "qdbus-qt6" ;;
        apt:kreadconfig6)        echo "libkf6config-bin" ;;
        apt:pw-dump)             echo "pipewire-bin" ;;
        apt:ss)                  echo "iproute2" ;;
        apt:flock)               echo "util-linux" ;;
        apt:visudo)              echo "sudo" ;;
        apt:systemd-run)         echo "systemd" ;;
        apt:ps)                  echo "procps" ;;
        apt:ufw)                 echo "ufw" ;;
        dnf:kscreen-doctor)      echo "kscreen" ;;
        dnf:nmcli)               echo "NetworkManager" ;;
        dnf:iw)                  echo "iw" ;;
        dnf:vainfo)              echo "libva-utils" ;;
        dnf:hostapd)             echo "hostapd" ;;
        dnf:dnsmasq)             echo "dnsmasq" ;;
        dnf:krfb-virtualmonitor) echo "krfb" ;;
        dnf:qdbus6)              echo "qt6-qttools" ;;
        dnf:kreadconfig6)        echo "kf6-kconfig" ;;
        dnf:pw-dump)             echo "pipewire" ;;
        dnf:ss)                  echo "iproute" ;;
        dnf:flock)               echo "util-linux" ;;
        dnf:visudo)              echo "sudo" ;;
        dnf:systemd-run)         echo "systemd" ;;
        dnf:ps)                  echo "procps-ng" ;;
        dnf:ufw)                 echo "ufw" ;;
        *)                       echo "" ;;
    esac
}

install_command_for() {
    local manager="$1"
    shift
    case "${manager}" in
        pacman) echo "sudo pacman -S --needed $*" ;;
        apt)    echo "sudo apt install $*" ;;
        dnf)    echo "sudo dnf install $*" ;;
        *)      echo "" ;;
    esac
}

# Check for system dependencies and print the exact command for what is missing.
# This remains advisory: a user who only wants the panel should not be blocked by a
# missing hotspot tool. The important part is that the message is actionable.
check_system_dependencies() {
    log_info "Checking system dependencies..."

    local pkg_manager="" pkg_manager_name=""
    if command -v pacman &> /dev/null; then
        pkg_manager="pacman"; pkg_manager_name="Arch"
    elif command -v apt &> /dev/null; then
        pkg_manager="apt"; pkg_manager_name="Debian/Ubuntu"
    elif command -v dnf &> /dev/null; then
        pkg_manager="dnf"; pkg_manager_name="Fedora"
    fi

    # tool|required?|feature
    local -a tools=(
        "kscreen-doctor|required|display switching"
        "nmcli|required|networking/hotspot"
        "iw|optional|Wi-Fi/hotspot detection"
        "sunshine|optional|Moonlight streaming (install separately)"
        "vainfo|optional|encoder diagnostics"
        "hostapd|optional|shared access point"
        "dnsmasq|optional|shared access point DHCP/DNS"
        "krfb-virtualmonitor|optional|virtual display"
        "qdbus6|optional|KWin gesture shortcuts"
        "kreadconfig6|optional|touch profiles"
        "pw-dump|optional|audio routing"
        "ss|optional|stream/port checks"
        "flock|optional|vdisplay locking"
        "ps|optional|process checks"
    )

    local entry tool required feature status pkg
    local -a missing_pkgs=() missing_tools=()
    local missing_sunshine=false

    echo ""
    echo "System Dependency Status (${pkg_manager_name:-unknown distro}):"
    printf "%-22s %-10s %-24s %s\n" "Tool" "Status" "Package" "Feature"
    printf "%-22s %-10s %-24s %s\n" "---" "---" "---" "---"

    for entry in "${tools[@]}"; do
        IFS='|' read -r tool required feature <<< "${entry}"
        if command -v "${tool}" &> /dev/null; then
            printf "%-22s %-10s %-24s %s\n" "${tool}" "ok" "installed" "${feature}"
            continue
        fi

        status="missing"
        [[ "${required}" == "optional" ]] && status="optional"
        pkg=""
        if [[ -n "${pkg_manager}" ]]; then
            pkg="$(package_for "${pkg_manager}" "${tool}")"
        fi
        if [[ "${tool}" == "sunshine" ]]; then
            missing_sunshine=true
            pkg="not in distro repos"
        elif [[ -n "${pkg}" ]]; then
            missing_pkgs+=("${pkg}")
        else
            missing_tools+=("${tool}")
            pkg="unknown"
        fi
        printf "%-22s %-10s %-24s %s\n" "${tool}" "${status}" "${pkg}" "${feature}"
    done

    echo ""
    if [[ ${#missing_pkgs[@]} -gt 0 && -n "${pkg_manager}" ]]; then
        # Deduplicate while preserving order (a package can provide several tools).
        local -a unique=()
        local candidate seen
        for candidate in "${missing_pkgs[@]}"; do
            seen=false
            for existing in "${unique[@]}"; do
                [[ "${existing}" == "${candidate}" ]] && seen=true && break
            done
            $seen || unique+=("${candidate}")
        done
        log_warn "Install the missing packages with:"
        log_warn "    $(install_command_for "${pkg_manager}" "${unique[*]}")"
    fi
    if [[ ${#missing_tools[@]} -gt 0 ]]; then
        log_warn "Not in the dependency table for this distro: ${missing_tools[*]}"
        log_warn "Install them with your package manager if the related feature is needed."
    fi
    if [[ "${missing_sunshine}" == true ]]; then
        log_warn "Sunshine is not packaged by Arch/Fedora/Debian/Ubuntu. Install it from"
        log_warn "https://github.com/LizardByte/Sunshine/releases (Arch: AUR package 'sunshine')."
    fi

    return 0
}

# Record a user-level file BEFORE writing it. Pre-existing files are copied aside so a
# failed run restores them; new ones are removed on rollback.
user_track_file() {
    local path="$1" idx
    [[ "${USER_PHASE}" == true ]] || return 0
    if [[ -e "${path}" || -L "${path}" ]]; then
        if [[ -z "${USER_BACKUP_DIR}" ]]; then
            USER_BACKUP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/sunbeam-user-bak.XXXXXX")" || return 0
        fi
        idx=${#USER_BACKUPS[@]}
        if cp -p "${path}" "${USER_BACKUP_DIR}/${idx}" 2>/dev/null; then
            USER_BACKUPS+=("${path}|${USER_BACKUP_DIR}/${idx}")
        fi
    else
        USER_NEW_FILES+=("${path}")
    fi
}

# mkdir -p that remembers every directory it had to create.
user_mkdir_p() {
    local dir="$1" missing=() d
    d="${dir}"
    while [[ -n "${d}" && "${d}" != "/" && ! -d "${d}" ]]; do
        missing+=("${d}")
        d="$(dirname "${d}")"
    done
    mkdir -p "${dir}" || return 1
    if [[ "${USER_PHASE}" == true ]]; then
        # Shallowest first, so reverse-order removal deletes children before parents.
        local i
        for (( i=${#missing[@]}-1; i>=0; i-- )); do
            USER_NEW_DIRS+=("${missing[i]}")
        done
    fi
    return 0
}

# Undo user-level changes made by this run. Safe to call more than once.
rollback_user_changes() {
    [[ "${USER_PHASE}" == true ]] || return 0
    USER_PHASE=false
    log_warn "Install failed; removing user-level files created by this run..."

    local u
    for u in "${USER_UNITS_CREATED[@]}"; do
        systemctl --user disable --now "${u}" >/dev/null 2>&1 || true
    done

    local f i pair orig bak
    for (( i=${#USER_NEW_FILES[@]}-1; i>=0; i-- )); do
        rm -f "${USER_NEW_FILES[i]}" 2>/dev/null || true
    done
    for pair in "${USER_BACKUPS[@]}"; do
        orig="${pair%%|*}"; bak="${pair#*|}"
        cp -p "${bak}" "${orig}" 2>/dev/null || log_warn "Could not restore ${orig}"
    done
    if [[ "${VENV_TOUCHED}" == true ]]; then
        restore_previous_venv
    fi
    for (( i=${#USER_NEW_DIRS[@]}-1; i>=0; i-- )); do
        rmdir "${USER_NEW_DIRS[i]}" 2>/dev/null || true
    done
    [[ -n "${USER_BACKUP_DIR}" ]] && rm -rf "${USER_BACKUP_DIR}"
    if (( ${#USER_UNITS_CREATED[@]} > 0 )); then
        systemctl --user daemon-reload >/dev/null 2>&1 || true
    fi
    log_warn "User-level changes rolled back."
}

# Install finished: drop the backups.
end_user_phase() {
    USER_PHASE=false
    [[ -n "${USER_BACKUP_DIR}" ]] && rm -rf "${USER_BACKUP_DIR}"
    USER_BACKUP_DIR=""
}

# Create installation directories
create_directories() {
    log_info "Creating installation directories..."

    if ! user_mkdir_p "${APP_DIR}" 2>/dev/null; then
        log_error "Failed to create app directory: ${APP_DIR}"
        return 1
    fi

    if ! user_mkdir_p "${BIN_DIR}" 2>/dev/null; then
        log_error "Failed to create bin directory: ${BIN_DIR}"
        return 1
    fi

    if ! user_mkdir_p "${DESKTOP_DIR}" 2>/dev/null; then
        log_error "Failed to create desktop directory: ${DESKTOP_DIR}"
        return 1
    fi

    log_info "Directories created successfully"
    return 0
}

# Build the virtual environment at its FINAL path. A venv is not relocatable: the
# shebang of every venv/bin/* script and VIRTUAL_ENV in activate embed the directory
# it was created in, so building in a staging directory and renaming it left a
# launcher pointing at a path that no longer existed (rc=127). The previous venv is
# moved aside first and restored if the new one fails verification.
VENV_BACKUP=""

restore_previous_venv() {
    rm -rf "${VENV_DIR}"
    if [[ -n "${VENV_BACKUP}" && -d "${VENV_BACKUP}" ]]; then
        mv "${VENV_BACKUP}" "${VENV_DIR}" || log_error "Could not restore previous venv from ${VENV_BACKUP}"
    fi
    VENV_BACKUP=""
    VENV_TOUCHED=false
}

# Verify an installed venv the way a user would run it: from a neutral directory,
# in isolated mode, so the source tree cannot satisfy `import app`.
verify_venv() {
    local py="${VENV_DIR}/bin/python" loc
    if ! ( cd / && "${VENV_DIR}/bin/pip" --version >/dev/null 2>&1 ); then
        log_error "venv console scripts cannot run (broken shebang?)"
        return 1
    fi
    loc=$( cd / && QT_QPA_PLATFORM=offscreen PYTHONSAFEPATH=1 "${py}" -I -c 'import app.main, sys; print(app.main.__file__)' 2>/dev/null ) || {
        log_error "New environment cannot import app.main"
        return 1
    }
    if [[ "${loc}" != "${VENV_DIR}"/* ]]; then
        log_error "app.main was imported from ${loc}, not from the venv"
        return 1
    fi
    if [[ ! -x "${VENV_DIR}/bin/sunbeam" ]]; then
        log_error "New environment has no sunbeam entry point"
        return 1
    fi
    if ! head -n1 "${VENV_DIR}/bin/sunbeam" | grep -qF "#!${VENV_DIR}/bin/python"; then
        log_error "sunbeam entry point shebang does not point at ${VENV_DIR}"
        return 1
    fi
    return 0
}

build_venv() {
    local staged_src="${APP_DIR}/src.new.$$"

    if [[ ! -f "${SOURCE_ROOT}/pyproject.toml" && ! -f "${SOURCE_ROOT}/setup.py" ]]; then
        log_error "No pyproject.toml/setup.py in ${SOURCE_ROOT}; cannot install from source"
        return 1
    fi

    VENV_BACKUP=""
    if [[ -e "${VENV_DIR}" ]]; then
        VENV_BACKUP="${APP_DIR}/venv.bak.$$"
        rm -rf "${VENV_BACKUP}"
        if ! mv "${VENV_DIR}" "${VENV_BACKUP}"; then
            log_error "Could not move the old virtual environment aside"
            VENV_BACKUP=""
            return 1
        fi
    fi
    # From here a rollback must put the previous venv back (or remove the new one).
    VENV_TOUCHED=true

    log_info "Building the virtual environment at ${VENV_DIR}..."
    rm -rf "${staged_src}"

    if ! python3 -m venv "${VENV_DIR}" 2>/dev/null; then
        log_error "Failed to create the new virtual environment"
        restore_previous_venv; return 1
    fi
    if ! "${VENV_DIR}/bin/python" -m pip install --no-cache-dir --upgrade pip setuptools wheel 2>/dev/null; then
        log_error "Failed to upgrade pip in the new virtual environment"
        restore_previous_venv; return 1
    fi

    log_info "Installing from local source..."
    mkdir -p "${staged_src}"
    if ! tar -cf - \
            --exclude=.git --exclude=.venv --exclude=__pycache__ \
            --exclude=.pytest_cache --exclude='*.pyc' \
            -C "${SOURCE_ROOT}" . | tar -xf - -C "${staged_src}"; then
        log_error "Failed to stage source into ${staged_src}"
        rm -rf "${staged_src}"; restore_previous_venv; return 1
    fi

    # Non-editable: the venv does not depend on the staging directory surviving.
    if ! "${VENV_DIR}/bin/python" -m pip install --no-cache-dir --no-build-isolation "${staged_src}" 2>/dev/null; then
        log_error "Failed to install Sunbeam into the new virtual environment"
        rm -rf "${staged_src}"; restore_previous_venv; return 1
    fi
    rm -rf "${staged_src}"

    if ! verify_venv; then
        restore_previous_venv; return 1
    fi

    log_info "Virtual environment ready; previous copy kept until the install completes"
    return 0
}

# Drop the previous venv only once the whole install has succeeded.
finalize_venv() {
    if [[ -n "${VENV_BACKUP}" && -d "${VENV_BACKUP}" ]]; then
        rm -rf "${VENV_BACKUP}"
    fi
    VENV_BACKUP=""
    VENV_TOUCHED=false
}

# Install the vdisplay helper. The crash-recovery guard is a systemd timer, i.e. an
# autostart-like feature: without --autostart it must not be enabled behind the
# user's back, so only the script is copied in that case.
install_vdisplay() {
    local src="${SOURCE_ROOT}/scripts/vdisplay"
    if [[ ! -f "$src" ]]; then
        return 1
    fi
    user_mkdir_p "${BIN_DIR}" || return 1
    user_track_file "${BIN_DIR}/vdisplay"
    install -m 0755 "$src" "${BIN_DIR}/vdisplay" || return 1
    log_info "Virtual display helper installed at: ${BIN_DIR}/vdisplay"

    if [[ "${AUTOSTART_MODE}" != true ]]; then
        log_info "Crash-recovery guard not installed (pass --autostart to enable it)"
        return 0
    fi

    # vdisplay writes these itself; record them first so a rollback removes them.
    local unit_dir="${SYSTEMD_USER_UNIT_DIR}"
    user_mkdir_p "${unit_dir}/sunshine.service.d" || true
    user_mkdir_p "${HOME}/.config/sunshine" || true
    user_track_file "${HOME}/.config/sunshine/vdisplay.lock"
    user_track_file "${HOME}/.config/sunshine/vdisplay.log"
    [[ -e "${unit_dir}/sunbeam-guard.timer" ]] || USER_UNITS_CREATED+=("sunbeam-guard.timer")
    user_track_file "${unit_dir}/sunbeam-guard.service"
    user_track_file "${unit_dir}/sunbeam-guard.timer"
    user_track_file "${unit_dir}/sunshine.service.d/sunbeam-recover.conf"
    if "${BIN_DIR}/vdisplay" install >/dev/null 2>&1; then
        log_info "Crash-recovery guard installed (sunbeam-guard.timer)"
    else
        log_warn "Could not install the crash-recovery guard"
    fi
    return 0
}

create_desktop_entry() {
    log_info "Creating desktop entry at ${DESKTOP_FILE}..."

    local wrapper_script="${BIN_DIR}/${APP_NAME}"
    user_track_file "${wrapper_script}"
    user_track_file "${DESKTOP_FILE}"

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

    # Create desktop entry file. Exec uses the wrapper's absolute path because the
    # desktop environment does not necessarily have ~/.local/bin on PATH; the path is
    # quoted so a home directory containing spaces still works.
    if ! cat > "${DESKTOP_FILE}" << EOF
[Desktop Entry]
Type=Application
Name=Sunbeam
Comment=Connect and control devices via iPad
Exec="${wrapper_script}"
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
        if command -v firewall-cmd >/dev/null 2>&1; then
            # Managing firewalld correctly (zones, runtime vs permanent, rich rules)
            # is a separate job. Say so instead of silently claiming success.
            log_warn "firewalld detected. Sunbeam does not manage firewalld rules."
            log_warn "Allow the client subnets (10.42.0.0/24, 10.42.1.0/24) to TCP 8787 and"
            log_warn "47984:48010 and UDP 47998:48010 yourself, or install ufw."
        else
            log_warn "Neither ufw nor firewalld found; skipping firewall rules."
            log_warn "Sunshine and the panel may be unreachable over the cable."
        fi
        return 0
    fi
    if [[ ! -f "${script_src}" || ! -f "${hook_src}" ]]; then
        log_warn "firewall scripts missing from the source tree; skipping"
        return 0
    fi

    # The firewall is optional: any failure below removes what this step created,
    # warns, and lets the rest of the install continue.
    log_info "Installing firewall rules (needs sudo)..."
    local fw_dir hook_dir created_script=false created_hook=false rc=0
    fw_dir="$(dirname "${FIREWALL_SCRIPT}")"
    hook_dir="$(dirname "${FIREWALL_HOOK}")"

    if ! sudo install -d -m 0755 "${fw_dir}"; then
        log_warn "Could not create ${fw_dir}; skipping firewall rules"
        return 0
    fi
    [[ -e "${FIREWALL_SCRIPT}" ]] || created_script=true
    if ! sudo install -m 0755 "${script_src}" "${FIREWALL_SCRIPT}"; then
        log_warn "Could not install ${FIREWALL_SCRIPT}; skipping firewall rules"
        [[ "${created_script}" == true ]] && sudo rm -f "${FIREWALL_SCRIPT}" 2>/dev/null
        return 0
    fi
    [[ "${created_script}" == true ]] && CREATED_FIREWALL_SCRIPT=true

    # The hook only makes sense where NetworkManager's dispatcher exists.
    if [[ -d "${hook_dir}" ]]; then
        [[ -e "${FIREWALL_HOOK}" ]] || created_hook=true
        if sudo install -m 0755 -o root -g root "${hook_src}" "${FIREWALL_HOOK}"; then
            [[ "${created_hook}" == true ]] && CREATED_FIREWALL_HOOK=true
        else
            log_warn "Could not install ${FIREWALL_HOOK}; rules will not re-apply on link changes"
            [[ "${created_hook}" == true ]] && sudo rm -f "${FIREWALL_HOOK}" 2>/dev/null
        fi
    else
        log_warn "${hook_dir} not found (NetworkManager missing?); skipping the link-change hook"
    fi

    sudo "${FIREWALL_SCRIPT}" || rc=$?
    case "${rc}" in
        0)
            log_info "Firewall rules installed"
            ;;
        2)
            log_warn "Firewall rules were NOT applied (ufw unavailable or inactive); skipped"
            ;;
        *)
            log_warn "Firewall script failed (rc=${rc}); continuing without firewall rules"
            ;;
    esac
    if [[ "${rc}" -ne 0 && "${CREATED_FIREWALL_HOOK}" == true ]]; then
        sudo rm -f "${FIREWALL_HOOK}" 2>/dev/null; CREATED_FIREWALL_HOOK=false
    fi
    if [[ "${rc}" -ne 0 && "${CREATED_FIREWALL_SCRIPT}" == true ]]; then
        sudo rm -f "${FIREWALL_SCRIPT}" 2>/dev/null; CREATED_FIREWALL_SCRIPT=false
    fi
    return 0
}

# Install the privileged display helper and its sudoers grant.
#
# Needed because /sys/class/drm/*/status is root-writable only, and kscreen-doctor
# cannot switch the last panel off (it reports success and changes nothing). The
# helper is the sole escalation path: it accepts one connector name already present
# under /sys/class/drm and one of on|off, or a backlight device and an integer power
# value. Every permitted command line is listed explicitly; there are no wildcards.
install_display_privilege() {
    local source_helper="${SCRIPT_DIR}/display-priv"

    if [[ ! -f "${source_helper}" ]]; then
        log_warn "display-priv not found next to install.sh; skipping display privilege setup"
        return 0
    fi

    log_info "Installing privileged display helper (needs sudo)..."

    if [[ ! -d "${HELPER_DIR}" ]]; then
        CREATED_HELPER_DIR=true
    fi
    if ! sudo install -d -m 0755 "${HELPER_DIR}"; then
        log_warn "Could not create ${HELPER_DIR}; solo mode will not be able to switch the panel off"
        return 1
    fi
    if [[ ! -e "${HELPER_FILE}" ]]; then
        CREATED_HELPER=true
    fi
    if ! sudo install -m 0755 "${source_helper}" "${HELPER_FILE}"; then
        log_warn "Could not install ${HELPER_FILE}"
        return 1
    fi

    # Enumerate the connectors THIS machine actually has. Naming a fixed list meant the
    # grant was correct on the machine it was written on and silently useless everywhere
    # else - solo mode would fail with no error because the permit named a connector
    # that did not exist.
    local connectors=() qualified=()
    local status name full
    for status in "${DRM_ROOT}"/card*-*/status; do
        [[ -e "${status}" ]] || continue
        name="${status%/status}"
        full="${name##*/}"
        name="${full#card*-}"
        [[ "${name}" =~ ^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$ ]] || continue
        connectors+=("${name}")
        # Card-qualified form: the only unambiguous one on hybrid-GPU laptops.
        [[ "${full}" =~ ^card[0-9]+-[A-Za-z0-9][A-Za-z0-9_-]{0,63}$ ]] && qualified+=("${full}")
    done
    # One entry per connector even when a card exposes duplicates.
    if [[ ${#connectors[@]} -gt 0 ]]; then
        mapfile -t connectors < <(printf '%s\n' "${connectors[@]}" | sort -u)
    fi

    # Backlight devices differ by laptop (intel_backlight, amdgpu_bl0, acpi_video0).
    # Enumerate what this machine has instead of hardcoding Intel.
    local backlights=()
    local bl bl_name
    for bl in "${BACKLIGHT_ROOT}"/*; do
        [[ -d "${bl}" ]] || continue
        bl_name="${bl##*/}"
        [[ "${bl_name}" =~ ^[A-Za-z0-9_.-]+$ ]] || continue
        [[ -e "${bl}/bl_power" ]] || continue
        backlights+=("${bl_name}")
    done

    if [[ ${#qualified[@]} -gt 0 ]]; then
        mapfile -t qualified < <(printf '%s\n' "${qualified[@]}" | sort -u)
    fi

    local -a specs=()
    for name in "${qualified[@]}"; do
        specs+=("${HELPER_FILE} connector ${name} on")
        specs+=("${HELPER_FILE} connector ${name} off")
    done
    for name in "${connectors[@]}"; do
        specs+=("${HELPER_FILE} connector ${name} on")
        specs+=("${HELPER_FILE} connector ${name} off")
    done
    # The app calls the one-argument form, which makes the helper pick a validated
    # backlight device. Named forms are granted too so manual use is possible.
    if [[ ${#backlights[@]} -gt 0 ]]; then
        specs+=("${HELPER_FILE} backlight 0")
        specs+=("${HELPER_FILE} backlight 4")
        for bl_name in "${backlights[@]}"; do
            specs+=("${HELPER_FILE} backlight ${bl_name} 0")
            specs+=("${HELPER_FILE} backlight ${bl_name} 4")
        done
    fi

    if [[ ${#specs[@]} -eq 0 ]]; then
        # Headless/VM hosts may expose no DRM connector and no backlight. That is not
        # an install failure: the rest of Sunbeam works, only solo mode cannot switch
        # a panel. Leave the helper installed; uninstall removes it.
        log_warn "No DRM connectors or backlights found; solo mode will be unavailable"
        return 0
    fi
    log_info "Granting display control for: ${connectors[*]:-none}"

    # Exact command lines, one per permitted operation: no wildcard, no shell, no
    # free arguments. Build the joined list separately so the last entry has no
    # trailing backslash.
    local joined="" spec
    for spec in "${specs[@]}"; do
        if [[ -n "${joined}" ]]; then
            joined+=$', \\\n    '
        fi
        joined+="${spec}"
    done

    local target_user
    target_user="${SUDO_USER:-}"
    if [[ -z "${target_user}" || "${target_user}" == "root" ]]; then
        target_user="$(id -un)"
    fi

    local rule
    rule=$(cat <<EOF
# sunbeam: switch one display connector on or off, and set backlight power.
# Generated for this machine on $(date +%Y-%m-%d) by packaging/install.sh.
# Exact command lines only; no wildcards and no shell.
${target_user} ALL=(root) NOPASSWD: ${joined}
EOF
)

    # Validate before touching /etc/sudoers.d. A broken file there can lock the user
    # out of sudo entirely, so write to a private temp file, check it with visudo,
    # then install it with the correct owner and mode.
    local tmp
    tmp=$(mktemp "${TMPDIR:-/tmp}/sunbeam-sudoers.XXXXXX") || return 1
    printf '%s\n' "${rule}" > "${tmp}"
    chmod 0600 "${tmp}"

    if ! sudo visudo -cf "${tmp}" >/dev/null 2>&1; then
        log_error "Generated sudoers file is invalid; not installing it"
        rm -f "${tmp}"
        return 1
    fi

    # /etc/sudoers.d exists on a normal system, but the packaged test root may not.
    if ! sudo install -d -m 0755 "$(dirname "${SUDOERS_FILE}")"; then
        log_warn "Could not create $(dirname "${SUDOERS_FILE}")"
        rm -f "${tmp}"
        return 1
    fi

    if [[ ! -e "${SUDOERS_FILE}" ]]; then
        CREATED_SUDOERS=true
    elif [[ -z "${SUDOERS_BACKUP}" ]]; then
        # A file with a dot in its name is ignored by sudo, so the backup is inert.
        if sudo cp -p "${SUDOERS_FILE}" "${SUDOERS_FILE}.sunbeam-bak"; then
            SUDOERS_BACKUP="${SUDOERS_FILE}.sunbeam-bak"
        else
            log_warn "Could not back up existing ${SUDOERS_FILE}"
            rm -f "${tmp}"
            return 1
        fi
    fi
    if ! sudo install -m 0440 -o root -g root "${tmp}" "${SUDOERS_FILE}"; then
        log_warn "Could not write ${SUDOERS_FILE}"
        rm -f "${tmp}"
        return 1
    fi
    rm -f "${tmp}"

    log_info "Display helper installed with a narrow sudoers grant for ${#connectors[@]} connector(s) and ${#backlights[@]} backlight(s)"
    return 0
}

# Record what was installed. Uninstall uses the fixed paths above; this manifest is
# for the administrator and for future migrations.
write_install_manifest() {
    local tmp
    tmp=$(mktemp "${TMPDIR:-/tmp}/sunbeam-manifest.XXXXXX") || return 0
    cat > "${tmp}" << EOF
# Installed by packaging/install.sh on $(date -Iseconds 2>/dev/null || date)
app_dir=${APP_DIR}
venv=${VENV_DIR}
launcher=${BIN_DIR}/${APP_NAME}
desktop=${DESKTOP_FILE}
helper=${HELPER_FILE}
sudoers=${SUDOERS_FILE}
firewall_script=${FIREWALL_SCRIPT}
firewall_hook=${FIREWALL_HOOK}
systemd_unit=${SYSTEMD_UNIT_FILE}
EOF
    sudo install -d -m 0755 "${HELPER_DIR}" 2>/dev/null || true
    sudo install -m 0644 "${tmp}" "${MANIFEST_FILE}" 2>/dev/null || true
    rm -f "${tmp}"
}

# Remove the system-wide artifacts created by this run. Called from the ERR/INT/TERM
# trap. It never deletes a path that existed before the install started.
rollback_system_changes() {
    if [[ "${SYSTEM_PHASE}" != true ]]; then
        rollback_user_changes
        return 0
    fi
    SYSTEM_PHASE=false
    trap - ERR INT TERM EXIT

    log_warn "Install failed; rolling back system-wide changes made by this run..."

    if [[ "${CREATED_FIREWALL_SCRIPT}" == true && -x "${FIREWALL_SCRIPT}" ]]; then
        sudo "${FIREWALL_SCRIPT}" --remove >/dev/null 2>&1 || true
    fi
    [[ "${CREATED_FIREWALL_HOOK}" == true ]] && sudo rm -f "${FIREWALL_HOOK}" 2>/dev/null || true
    [[ "${CREATED_FIREWALL_SCRIPT}" == true ]] && sudo rm -f "${FIREWALL_SCRIPT}" 2>/dev/null || true
    [[ "${CREATED_SUDOERS}" == true ]] && sudo rm -f "${SUDOERS_FILE}" 2>/dev/null || true
    if [[ -n "${SUDOERS_BACKUP}" && -e "${SUDOERS_BACKUP}" ]]; then
        sudo mv -f "${SUDOERS_BACKUP}" "${SUDOERS_FILE}" 2>/dev/null \
            || log_warn "Could not restore ${SUDOERS_FILE} from ${SUDOERS_BACKUP}"
    fi
    [[ "${CREATED_HELPER}" == true ]] && sudo rm -f "${HELPER_FILE}" 2>/dev/null || true
    if [[ "${CREATED_HELPER_DIR}" == true ]]; then
        sudo rm -f "${MANIFEST_FILE}" 2>/dev/null || true
        sudo rmdir "${HELPER_DIR}" 2>/dev/null || true
    fi

    log_warn "System-wide changes rolled back."
    rollback_user_changes
}

begin_system_phase() {
    SYSTEM_PHASE=true
    # A named handler keeps $? (the failing command's status) out of the trap string
    # and keeps shellcheck able to see it is assigned.
    _on_system_error() {
        local status=$?
        rollback_system_changes
        exit "${status:-1}"
    }
    _on_system_exit() {
        # Covers an `exit` that bypassed the ERR trap; a completed install clears
        # SYSTEM_PHASE in end_system_phase, so this is a no-op then.
        if [[ "${SYSTEM_PHASE}" == true ]]; then
            rollback_system_changes
        fi
    }
    trap '_on_system_error' ERR
    trap 'rollback_system_changes; exit 130' INT
    trap 'rollback_system_changes; exit 143' TERM
    trap '_on_system_exit' EXIT
}

end_system_phase() {
    SYSTEM_PHASE=false
    if [[ -n "${SUDOERS_BACKUP}" ]]; then
        sudo rm -f "${SUDOERS_BACKUP}" 2>/dev/null || true
        SUDOERS_BACKUP=""
    fi
    trap - ERR INT TERM EXIT
}

# Install systemd user unit for autostart.
#
# A GUI application has to be ordered after the compositor. The previous unit used
# After=network.target (a system target with no meaning in the user manager) and
# default.target, so it started before Wayland existed and exited with "could not
# connect to display".
install_systemd_user_unit() {
    if [[ "${AUTOSTART_MODE}" != true ]]; then
        return 0
    fi

    log_info "Installing systemd user unit for autostart..."

    user_mkdir_p "${SYSTEMD_USER_UNIT_DIR}" 2>/dev/null
    [[ -e "${SYSTEMD_UNIT_FILE}" ]] || USER_UNITS_CREATED+=("sunbeam.service")
    user_track_file "${SYSTEMD_UNIT_FILE}"

    if ! cat > "${SYSTEMD_UNIT_FILE}" << EOF
[Unit]
Description=Sunbeam
After=graphical-session.target
PartOf=graphical-session.target

[Service]
Type=simple
ExecStart="${BIN_DIR}/${APP_NAME}"
Restart=on-failure
RestartSec=10

[Install]
WantedBy=graphical-session.target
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

# Run environment self-check.
#
# Uses the venv interpreter by absolute path from a neutral directory (a bare `python`
# after `activate` resolves via PATH, and running from the repo lets the source tree
# satisfy imports the installed venv cannot), then runs the installed launcher. Missing
# desktop tools are advisory (the report says which); a launcher that cannot start or
# an application that cannot import is an install failure.
run_self_check() {
    log_info "Running environment self-check..."
    echo ""

    local launcher="${BIN_DIR}/${APP_NAME}" out rc

    if ! ( cd / && QT_QPA_PLATFORM=offscreen PYTHONSAFEPATH=1 "${VENV_DIR}/bin/python" -I -c 'import app.main' ) 2>/dev/null; then
        log_error "Self-check failed: ${VENV_DIR}/bin/python cannot import app.main"
        return 1
    fi

    if [[ ! -x "${launcher}" ]]; then
        log_error "Self-check failed: launcher ${launcher} is missing or not executable"
        return 1
    fi

    # `&& rc=0 || rc=$?` keeps a non-zero launcher status from tripping the ERR trap.
    out=$( cd / && QT_QPA_PLATFORM=offscreen PYTHONSAFEPATH=1 timeout 120 "${launcher}" --self-check 2>&1 ) && rc=0 || rc=$?
    printf '%s\n' "${out}"
    case "${rc}" in
        0) ;;
        126|127)
            log_error "Self-check failed: launcher ${launcher} could not be executed (rc=${rc})"
            return 1
            ;;
        *)
            if grep -qE 'Traceback|Self-check failed|No module named|ModuleNotFoundError' <<< "${out}" \
                    || ! grep -q 'Missing required tools' <<< "${out}"; then
                log_error "Self-check failed: launcher exited with rc=${rc}"
                return 1
            fi
            log_warn "Some required tools are missing. The app will have limited functionality."
            log_warn "See the report above for details on how to install missing tools."
            ;;
    esac

    echo ""
    return 0
}

# Perform installation. Any failure rolls back user-level files created by this run
# and restores the previous venv and files.
do_install() {
    local rc=0
    _do_install || rc=$?
    if [[ ${rc} -ne 0 ]]; then
        # rollback_system_changes also rolls back user-level files; outside the system
        # phase only the user-level part applies.
        if [[ "${SYSTEM_PHASE}" == true ]]; then
            rollback_system_changes
        else
            rollback_user_changes
        fi
    fi
    return "${rc}"
}

_do_install() {
    log_info "Starting Sunbeam installation..."

    require_normal_user install || return 1

    if ! check_python; then
        return 1
    fi

    if ! check_build_tools; then
        return 1
    fi

    # The display control path talks to the running compositor. An X11 session installs
    # without complaint and then fails at the first solo-mode switch, with nothing in
    # the installer's output to explain it.
    if [[ "${XDG_SESSION_TYPE:-}" != "wayland" ]]; then
        log_warn "This is not a Wayland session (XDG_SESSION_TYPE=${XDG_SESSION_TYPE:-unset})."
        log_warn "Display switching needs KDE Plasma on Wayland; everything else will work."
    fi

    # Check system dependencies (warning only, not fatal)
    check_system_dependencies

    USER_PHASE=true
    if ! create_directories; then
        return 1
    fi

    if ! build_venv; then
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

    # Everything above is user-owned and reversible without root. System-wide changes
    # come last and are rolled back as a unit if any of them fails: a partial run used
    # to leave ufw openings and a live dispatcher hook with no application behind them.
    begin_system_phase

    # Optional: install_firewall_rules warns and returns 0 on any failure.
    install_firewall_rules || log_warn "Firewall step reported an error; continuing"

    # Privileged helper for solo mode; without it the panel cannot be switched off.
    if ! install_display_privilege; then
        log_error "Display privilege setup failed"
        rollback_system_changes
        return 1
    fi

    write_install_manifest

    # Self-check while the system phase is still open: if the app cannot start, the
    # system-wide changes are rolled back along with the user-level ones.
    if ! run_self_check; then
        log_error "Installation failed the post-install self-check; Sunbeam will not start."
        return 1
    fi
    end_system_phase
    end_user_phase

    # The new venv has imported successfully and the entry point exists; the old one
    # is no longer needed.
    finalize_venv

    log_info "Installation completed successfully!"
    log_info "App installed to: ${APP_DIR}"
    log_info "Launcher created at: ${BIN_DIR}/${APP_NAME}"
    log_info "Desktop entry created at: ${DESKTOP_FILE}"

    if [[ "${AUTOSTART_MODE}" == true ]]; then
        log_info "Autostart enabled. To disable: systemctl --user disable sunbeam.service"
    fi

    # Be explicit about the features Sunbeam deliberately does not grant root for.
    # The hotspot/shared-AP code calls hostapd, dnsmasq, iptables and sysctl through
    # sudo; granting all of that passwordless would make the panel root-equivalent.
    log_info ""
    log_info "Features that need additional privileges (not granted by this installer):"
    log_info "  - Hotspot / shared access point: hostapd, dnsmasq, iptables, sysctl."
    log_info "    Configure them manually or run the hotspot from a root-owned service."
    log_info "  - Sunshine streaming: install and run Sunshine separately."

    log_info "To uninstall, run: bash packaging/install.sh uninstall"
    if [[ "${PURGE_MODE}" == true ]]; then
        log_info "User configuration will be removed too (--purge)."
    fi

    return 0
}

# Perform uninstallation. Flags are forwarded so `install.sh uninstall --purge`
# works through the documented entry point.
do_uninstall() {
    local script="${SCRIPT_DIR}/uninstall.sh"

    if [[ ! -f "${script}" ]]; then
        log_error "uninstall.sh not found next to install.sh"
        return 1
    fi

    HOME="${HOME}" bash "${script}" "$@"
}

# Display usage information
show_usage() {
    cat << EOF
Sunbeam Installer (Non-Arch Manual venv Installation)

Usage: bash install.sh [COMMAND] [--autostart] [--purge]

Run this as your normal desktop user, not with sudo.

Commands:
  install     Install Sunbeam to ~/.local/share/sunbeam/ (default)
  uninstall   Remove Sunbeam and all associated files
  help        Show this message

Options:
  --autostart Install and enable a systemd user unit so the panel starts with
              your graphical session (also installs the crash-recovery timer)
  --purge     With uninstall: also remove ~/.config/sunbeam and ~/.cache/sunbeam

Examples:
  bash install.sh install
  bash install.sh install --autostart
  bash install.sh uninstall
  bash install.sh uninstall --purge
  bash install.sh help

Installation Details:
  - Target Directory: ${APP_DIR}
  - Virtual Environment: ${VENV_DIR}
  - Launcher Script: ${BIN_DIR}/${APP_NAME}
  - Desktop Entry: ${DESKTOP_FILE}
  - Python: ${PYTHON_MIN_VERSION}+

EOF
}

# Main entry point
main() {
    local action="${1:-install}"

    # Parse all arguments for flags
    shift || true
    local -a uninstall_args=()
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --autostart)
                AUTOSTART_MODE=true
                ;;
            --purge)
                PURGE_MODE=true
                uninstall_args+=("--purge")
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
            do_uninstall "${uninstall_args[@]}"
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

# Allow tests to source the helpers without running an install.
if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    main "$@"
    exit $?
fi
