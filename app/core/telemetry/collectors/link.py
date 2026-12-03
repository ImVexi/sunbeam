"""Link quality metrics: WiFi signal, channel, bitrate; wired speed."""

import re
from typing import List, Optional, Callable
from ..metrics import Metric, MetricStatus


def parse_iw_link(output: str, interface: str) -> dict:
    """
    Parse `iw dev <interface> link` output.
    
    Returns:
        Dict with 'connected', 'ssid', 'signal_dbm', 'bssid'
    """
    result = {
        "connected": False,
        "ssid": None,
        "signal_dbm": None,
        "bssid": None,
    }
    
    if "Not connected" in output:
        return result
    
    result["connected"] = True
    
    # Parse SSID
    ssid_match = re.search(r"SSID:\s+(.+)", output)
    if ssid_match:
        result["ssid"] = ssid_match.group(1).strip()
    
    # Parse signal strength
    signal_match = re.search(r"signal:\s+(-\d+)\s+dBm", output)
    if signal_match:
        result["signal_dbm"] = int(signal_match.group(1))
    
    # Parse BSSID (AP MAC address)
    bssid_match = re.search(r"Connected to\s+([0-9a-fA-F:]{17})", output)
    if bssid_match:
        result["bssid"] = bssid_match.group(1)
    
    return result


def parse_iw_station_dump(output: str) -> dict:
    """
    Parse `iw dev <interface> station dump` output.
    
    Returns:
        Dict with 'signal_dbm', 'noise_dbm', 'tx_bitrate_mbps', 'rx_bitrate_mbps', 'retries'
    """
    result = {
        "signal_dbm": None,
        "noise_dbm": None,
        "tx_bitrate_mbps": None,
        "rx_bitrate_mbps": None,
        "retries": None,
    }
    
    # Parse signal (can be "signal: -45 dBm" or "signal: -45 [-45] dBm")
    signal_match = re.search(r"signal:\s+(-\d+)(?:\s+\[-?\d+\])?\s+dBm", output)
    if signal_match:
        result["signal_dbm"] = int(signal_match.group(1))
    
    # Parse noise (can be "noise: -85 [-85] dBm" or "noise: -85 dBm")
    noise_match = re.search(r"noise:\s+(-\d+)(?:\s+\[-?\d+\])?\s+dBm", output)
    if noise_match:
        result["noise_dbm"] = int(noise_match.group(1))
    
    # Parse TX bitrate
    tx_match = re.search(r"tx\s+bitrate:\s+([\d.]+)\s+(\S+/s)", output, re.IGNORECASE)
    if tx_match:
        rate_val = float(tx_match.group(1))
        rate_unit = tx_match.group(2)
        # Convert to Mbps
        if "Mbit" in rate_unit:
            result["tx_bitrate_mbps"] = rate_val
        elif "Gbit" in rate_unit:
            result["tx_bitrate_mbps"] = rate_val * 1000
        elif "Kbit" in rate_unit:
            result["tx_bitrate_mbps"] = rate_val / 1000
    
    # Parse RX bitrate
    rx_match = re.search(r"rx\s+bitrate:\s+([\d.]+)\s+(\S+/s)", output, re.IGNORECASE)
    if rx_match:
        rate_val = float(rx_match.group(1))
        rate_unit = rx_match.group(2)
        # Convert to Mbps
        if "Mbit" in rate_unit:
            result["rx_bitrate_mbps"] = rate_val
        elif "Gbit" in rate_unit:
            result["rx_bitrate_mbps"] = rate_val * 1000
        elif "Kbit" in rate_unit:
            result["rx_bitrate_mbps"] = rate_val / 1000
    
    # Parse retries (cumulative, avoid matching "tx retries")
    retries_match = re.search(r"(?<!tx\s)retries:\s+(\d+)", output)
    if retries_match:
        result["retries"] = int(retries_match.group(1))
    
    return result


def parse_iw_info(output: str) -> dict:
    """
    Parse `iw dev info` output for band, channel, width.
    
    Returns:
        Dict with 'band', 'channel', 'width'
    """
    result = {
        "band": None,
        "channel": None,
        "width": None,
    }
    
    # Parse channel and band
    channel_match = re.search(r"channel (\d+) \((\d+) MHz\)(, width: (\d+) MHz)?", output)
    if channel_match:
        result["channel"] = int(channel_match.group(1))
        freq_mhz = int(channel_match.group(2))
        
        # Determine band from frequency
        if 2400 <= freq_mhz <= 2500:
            result["band"] = "2.4 GHz"
        elif 5000 <= freq_mhz <= 6000:
            result["band"] = "5 GHz"
        elif 6000 <= freq_mhz <= 7000:
            result["band"] = "6 GHz"
        
        if channel_match.group(4):
            result["width"] = int(channel_match.group(4))
    
    return result


def parse_ethtool_speed(output: str) -> Optional[int]:
    """
    Parse ethtool output to extract link speed in Mbps.
    
    Returns:
        Speed in Mbps, or None if not found
    """
    # Look for "Speed: XXX Mb/s" or "Speed: XXXMb/s"
    speed_match = re.search(r"Speed:\s+(\d+)\s*Mb/s", output)
    if speed_match:
        return int(speed_match.group(1))
    
    return None


def read_sysfs_wired_speed(read_path: Callable[[str], Optional[str]], interface: str) -> Optional[int]:
    """
    Read wired link speed from sysfs.
    
    Args:
        read_path: Callable(path: str) -> str | None to read a file or return None
        interface: Interface name (e.g., "eth0")
    
    Returns:
        Speed in Mbps, or None if unavailable
    """
    # Try ethtool speed in sysfs (if available)
    speed_path = f"/sys/class/net/{interface}/speed"
    speed_str = read_path(speed_path)
    if speed_str:
        try:
            return int(speed_str.strip())
        except (ValueError, TypeError):
            pass
    
    return None


class LinkCollector:
    """Collect WiFi and wired link metrics."""
    
    def __init__(
        self,
        interface: str = "wlan0",
        iw_bin: str = "iw",
        ethtool_bin: str = "ethtool",
        command_runner: Optional[Callable] = None,
        read_path: Optional[Callable[[str], Optional[str]]] = None,
        wireless_check: Optional[Callable[[str], bool]] = None,
    ):
        """
        Initialize link collector.
        
        Args:
            interface: Interface to monitor (e.g., "wlan0", "eth0")
            iw_bin: Path to iw executable
            ethtool_bin: Path to ethtool executable
            command_runner: Callable(argv: List[str]) -> CompletedProcess, or None for subprocess.run
            read_path: Callable(path: str) -> str | None, or None to use real filesystem
            wireless_check: Callable(interface: str) -> bool, or None to probe sysfs
        """
        self.interface = interface
        self.iw_bin = iw_bin
        self.ethtool_bin = ethtool_bin
        self.command_runner = command_runner
        self.read_path = read_path or self._default_read_path
        self.wireless_check = wireless_check or self._default_wireless_check

    @staticmethod
    def _default_wireless_check(interface: str) -> bool:
        """sysfs exposes /sys/class/net/<if>/wireless as a directory for radios."""
        import os

        return os.path.exists(f"/sys/class/net/{interface}/wireless")
    
    @staticmethod
    def _default_read_path(path: str) -> Optional[str]:
        """Default path reader: read from filesystem."""
        try:
            with open(path, "r") as f:
                return f.read()
        except (FileNotFoundError, IOError, OSError):
            return None
    
    def collect(self) -> List[Metric]:
        """
        Collect link metrics for the configured interface.
        
        Returns:
            List of Metric objects
        """
        metrics = []

        # Determine if WiFi or wired
        iw_link = self._run_iw_link()
        is_wifi = iw_link.get("connected") if iw_link else False

        if is_wifi:
            metrics.extend(self._collect_wifi_metrics(iw_link))
            return metrics

        # In AP mode the interface is the hotspot, so `iw link` reports no station of
        # its own. The client's signal is still readable from its station entry.
        station = self._run_iw_station_dump()
        if station and station.get("signal_dbm") is not None:
            metrics.extend(self._collect_wifi_metrics({**station, "connected": True}))
            metrics.append(Metric(
                name="wifi_source",
                value="hotspot access point client",
                status=MetricStatus.OK,
            ))
            return metrics

        # A wireless interface that is neither associated nor serving clients has no
        # link metrics. Say so rather than reporting wired speed for a radio.
        if self._is_wireless():
            metrics.append(Metric(
                name="wifi_signal_dbm",
                value=None,
                unit="dBm",
                status=MetricStatus.UNAVAILABLE,
                reason="interface is not associated and has no connected stations",
            ))
            return metrics

        metrics.extend(self._collect_wired_metrics())
        return metrics

    def _is_wireless(self) -> bool:
        """True if the interface is a wireless one.

        /sys/class/net/<if>/wireless is a directory, not a readable file, so this must be
        an existence check rather than a contents read.
        """
        return self.wireless_check(self.interface)
    
    def _run_iw_link(self) -> Optional[dict]:
        """Run `iw dev <interface> link` and parse."""
        if not self.command_runner:
            return None
        
        try:
            import subprocess
            result = self.command_runner(
                [self.iw_bin, "dev", self.interface, "link"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if result.returncode == 0:
                return parse_iw_link(result.stdout, self.interface)
        except Exception:
            pass
        
        return None
    
    def _run_iw_station_dump(self) -> Optional[dict]:
        """Run `iw dev <interface> station dump` and parse."""
        if not self.command_runner:
            return None
        
        try:
            import subprocess
            result = self.command_runner(
                [self.iw_bin, "dev", self.interface, "station", "dump"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if result.returncode == 0:
                return parse_iw_station_dump(result.stdout)
        except Exception:
            pass
        
        return None
    
    def _run_iw_info(self) -> Optional[dict]:
        """Run `iw dev info` and parse."""
        if not self.command_runner:
            return None
        
        try:
            import subprocess
            result = self.command_runner(
                [self.iw_bin, "dev", self.interface, "info"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if result.returncode == 0:
                return parse_iw_info(result.stdout)
        except Exception:
            pass
        
        return None
    
    def _run_ethtool(self) -> Optional[dict]:
        """Run `ethtool <interface>` and parse speed."""
        if not self.command_runner:
            return None
        
        try:
            import subprocess
            result = self.command_runner(
                [self.ethtool_bin, self.interface],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if result.returncode == 0:
                speed = parse_ethtool_speed(result.stdout)
                return {"speed_mbps": speed}
        except Exception:
            pass
        
        return None
    
    def _collect_wifi_metrics(self, iw_link: dict) -> List[Metric]:
        """Collect WiFi-specific metrics."""
        metrics = []
        
        # Signal from iw link
        if iw_link.get("signal_dbm") is not None:
            metrics.append(Metric(
                name="wifi_signal_dbm",
                value=iw_link["signal_dbm"],
                unit="dBm",
                status=MetricStatus.OK,
            ))
        else:
            metrics.append(Metric(
                name="wifi_signal_dbm",
                status=MetricStatus.UNAVAILABLE,
                unit="dBm",
                reason="iw link did not report signal strength",
            ))
        
        # Station info (noise, bitrates, retries)
        station_info = self._run_iw_station_dump()
        if station_info:
            if station_info.get("noise_dbm") is not None:
                metrics.append(Metric(
                    name="wifi_noise_dbm",
                    value=station_info["noise_dbm"],
                    unit="dBm",
                    status=MetricStatus.OK,
                ))
            
            if station_info.get("tx_bitrate_mbps") is not None:
                metrics.append(Metric(
                    name="wifi_tx_rate_mbps",
                    value=station_info["tx_bitrate_mbps"],
                    unit="Mbps",
                    status=MetricStatus.OK,
                ))
            
            if station_info.get("rx_bitrate_mbps") is not None:
                metrics.append(Metric(
                    name="wifi_rx_rate_mbps",
                    value=station_info["rx_bitrate_mbps"],
                    unit="Mbps",
                    status=MetricStatus.OK,
                ))
            
            if station_info.get("retries") is not None:
                metrics.append(Metric(
                    name="wifi_retries",
                    value=station_info["retries"],
                    unit="count",
                    status=MetricStatus.OK,
                ))
        
        # Channel and band info
        iw_info = self._run_iw_info()
        if iw_info:
            if iw_info.get("channel") is not None:
                metrics.append(Metric(
                    name="wifi_channel",
                    value=iw_info["channel"],
                    unit="",
                    status=MetricStatus.OK,
                ))
            
            if iw_info.get("band"):
                metrics.append(Metric(
                    name="wifi_band",
                    value=iw_info["band"],
                    unit="",
                    status=MetricStatus.OK,
                ))
            
            if iw_info.get("width") is not None:
                metrics.append(Metric(
                    name="wifi_bandwidth_mhz",
                    value=iw_info["width"],
                    unit="MHz",
                    status=MetricStatus.OK,
                ))
        
        return metrics
    
    def _collect_wired_metrics(self) -> List[Metric]:
        """Collect wired-specific metrics."""
        metrics = []
        
        # Try ethtool first
        ethtool_info = self._run_ethtool()
        if ethtool_info and ethtool_info.get("speed_mbps") is not None:
            metrics.append(Metric(
                name="wired_speed_mbps",
                value=ethtool_info["speed_mbps"],
                unit="Mbps",
                status=MetricStatus.OK,
            ))
        else:
            # Try sysfs
            speed = read_sysfs_wired_speed(self.read_path, self.interface)
            if speed is not None:
                metrics.append(Metric(
                    name="wired_speed_mbps",
                    value=speed,
                    unit="Mbps",
                    status=MetricStatus.OK,
                ))
            else:
                metrics.append(Metric(
                    name="wired_speed_mbps",
                    status=MetricStatus.UNAVAILABLE,
                    unit="Mbps",
                    reason="ethtool and sysfs speed unavailable; driver does not expose it",
                ))
        
        return metrics
