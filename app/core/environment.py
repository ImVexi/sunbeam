"""Environment probing and system capability detection.

Detects hardware capabilities, desktop environment, tools, and GPU support
at install time and startup. All probes are non-blocking and wrapped with
fallbacks to never abort on a missing tool or failure.

Pure Python, no Qt, no side effects at import time.
"""

import json
import os
import re
import shutil
from dataclasses import dataclass, asdict, field
from pathlib import Path
from typing import Callable, Optional


@dataclass
class ToolStatus:
    """Status of a system tool or capability."""
    name: str
    path: Optional[str] = None  # Full path if available
    version: Optional[str] = None  # Version string if detected
    available: bool = False
    required_for: list[str] = field(default_factory=list)  # Features that need this tool
    reason: str = ""  # Why unavailable or notes


@dataclass
class GPUInfo:
    """GPU capabilities and driver info."""
    vendor: str = "UNAVAILABLE"  # nvidia, amd, intel, qualcomm, etc.
    driver: str = "UNAVAILABLE"
    vaapi_h264: bool = False
    vaapi_hevc: bool = False
    vaapi_av1: bool = False
    reason: str = "No GPU detected"  # Why VAAPI is unavailable


@dataclass
class DisplayOutputInfo:
    """Information about a single display output."""
    name: str
    enabled: bool
    primary: bool
    connected: bool = False
    width: int = 0
    height: int = 0


@dataclass
class WiFiInterfaceInfo:
    """WiFi interface and capability detection."""
    name: str
    driver: str
    bands: list[str]  # ["2.4 GHz", "5 GHz", "6 GHz"]
    ap_supported: bool = False  # Can create AP


@dataclass
class EnvironmentReport:
    """Full environment probe result."""
    session_type: str  # "wayland", "x11", "unknown"
    desktop: str  # "KDE Plasma 6.8.3", "GNOME 45", "unknown"
    distro: str  # "CachyOS", "Fedora", etc.
    kernel: str  # "6.12.1-arch1-1"
    tools: dict[str, ToolStatus] = field(default_factory=dict)
    wifi_interfaces: list[WiFiInterfaceInfo] = field(default_factory=list)
    gpu: GPUInfo = field(default_factory=GPUInfo)
    display_outputs: list[DisplayOutputInfo] = field(default_factory=list)
    display_output_count: int = 0
    warnings: list[str] = field(default_factory=list)


def probe_environment(runner: Optional[Callable] = None, read_path: Optional[Callable] = None) -> EnvironmentReport:
    """
    Probe the environment for capabilities, tools, and hardware.
    
    Every probe is wrapped so one failure never aborts the rest.
    
    Args:
        runner: Optional callable(cmd: list[str]) -> str to inject command runner for testing.
                If not provided, uses subprocess.run.
        read_path: Optional callable(path: str) -> str to inject file reader for testing.
                If not provided, uses Path.read_text.
    
    Returns:
        EnvironmentReport with all detected capabilities and tools.
    """
    if runner is None:
        runner = _default_runner
    if read_path is None:
        read_path = _default_read_path
    
    report = EnvironmentReport(
        session_type="unknown",
        desktop="unknown",
        distro="unknown",
        kernel="unknown",
    )
    
    # Session type (wayland/x11)
    try:
        session_type = _detect_session_type()
        report.session_type = session_type
    except Exception:
        pass
    
    # Desktop environment
    try:
        desktop = _detect_desktop_environment(runner)
        report.desktop = desktop
    except Exception:
        pass
    
    # Distro
    try:
        distro = _detect_distro(read_path)
        report.distro = distro
    except Exception:
        pass
    
    # Kernel
    try:
        kernel = _detect_kernel(read_path)
        report.kernel = kernel
    except Exception:
        pass
    
    # Tools
    tools_to_check = [
        ("kscreen-doctor", ["streaming", "display"]),
        ("nmcli", ["streaming", "display", "hotspot", "telemetry"]),
        ("iw", ["streaming", "display", "hotspot", "telemetry"]),
        ("ethtool", ["telemetry"]),
        ("wl-copy", ["clipboard"]),
        ("sunshine", ["streaming"]),
        ("vainfo", ["streaming"]),
        ("ydotool", ["streaming"]),
        ("pactl", ["telemetry"]),
    ]
    
    for tool_name, features in tools_to_check:
        try:
            status = _check_tool(tool_name, runner)
            status.required_for = features
            report.tools[tool_name] = status
        except Exception:
            report.tools[tool_name] = ToolStatus(
                name=tool_name,
                available=False,
                required_for=features,
                reason="Probe failed"
            )
    
    # WiFi interfaces
    try:
        wifi_ifaces = _detect_wifi_interfaces(runner, read_path)
        report.wifi_interfaces = wifi_ifaces
    except Exception:
        pass
    
    # GPU
    try:
        gpu_info = _detect_gpu(runner, read_path)
        report.gpu = gpu_info
    except Exception:
        pass
    
    # Display outputs
    try:
        outputs = _detect_display_outputs(runner)
        report.display_outputs = outputs
        report.display_output_count = len(outputs)
    except Exception:
        pass

    # Warnings the UI can act on: a missing tool names the feature it breaks and the
    # command that installs it, instead of leaving the user with a raw exception later.
    report.warnings = build_warnings(report)

    return report


# Package names differ per distro family; an unknown distro falls back to the Debian
# package name so the hint still names something installable.
FEATURE_LABELS = {
    "streaming": "streaming",
    "display": "display control",
    "hotspot": "the hotspot",
    "clipboard": "clipboard sync",
    "telemetry": "telemetry",
}

TOOL_PACKAGES = {
    "sunshine": {"arch": "sunshine", "debian": "sunshine", "fedora": "sunshine"},
    "kscreen-doctor": {"arch": "kscreen", "debian": "kscreen", "fedora": "kscreen"},
    "nmcli": {"arch": "networkmanager", "debian": "network-manager", "fedora": "NetworkManager"},
    "iw": {"arch": "iw", "debian": "iw", "fedora": "iw"},
    "ethtool": {"arch": "ethtool", "debian": "ethtool", "fedora": "ethtool"},
    "wl-copy": {"arch": "wl-clipboard", "debian": "wl-clipboard", "fedora": "wl-clipboard"},
    "vainfo": {"arch": "libva-utils", "debian": "vainfo", "fedora": "libva-utils"},
    "ydotool": {"arch": "ydotool", "debian": "ydotool", "fedora": "ydotool"},
    "pactl": {"arch": "libpulse", "debian": "pulseaudio-utils", "fedora": "pulseaudio-utils"},
}

INSTALL_COMMANDS = {
    "arch": "sudo pacman -S",
    "debian": "sudo apt install",
    "fedora": "sudo dnf install",
}


def _distro_family(distro: str) -> str:
    name = (distro or "").lower()
    if any(token in name for token in ("arch", "cachy", "manjaro", "endeavour", "garuda")):
        return "arch"
    if any(token in name for token in ("debian", "ubuntu", "mint", "pop!_os", "pop os", "kali")):
        return "debian"
    if any(token in name for token in ("fedora", "rhel", "centos", "nobara", "rocky")):
        return "fedora"
    return "unknown"


def install_hint(tool: str, distro: str) -> str:
    """The command that installs ``tool`` on ``distro``."""
    family = _distro_family(distro)
    packages = TOOL_PACKAGES.get(tool, {})
    package = packages.get(family) or packages.get("debian") or tool
    command = INSTALL_COMMANDS.get(family)
    if command is None:
        return f"install the '{package}' package with your package manager"
    return f"{command} {package}"


def build_warnings(report: EnvironmentReport) -> list[str]:
    """Actionable messages for anything that will stop a feature from working.

    Missing tools are grouped by tool (one package often serves several features) and
    only reported when the probe actually looked for them, so a partial report does not
    invent failures.
    """
    warnings: list[str] = []
    features_for: dict[str, list[str]] = {}
    for feature in ("streaming", "display", "hotspot", "clipboard", "telemetry"):
        for tool in required_tools_for(feature):
            status = report.tools.get(tool)
            if status is None or status.available:
                continue
            features_for.setdefault(tool, []).append(FEATURE_LABELS.get(feature, feature))

    for tool, features in features_for.items():
        if len(features) == 1:
            need = features[0]
        else:
            need = ", ".join(features[:-1]) + " and " + features[-1]
        warnings.append(
            f"{tool} is required for {need} but was not found. "
            f"Install it with: {install_hint(tool, report.distro)}"
        )

    if report.session_type == "x11":
        warnings.append(
            "This is an X11 session; virtual displays and display switching need Wayland. "
            "Log out and choose a Wayland session (for example Plasma Wayland), then re-check."
        )

    kscreen = report.tools.get("kscreen-doctor")
    if report.display_output_count == 0 and kscreen is not None and kscreen.available:
        warnings.append(
            "No display outputs were detected. Check that the monitor is connected and that "
            "kscreen-doctor -o lists it, then re-check."
        )

    return warnings


def required_tools_for(feature: str) -> list[str]:
    """
    Get the required tools for a given feature.
    
    Args:
        feature: "streaming", "display", "hotspot", "clipboard", "telemetry"
    
    Returns:
        List of tool names required for the feature.
    """
    feature_map = {
        "streaming": ["kscreen-doctor", "nmcli", "iw", "sunshine", "vainfo"],
        "display": ["kscreen-doctor", "nmcli"],
        "hotspot": ["nmcli", "iw"],
        "clipboard": ["wl-copy"],
        "telemetry": ["nmcli", "iw", "pactl"],
    }
    return feature_map.get(feature, [])


def render_text_report(report: EnvironmentReport) -> str:
    """
    Render a human-readable text report of the environment.
    
    Suitable for an installer UI or terminal output.
    """
    lines = []
    lines.append("=" * 60)
    lines.append("Sunbeam Environment Report")
    lines.append("=" * 60)
    lines.append("")
    
    # System info
    lines.append("System Information:")
    lines.append(f"  Session: {report.session_type}")
    lines.append(f"  Desktop: {report.desktop}")
    lines.append(f"  Distro: {report.distro}")
    lines.append(f"  Kernel: {report.kernel}")
    lines.append("")
    
    # Display
    lines.append(f"Display: {report.display_output_count} output(s)")
    for output in report.display_outputs:
        status = "enabled" if output.enabled else "disabled"
        primary = " (primary)" if output.primary else ""
        lines.append(f"  - {output.name}: {status}{primary}")
    lines.append("")
    
    # GPU
    lines.append("GPU:")
    lines.append(f"  Vendor: {report.gpu.vendor}")
    lines.append(f"  Driver: {report.gpu.driver}")
    if report.gpu.vaapi_h264 or report.gpu.vaapi_hevc or report.gpu.vaapi_av1:
        codecs = []
        if report.gpu.vaapi_h264:
            codecs.append("H.264")
        if report.gpu.vaapi_hevc:
            codecs.append("HEVC")
        if report.gpu.vaapi_av1:
            codecs.append("AV1")
        lines.append(f"  VAAPI: {', '.join(codecs)}")
    else:
        lines.append(f"  VAAPI: Unavailable ({report.gpu.reason})")
    lines.append("")
    
    # WiFi
    if report.wifi_interfaces:
        lines.append(f"WiFi Interfaces: {len(report.wifi_interfaces)}")
        for iface in report.wifi_interfaces:
            bands = ", ".join(iface.bands) if iface.bands else "unknown"
            ap = " [AP]" if iface.ap_supported else ""
            lines.append(f"  - {iface.name}: {iface.driver}, {bands}{ap}")
    else:
        lines.append("WiFi: No interfaces detected")
    lines.append("")
    
    # Tools
    lines.append("Required Tools:")
    essential_tools = ["kscreen-doctor", "nmcli", "iw", "sunshine"]
    for tool_name in essential_tools:
        status = report.tools.get(tool_name)
        if status:
            icon = "✓" if status.available else "✗"
            version = f" v{status.version}" if status.version else ""
            lines.append(f"  {icon} {tool_name}{version}")
            if not status.available and status.reason:
                lines.append(f"      {status.reason}")
        else:
            lines.append(f"  ✗ {tool_name}")
    
    lines.append("")
    lines.append("Optional Tools:")
    optional_tools = ["vainfo", "wl-copy", "ydotool", "pactl", "ethtool"]
    for tool_name in optional_tools:
        status = report.tools.get(tool_name)
        if status:
            icon = "✓" if status.available else "○"
            version = f" v{status.version}" if status.version else ""
            lines.append(f"  {icon} {tool_name}{version}")
    lines.append("")
    
    # Warnings
    if report.warnings:
        lines.append("Warnings:")
        for warning in report.warnings:
            lines.append(f"  ⚠ {warning}")
        lines.append("")
    
    lines.append("=" * 60)
    return "\n".join(lines)


def to_json(report: EnvironmentReport) -> str:
    """Convert report to JSON string for caching."""
    # Convert dataclasses to dicts recursively
    def to_dict(obj):
        if hasattr(obj, '__dataclass_fields__'):
            d = {}
            for field_name in obj.__dataclass_fields__:
                value = getattr(obj, field_name)
                d[field_name] = to_dict(value)
            return d
        elif isinstance(obj, list):
            return [to_dict(item) for item in obj]
        elif isinstance(obj, dict):
            return {k: to_dict(v) for k, v in obj.items()}
        else:
            return obj
    
    return json.dumps(to_dict(report), indent=2)


def from_json(json_str: str) -> EnvironmentReport:
    """Deserialize a report from JSON."""
    data = json.loads(json_str)
    
    # Reconstruct nested dataclasses
    tools = {}
    for name, tool_data in data.get("tools", {}).items():
        tools[name] = ToolStatus(**tool_data)
    
    wifi_ifaces = [
        WiFiInterfaceInfo(**iface_data)
        for iface_data in data.get("wifi_interfaces", [])
    ]
    
    gpu_data = data.get("gpu", {})
    gpu = GPUInfo(**gpu_data)
    
    outputs = [
        DisplayOutputInfo(**out_data)
        for out_data in data.get("display_outputs", [])
    ]
    
    report = EnvironmentReport(
        session_type=data.get("session_type", "unknown"),
        desktop=data.get("desktop", "unknown"),
        distro=data.get("distro", "unknown"),
        kernel=data.get("kernel", "unknown"),
        tools=tools,
        wifi_interfaces=wifi_ifaces,
        gpu=gpu,
        display_outputs=outputs,
        display_output_count=data.get("display_output_count", 0),
        warnings=data.get("warnings", []),
    )
    # Cache entries written before warnings existed carried an empty list forever (the
    # cache outlives an app update). Rebuild them from the tools in the cached report.
    if not report.warnings and report.tools:
        report.warnings = build_warnings(report)
    return report


def should_reprobe(cached: Optional[EnvironmentReport], current_key_facts: dict) -> bool:
    """
    Check if cached environment report is still valid.
    
    Invalidated by:
    - wifi interface set change
    - regulatory country change (if detected)
    - session type change
    
    Args:
        cached: The cached report (None if no cache)
        current_key_facts: Dict with current_session_type, current_wifi_set
    
    Returns:
        True if should reprobe, False if cache is valid.
    """
    if cached is None:
        return True
    
    # Check session type change
    if cached.session_type != current_key_facts.get("session_type"):
        return True
    
    # Check WiFi interface set change
    cached_wifi_names = {iface.name for iface in cached.wifi_interfaces}
    current_wifi_names = set(current_key_facts.get("wifi_names", []))
    if cached_wifi_names != current_wifi_names:
        return True
    
    return False


def get_cache_path() -> Path:
    """Get the cache file path for environment data."""
    cache_dir = Path.home() / ".cache" / "sunbeam"
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir / "environment.json"


def cache_environment(report: EnvironmentReport, ttl_seconds: int = 300) -> None:
    """
    Cache the environment report with metadata.
    
    Args:
        report: The environment report to cache
        ttl_seconds: Time-to-live in seconds (default 300s = 5 minutes)
    """
    import time
    cache_path = get_cache_path()
    
    cache_data = {
        "timestamp": time.time(),
        "ttl": ttl_seconds,
        "report": json.loads(to_json(report)),
    }
    
    try:
        cache_path.write_text(json.dumps(cache_data, indent=2))
    except Exception:
        pass  # Silently fail on cache write


def load_cached_environment() -> tuple[Optional[EnvironmentReport], bool]:
    """
    Load cached environment report if valid and not expired.
    
    Returns:
        Tuple of (report or None, is_expired)
    """
    import time
    cache_path = get_cache_path()
    
    if not cache_path.exists():
        return None, False
    
    try:
        cache_data = json.loads(cache_path.read_text())
        timestamp = cache_data.get("timestamp", 0)
        ttl = cache_data.get("ttl", 300)
        
        is_expired = (time.time() - timestamp) > ttl
        
        report_data = cache_data.get("report")
        if report_data:
            report = from_json(json.dumps(report_data))
            return report, is_expired
    except Exception:
        pass
    
    return None, False


# ============================================================================
# Private helper functions
# ============================================================================

def _child_env() -> dict:
    """Environment for external Qt tools.

    The app may run headless with QT_QPA_PLATFORM=offscreen; exporting that to kscreen-doctor
    makes it talk to the offscreen platform instead of the real compositor and report zero
    outputs. Remove the override for children only.
    """
    import os as _os

    env = dict(_os.environ)
    env.pop("QT_QPA_PLATFORM", None)
    return env


def _env_for(cmd: list[str]) -> dict:
    """Child environment for cmd; kscreen-doctor additionally gets the C locale."""
    env = _child_env()
    if cmd and os.path.basename(str(cmd[0])) == "kscreen-doctor":
        from app.core.kscreen import doctor_env

        env = doctor_env(env)
    return env


def _default_runner(cmd: list[str]) -> str:
    """Default runner using subprocess."""
    import subprocess
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
            env=_env_for(cmd),
        )
        # Some tools (vainfo, kscreen-doctor) print useful output and still exit non-zero
        # when they cannot open a display. Discarding that output loses real capability data.
        return result.stdout or result.stderr or ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _default_read_path(path: str) -> str:
    """Default path reader using Path.read_text."""
    try:
        return Path(path).read_text()
    except (OSError, ValueError):
        return ""


def _detect_session_type() -> str:
    """Detect Wayland vs X11.

    Environment variables are authoritative when present. Over a bare SSH connection they are
    usually absent, so the runtime directory is checked for a wayland socket before giving up:
    a Wayland compositor always leaves one under /run/user/<uid>/.
    """
    session_type = os.environ.get("XDG_SESSION_TYPE", "").lower()
    if session_type in ("wayland", "x11"):
        return session_type

    if os.environ.get("WAYLAND_DISPLAY"):
        return "wayland"

    runtime_dir = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    try:
        entries = os.listdir(runtime_dir)
    except OSError:
        entries = []
    if any(name.startswith("wayland-") for name in entries):
        return "wayland"

    if os.environ.get("DISPLAY"):
        return "x11"
    return "unknown"


def _detect_desktop_environment(runner: Callable) -> str:
    """Detect desktop environment and version."""
    # Try plasmashell for KDE Plasma
    output = runner(["plasmashell", "--version"])
    if output:
        # Parse "plasmashell 6.8.3" or similar
        match = re.search(r"plasmashell\s+([\d.]+)", output)
        if match:
            return f"KDE Plasma {match.group(1)}"
    
    # Check DESKTOP_SESSION
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").lower()
    if "gnome" in desktop:
        return "GNOME"
    elif "kde" in desktop or "plasma" in desktop:
        return "KDE Plasma"
    elif "sway" in desktop:
        return "Sway"
    
    return "unknown"


def _detect_distro(read_path: Callable) -> str:
    """Detect Linux distribution from /etc/os-release."""
    os_release = read_path("/etc/os-release")
    if not os_release:
        return "unknown"
    
    for line in os_release.split("\n"):
        if line.startswith("NAME="):
            name = line.split("=", 1)[1].strip().strip('"')
            return name
    
    return "unknown"


def _detect_kernel(read_path: Callable) -> str:
    """Detect kernel version from /proc/version."""
    version = read_path("/proc/version")
    if version:
        # Extract kernel version like "6.12.1-arch1-1"
        match = re.search(r"Linux version ([\d.\-\w]+)", version)
        if match:
            return match.group(1)
    
    return "unknown"


def _check_tool(tool_name: str, runner: Callable) -> ToolStatus:
    """Check if a tool is available and get its version."""
    # Try which first
    path = shutil.which(tool_name)
    if not path:
        return ToolStatus(
            name=tool_name,
            available=False,
            reason=f"Not found in PATH"
        )
    
    # Try to get version
    version = None
    # Only ask for a version. `--help` output contains numbers that are not versions
    # (kscreen-doctor once reported a resolution as "1920.1080.75000").
    for args in (["--version"], ["-v"]):
        try:
            output = runner([tool_name] + args)
        except Exception:
            continue
        if not output:
            continue
        for line in output.splitlines():
            if "version" not in line.lower():
                continue
            if tool_name == "sunshine":
                # `sunshine --version` dumps the config; only accept an explicit version phrase.
                match = re.search(r"Sunshine version[: ]+v?(\d+\.\d+(?:\.\d+)?)", line, re.I)
                if not match:
                    continue
            else:
                match = re.search(r"v?(\d+\.\d+(?:\.\d+)?)", line)
            if match:
                version = match.group(1)
                break
        if version:
            break
    
    return ToolStatus(
        name=tool_name,
        path=path,
        version=version,
        available=True,
        reason=""
    )


def _detect_wifi_interfaces(runner: Callable, read_path: Callable) -> list[WiFiInterfaceInfo]:
    """Detect WiFi interfaces and their capabilities from real `iw` output.

    Bands come from the `Band N:` markers in `iw list` (1 = 2.4 GHz, 2 = 5 GHz, 4 = 6 GHz,
    3 = 60 GHz). Nothing is assumed: an adapter that does not advertise a band does not get it.
    """
    interfaces = []

    try:
        dev_output = runner(["iw", "dev"]) or ""
        list_output = runner(["iw", "list"]) or ""

        band_markers = {
            "Band 1:": "2.4 GHz",
            "Band 2:": "5 GHz",
            "Band 4:": "6 GHz",
            "Band 3:": "60 GHz",
        }
        advertised = []
        for marker, label in band_markers.items():
            if re.search(rf"^\s*{re.escape(marker)}", list_output, re.MULTILINE):
                advertised.append(label)

        ap_in_combinations = bool(re.search(r"#\{\s*AP\s*\}", list_output))

        current_iface = None
        current_type = ""
        for raw in dev_output.splitlines():
            line = raw.strip()
            if line.startswith("Interface"):
                current_iface = line.split()[-1]
                current_type = ""
            elif line.startswith("type") and current_iface:
                current_type = line.split()[-1]
                if current_type not in ("managed", "AP", "ap"):
                    continue

                driver = "unknown"
                # The driver link lives on the device, not on the netdev, for PCIe radios.
                for candidate in (
                    f"/sys/class/net/{current_iface}/device/driver",
                    f"/sys/class/net/{current_iface}/driver",
                ):
                    try:
                        link = os.readlink(candidate)
                    except OSError:
                        continue
                    driver = os.path.basename(link.rstrip("/")) or "unknown"
                    break

                interfaces.append(
                    WiFiInterfaceInfo(
                        name=current_iface,
                        driver=driver,
                        bands=list(advertised),
                        ap_supported=ap_in_combinations or current_type in ("AP", "ap"),
                    )
                )
    except Exception:
        pass

    return interfaces


def _detect_gpu(runner: Callable, read_path: Callable) -> GPUInfo:
    """Detect GPU and VAAPI support."""
    # Try vainfo first (most reliable for VAAPI)
    vainfo_output = runner(["vainfo"])
    if vainfo_output:
        return _parse_vainfo_output(vainfo_output)
    
    # Try lspci to identify GPU vendor
    lspci_output = runner(["lspci", "-k"])
    if "NVIDIA" in lspci_output:
        return GPUInfo(
            vendor="nvidia",
            driver="unknown",
            reason="NVIDIA GPU detected but vainfo not available"
        )
    elif "AMD" in lspci_output or "Advanced Micro Devices" in lspci_output:
        return GPUInfo(
            vendor="amd",
            driver="unknown",
            reason="AMD GPU detected but vainfo not available"
        )
    elif "Intel" in lspci_output:
        return GPUInfo(
            vendor="intel",
            driver="unknown",
            reason="Intel GPU detected but vainfo not available"
        )
    
    return GPUInfo(reason="Unable to detect GPU")


def _parse_vainfo_output(output: str) -> GPUInfo:
    """Parse real `vainfo` output.

    Profiles are named VAProfileH264Main / VAProfileHEVCMain / VAProfileAV1Profile0, and the
    vendor is stated in the driver line ("Intel iHD driver", "Mesa AMD", "NVIDIA"). Matching
    "H264_Main" or LIBVA_DRIVER_NAME only ever worked on hand-written samples.
    """
    gpu = GPUInfo()
    if not output:
        gpu.reason = "vainfo produced no output"
        return gpu

    lowered = output.lower()
    driver_match = re.search(r"Driver version:\s*(.+)", output)
    if driver_match:
        gpu.driver = driver_match.group(1).strip()

    haystack = f"{gpu.driver} {lowered}"
    if "intel" in haystack or "iHD".lower() in haystack:
        gpu.vendor = "intel"
    elif "amd" in haystack or "radeon" in haystack or "mesa" in haystack:
        gpu.vendor = "amd"
    elif "nvidia" in haystack or "nouveau" in haystack:
        gpu.vendor = "nvidia"

    # Only count encode entrypoints; decode-only support cannot drive Sunshine.
    entry_lines = [ln for ln in output.splitlines() if "VAProfile" in ln]
    encode_lines = [ln for ln in entry_lines if "EncSlice" in ln or "EncAV1" in ln or "EncEntrypoint" in ln]
    joined_encode = "\n".join(encode_lines)

    gpu.vaapi_h264 = "VAProfileH264" in joined_encode
    gpu.vaapi_hevc = "VAProfileHEVC" in joined_encode
    gpu.vaapi_av1 = "VAProfileAV1" in joined_encode

    if gpu.vendor == "UNAVAILABLE" or (not driver_match and not encode_lines):
        gpu.reason = "vainfo output did not identify an encoder"
    return gpu

def _detect_display_outputs(runner: Callable) -> list[DisplayOutputInfo]:
    """Detect display outputs using the repo's proven KScreen parser.

    A second, hand-rolled parser lived here and reported zero outputs on a machine with three;
    app/core/kscreen.py is tested against real `kscreen-doctor -o` output, so reuse it.
    """
    outputs: list[DisplayOutputInfo] = []
    try:
        from app.core.display import DisplayManager

        manager = DisplayManager(command_runner=_run_for_parser)
        parsed = manager.list_outputs()
        if not parsed and runner is not _default_runner:
            parsed = DisplayManager().list_outputs()
        for out in parsed:
            outputs.append(
                DisplayOutputInfo(
                    name=out.name,
                    enabled=bool(out.enabled),
                    connected=bool(getattr(out, "connected", out.enabled)),
                    primary=bool(getattr(out, "priority", 0) == 1),
                    width=getattr(out, "width", 0),
                    height=getattr(out, "height", 0),
                )
            )
    except Exception:
        pass
    return outputs


def _run_for_parser(argv, **kwargs):
    """Run a command for the core parsers, returning a CompletedProcess-like object."""
    import subprocess

    class Result:
        def __init__(self, stdout: str):
            self.stdout = stdout
            self.stderr = ""
            self.returncode = 0

    try:
        completed = subprocess.run(
            argv, capture_output=True, text=True, timeout=5, check=False, env=_env_for(list(argv))
        )
        return Result(completed.stdout or completed.stderr or "")
    except (OSError, subprocess.SubprocessError):
        return Result("")
