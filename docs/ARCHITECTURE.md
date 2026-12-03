# iPad Bridge Architecture

## Overview

iPad Bridge is a native PySide6/Qt Quick application that manages streaming from a KDE Plasma Wayland desktop to an iPad via Moonlight/Sunshine. The app runs entirely as the desktop user. The single privileged operation is a dedicated helper, display-priv, granted by a narrow sudoers rule: it takes one named DRM connector on or off the bus and sets the backlight, and refuses connector names that are not present under /sys/class/drm.

## Module Responsibilities

### Core Modules (pure Python, testable without PySide6)

#### `app/core/connection.py`
**Responsibility:** Detect and represent available network connections to the iPad.

- `ConnectionKind` enum: USB_NCM, ETHERNET, HOTSPOT, EXISTING_NETWORK, UNKNOWN
- `Connection` dataclass: Uniform representation with kind, interface, IP, gateway, quality, MTU
- `detect_connection()`: Probe available connections in priority order
- `parse_nmcli_device_list()`: Parse `nmcli device show` output

**Dependencies:** None (pure parsing functions use stdlib only)
**Usage:** UI calls detect_connection() to populate the connection picker; core networking via nmcli output parsing

#### `app/core/display.py`
**Responsibility:** Manage KScreen outputs and virtual display configuration.

- `DisplayMode` enum: EXTENDED, ONLY, MIRROR
- `KScreenOutput` dataclass: Output name, enabled, resolution, refresh rate, primary flag
- `DisplayManager`: Facade for KScreen operations
- `parse_kscreen_doctor_output()`: Parse `kscreen-doctor -o` output
- `is_stream_live()`: Check if Virtual-virtual-xdp-kde-* output exists and is enabled

**Key Decision (D3):** A stream is live if and only if the portal virtual output exists; not based on logs or sockets.

**Key Decision (D4):** Virtual output runs at scale 1.0 to avoid cursor offset issues with absolute coordinates.

**Dependencies:** kscreen-doctor (subprocess calls delegated to UI layer)
**Usage:** UI queries display mode and virtual output state; sets mode via display-priv

#### `app/core/sunshine.py`
**Responsibility:** Manage Sunshine streaming server and configuration.

- `SunshineStatus` dataclass: running, pin, clients_connected, config
- `SunshineConfig` dataclass: bitrate, resolution, fps, encoder, port, upnp_enabled
- `SunshineManager`: Start/stop/restart via systemctl --user, parse config, get PIN
- `parse_sunshine_config()`: Parse Sunshine config.conf
- `recommend_settings()`: Calculate bitrate/resolution/FPS for display size

**Dependencies:** systemctl --user, ~/.config/sunshine/config.conf
**Usage:** UI shows server status, control buttons, and recommendation engine

#### `app/core/net.py`
**Responsibility:** Manage NetworkManager profiles and firewall rules.

- `NetworkProfile` dataclass: name, interface, type, uuid, autoconnect
- `NetworkManager`: Create/modify/list profiles, add/remove firewall rules
- `parse_nmcli_connection_show()`: Parse `nmcli connection show` output

**Dependencies:** nmcli (NetworkManager), ufw (firewall)
**Usage:** Setup connection profiles for USB-C NCM, set firewall rules for Sunshine ports via the user's own ufw

## Data Flow

```
User Input (UI)
     ↓
Connection Picker → detect_connection() → list of Connection objects
     ↓
Display Mode Selector → set_display_mode() (via display-priv) → kscreen-doctor
     ↓
Sunshine Controls → SunshineManager.start/stop/restart() (via systemctl --user)
     ↓
Status Display ← is_stream_live(), SunshineManager.status(), parse_sunshine_config()
```

## Privilege Boundaries

### Unprivileged (app process)
- All core module parsing (pure Python)
- All UI rendering (Qt Quick)
- Reading config files in user home
- Reading systemctl --user status (user services)
- Starting/stopping user services via systemctl --user
- Reading NetworkManager state via nmcli (read-only)

### Privileged (display-priv, narrow sudoers)
- `org.ipadbridge.set-display-mode`: Set KScreen output modes (requires root for display config)
- `org.ipadbridge.network-profile-create`: Create NetworkManager profiles
- `org.ipadbridge.network-profile-modify`: Modify NetworkManager profiles
- `org.ipadbridge.firewall-rule-add`: Add ufw rules
- `org.ipadbridge.firewall-rule-remove`: Remove ufw rules

**Pattern:** `sudo /usr/local/lib/ipad-bridge/display-priv connector <name> on|off`, permitted by a sudoers rule listing exact command lines

## Testability

### Core Module Design
All core modules are pure Python with optional subprocess delegates:
- Core logic (parsing, recommendations) has no dependencies
- Subprocess calls are hidden behind manager classes with clear interfaces
- Tests inject mocked outputs and verify parsing independently

### Test Coverage
- `tests/test_display.py`: kscreen-doctor output parsing with real sample strings
- `tests/test_sunshine.py`: config file parsing with real Sunshine config examples
- `tests/test_net.py`: nmcli output parsing with real output examples
- `tests/test_connection.py`: connection detection and nmcli device parsing

### Running Tests
```bash
python -m pytest tests/ -q
```

No PySide6 required; tests import only core modules.

## UI Layer (Qt Quick)

### `app/main.qml`
Touch-friendly interface with 44px minimum control height.

Cards:
1. **Connection Picker:** ComboBox for USB-C NCM, Ethernet, Hotspot, Existing Network
2. **Display Mode:** Radio buttons for Extended, Virtual Only, Mirror
3. **Sunshine Status:** Status indicator, Start/Stop/Restart buttons
4. **Activity Log:** Scrollable text display for operation feedback

Theme: Dark (matches KDE Plasma default), keyboard-navigable.

## Entry Point

### `app/main.py`
- Imports PySide6 only at runtime (not at module level)
- Loads QML engine with main.qml
- Bridges core modules to UI via Python-QML bindings (TODO)

## Deployment

### System Files (not installed by scaffold)
- `packaging/display-priv` → `/usr/local/lib/ipad-bridge/display-priv` (root-owned, 0755)
- `/etc/sudoers.d/ipad-bridge-display` → the connector rules
- `app/main.qml` + core modules → `/usr/lib/ipad-bridge/`
- Desktop file → `/usr/share/applications/`

## Decisions Binding This Design

- **D1:** Python 3 + PySide6 for native integration with KDE Plasma
- **D2:** Unprivileged app + one narrow privileged helper
- **D3:** Virtual output presence = live stream (not logs or sockets)
- **D4:** Virtual output at scale 1.0 to match Sunshine absolute coordinates
- **D5:** Reference projects studied for protocols, re-implemented locally
