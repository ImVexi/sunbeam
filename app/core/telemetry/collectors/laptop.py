"""Laptop system metrics: CPU, RAM, temps, fans, battery, GPU."""

import re
from typing import List, Optional, Callable, Dict, Tuple
from ..metrics import Metric, MetricStatus


def parse_proc_stat(output: str) -> Optional[Tuple[int, int, int, int]]:
    """
    Parse /proc/stat to extract CPU times.
    
    Returns:
        (user, nice, system, idle) in jiffies, or None on parse error
    """
    for line in output.split("\n"):
        if line.startswith("cpu "):
            # Format: cpu  user nice system idle iowait irq softirq
            parts = line.split()
            if len(parts) >= 5:
                try:
                    user = int(parts[1])
                    nice = int(parts[2])
                    system = int(parts[3])
                    idle = int(parts[4])
                    return user, nice, system, idle
                except ValueError:
                    pass
    return None


def parse_proc_meminfo(output: str) -> Dict[str, int]:
    """
    Parse /proc/meminfo to extract memory stats.
    
    Returns:
        Dict with 'MemTotal', 'MemAvailable', 'MemFree', 'Buffers', 'Cached', 'SwapTotal', 'SwapFree'
    """
    result = {}
    for line in output.split("\n"):
        line = line.strip()
        if ":" not in line:
            continue
        
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip()
        
        # Extract number (remove " kB" suffix)
        value_match = re.search(r"(\d+)", value)
        if value_match:
            try:
                result[key] = int(value_match.group(1))
            except ValueError:
                pass
    
    return result


def parse_hwmon_input(output: str, label: str = "") -> Optional[float]:
    """
    Parse a sysfs hwmon input file (e.g., temp1_input).
    
    Returns:
        Value in appropriate units (e.g., millidegrees for temp), or None
    """
    output = output.strip()
    try:
        return float(output)
    except ValueError:
        return None


class LaptopCollector:
    """
    Collect laptop system metrics: CPU, RAM, temps, fans, battery, GPU.
    """
    
    def __init__(
        self,
        read_path: Optional[Callable[[str], Optional[str]]] = None,
    ):
        """
        Initialize laptop collector.
        
        Args:
            read_path: Callable(path: str) -> str | None, or None to use real filesystem
        """
        self.read_path = read_path or self._default_read_path
        self.prev_cpu_times: Optional[Tuple[int, int, int, int]] = None
    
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
        Collect all available laptop metrics.
        
        Returns:
            List of Metric objects
        """
        metrics = []
        
        metrics.extend(self._collect_cpu())
        metrics.extend(self._collect_memory())
        metrics.extend(self._collect_thermal())
        metrics.extend(self._collect_power())
        metrics.extend(self._collect_gpu())
        
        return metrics
    
    def _collect_cpu(self) -> List[Metric]:
        """Collect CPU load metrics."""
        metrics = []
        
        proc_stat = self.read_path("/proc/stat")
        if not proc_stat:
            metrics.append(Metric(
                name="cpu_load_percent",
                status=MetricStatus.UNAVAILABLE,
                unit="%",
                reason="/proc/stat not available",
            ))
            return metrics
        
        cpu_times = parse_proc_stat(proc_stat)
        if not cpu_times:
            metrics.append(Metric(
                name="cpu_load_percent",
                status=MetricStatus.UNAVAILABLE,
                unit="%",
                reason="could not parse /proc/stat",
            ))
            return metrics
        
        # On first sample, can't compute delta
        if self.prev_cpu_times is None:
            self.prev_cpu_times = cpu_times
            metrics.append(Metric(
                name="cpu_load_percent",
                status=MetricStatus.UNAVAILABLE,
                unit="%",
                reason="first sample",
            ))
            return metrics
        
        # Compute CPU load from delta
        prev_user, prev_nice, prev_system, prev_idle = self.prev_cpu_times
        user, nice, system, idle = cpu_times
        
        user_delta = user - prev_user
        system_delta = system - prev_system
        idle_delta = idle - prev_idle
        
        total_delta = user_delta + system_delta + idle_delta
        if total_delta > 0:
            cpu_load = ((user_delta + system_delta) / total_delta) * 100
            metrics.append(Metric(
                name="cpu_load_percent",
                value=cpu_load,
                unit="%",
                status=MetricStatus.OK,
            ))
        else:
            metrics.append(Metric(
                name="cpu_load_percent",
                status=MetricStatus.UNAVAILABLE,
                unit="%",
                reason="no CPU time delta",
            ))
        
        self.prev_cpu_times = cpu_times
        return metrics
    
    def _collect_memory(self) -> List[Metric]:
        """Collect RAM metrics."""
        metrics = []
        
        proc_meminfo = self.read_path("/proc/meminfo")
        if not proc_meminfo:
            metrics.append(Metric(
                name="ram_used_percent",
                status=MetricStatus.UNAVAILABLE,
                unit="%",
                reason="/proc/meminfo not available",
            ))
            return metrics
        
        mem_info = parse_proc_meminfo(proc_meminfo)
        if not mem_info:
            metrics.append(Metric(
                name="ram_used_percent",
                status=MetricStatus.UNAVAILABLE,
                unit="%",
                reason="could not parse /proc/meminfo",
            ))
            return metrics
        
        # Compute RAM usage
        mem_total = mem_info.get("MemTotal")
        mem_available = mem_info.get("MemAvailable")
        
        if mem_total and mem_available:
            mem_used_pct = ((mem_total - mem_available) / mem_total) * 100
            metrics.append(Metric(
                name="ram_used_percent",
                value=mem_used_pct,
                unit="%",
                status=MetricStatus.OK,
            ))
            metrics.append(Metric(
                name="ram_used_mb",
                value=(mem_total - mem_available) // 1024,
                unit="MB",
                status=MetricStatus.OK,
            ))
        else:
            metrics.append(Metric(
                name="ram_used_percent",
                status=MetricStatus.UNAVAILABLE,
                unit="%",
                reason="MemTotal or MemAvailable not in /proc/meminfo",
            ))
        
        return metrics
    
    def _collect_thermal(self) -> List[Metric]:
        """Collect temperature and fan metrics from /sys/class/hwmon."""
        metrics = []
        
        # Scan hwmon devices
        import os
        try:
            hwmon_dir = "/sys/class/hwmon"
            if not os.path.isdir(hwmon_dir):
                return metrics
            
            # Look for temperature sensors
            for device in os.listdir(hwmon_dir):
                device_path = os.path.join(hwmon_dir, device)
                
                # Find temp inputs
                for entry in os.listdir(device_path):
                    if entry.startswith("temp") and entry.endswith("_input"):
                        # Read the temperature
                        temp_input_path = os.path.join(device_path, entry)
                        temp_data = self.read_path(temp_input_path)
                        
                        if temp_data:
                            try:
                                temp_millideg = float(temp_data.strip())
                                temp_deg = temp_millideg / 1000.0
                                
                                # Try to get label
                                label_path = temp_input_path.replace("_input", "_label")
                                label_data = self.read_path(label_path)
                                label = label_data.strip() if label_data else entry
                                
                                metrics.append(Metric(
                                    name=f"temp_{label.lower().replace(' ', '_')}",
                                    value=temp_deg,
                                    unit="°C",
                                    status=MetricStatus.OK,
                                ))
                            except (ValueError, AttributeError):
                                pass
                    
                    # Find fan speeds
                    if entry.startswith("fan") and entry.endswith("_input"):
                        fan_data = self.read_path(os.path.join(device_path, entry))
                        
                        if fan_data:
                            try:
                                fan_rpm = int(fan_data.strip())
                                
                                # Try to get label
                                label_path = os.path.join(device_path, entry.replace("_input", "_label"))
                                label_data = self.read_path(label_path)
                                label = label_data.strip() if label_data else entry
                                
                                metrics.append(Metric(
                                    name=f"fan_{label.lower().replace(' ', '_')}_rpm",
                                    value=fan_rpm,
                                    unit="RPM",
                                    status=MetricStatus.OK,
                                ))
                            except (ValueError, AttributeError):
                                pass
        except (OSError, FileNotFoundError):
            pass
        
        return metrics
    
    def _collect_power(self) -> List[Metric]:
        """Collect battery and power metrics from /sys/class/power_supply."""
        metrics = []
        
        import os
        try:
            power_supply_dir = "/sys/class/power_supply"
            if not os.path.isdir(power_supply_dir):
                return metrics
            
            for device in os.listdir(power_supply_dir):
                device_path = os.path.join(power_supply_dir, device)
                
                # Check if battery
                type_path = os.path.join(device_path, "type")
                type_data = self.read_path(type_path)
                
                if type_data and "Battery" in type_data:
                    # Read charge and energy
                    charge_now_path = os.path.join(device_path, "charge_now")
                    charge_full_path = os.path.join(device_path, "charge_full")
                    
                    charge_now = self.read_path(charge_now_path)
                    charge_full = self.read_path(charge_full_path)
                    
                    if charge_now and charge_full:
                        try:
                            charge_pct = (float(charge_now) / float(charge_full)) * 100
                            metrics.append(Metric(
                                name="battery_charge_percent",
                                value=charge_pct,
                                unit="%",
                                status=MetricStatus.OK,
                            ))
                        except (ValueError, ZeroDivisionError):
                            pass
                    
                    # Read power
                    power_now_path = os.path.join(device_path, "power_now")
                    power_now = self.read_path(power_now_path)
                    
                    if power_now:
                        try:
                            power_uw = float(power_now.strip())
                            power_w = power_uw / 1_000_000.0
                            metrics.append(Metric(
                                name="battery_power_w",
                                value=power_w,
                                unit="W",
                                status=MetricStatus.OK,
                            ))
                        except ValueError:
                            pass
        except (OSError, FileNotFoundError):
            pass
        
        return metrics
    
    def _collect_gpu(self) -> List[Metric]:
        """Collect GPU busy metrics from /sys/class/drm."""
        metrics = []
        
        import os
        try:
            drm_dir = "/sys/class/drm"
            if not os.path.isdir(drm_dir):
                return metrics
            
            for device in os.listdir(drm_dir):
                if not device.startswith("card"):
                    continue
                
                gpu_busy_path = os.path.join(drm_dir, device, "device", "gpu_busy_percent")
                gpu_busy_data = self.read_path(gpu_busy_path)
                
                if gpu_busy_data:
                    try:
                        gpu_busy = float(gpu_busy_data.strip())
                        metrics.append(Metric(
                            name=f"gpu_busy_percent_{device}",
                            value=gpu_busy,
                            unit="%",
                            status=MetricStatus.OK,
                        ))
                    except ValueError:
                        pass
        except (OSError, FileNotFoundError):
            pass
        
        return metrics
