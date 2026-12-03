"""UI Controller for iPad Bridge application."""

import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Callable

from app.core import Connection, ConnectionKind
from app.core.display import DisplayMode


@dataclass
class UIController:
    """
    Main UI controller for the iPad Bridge application.
    
    Manages connection selection, display mode, sunshine status,
    and provides methods to refresh available connections.
    """
    
    command_runner: Optional[Callable] = None
    _selected_connection: Optional[Connection] = None
    _display_mode: DisplayMode = DisplayMode.EXTENDED
    _sunshine_running: bool = False
    _connections_list: List[Connection] = field(default_factory=list)
    _nmcli_bin: str = "nmcli"
    _ip_bin: str = "ip"
    
    def __post_init__(self):
        """Initialize the controller."""
        if self.command_runner is None:
            self.command_runner = subprocess.run  # type: ignore[assignment]
    
    @property
    def selected_connection(self) -> Optional[Connection]:
        """Get the currently selected connection."""
        return self._selected_connection
    
    @selected_connection.setter
    def selected_connection(self, conn: Optional[Connection]) -> None:
        """Set the selected connection."""
        self._selected_connection = conn
    
    @property
    def display_mode(self) -> DisplayMode:
        """Get the current display mode."""
        return self._display_mode
    
    @display_mode.setter
    def display_mode(self, mode: DisplayMode) -> None:
        """Set the display mode."""
        self._display_mode = mode
    
    @property
    def sunshine_running(self) -> bool:
        """Get whether Sunshine server is running."""
        return self._sunshine_running
    
    @sunshine_running.setter
    def sunshine_running(self, running: bool) -> None:
        """Set whether Sunshine server is running."""
        self._sunshine_running = running
    
    @property
    def connections_list(self) -> List[Connection]:
        """Get the list of available connections."""
        return self._connections_list
    
    def refresh(self) -> None:
        """
        Refresh the list of available connections.
        
        Calls nmcli and ip commands to detect available connections
        (USB NCM, Ethernet, WiFi, etc.).
        """
        connections = []
        
        if self.command_runner is None:
            return
        
        # Try to detect USB NCM connection via nmcli
        try:
            result = self.command_runner(
                [self._nmcli_bin, "-t", "-f", "DEVICE,TYPE", "device"],
                capture_output=True,
                text=True,
                timeout=5
            )
            if result.returncode == 0:
                for line in result.stdout.strip().split('\n'):
                    if not line:
                        continue
                    parts = line.split(':')
                    if len(parts) >= 2:
                        device, dev_type = parts[0], parts[1]
                        
                        # Try to get IP address for this device
                        ip_addr = self._get_ip_address(device)
                        
                        if dev_type == 'ethernet' and device.startswith('enp0'):
                            # USB NCM device (typically enp0s20f0u*)
                            connections.append(Connection(
                                kind=ConnectionKind.USB_NCM,
                                interface=device,
                                ip=ip_addr
                            ))
                        elif dev_type == 'ethernet':
                            # Regular Ethernet
                            connections.append(Connection(
                                kind=ConnectionKind.ETHERNET,
                                interface=device,
                                ip=ip_addr
                            ))
                        elif dev_type == 'wifi':
                            # WiFi (hotspot or existing network)
                            connections.append(Connection(
                                kind=ConnectionKind.EXISTING_NETWORK,
                                interface=device,
                                ip=ip_addr
                            ))
        except (FileNotFoundError, subprocess.TimeoutExpired, Exception):
            pass
        
        self._connections_list = connections
    
    def _get_ip_address(self, interface: str) -> Optional[str]:
        """Get IP address for an interface via ip command."""
        if self.command_runner is None:
            return None
        
        try:
            result = self.command_runner(
                [self._ip_bin, "addr", "show", interface],
                capture_output=True,
                text=True,
                timeout=5
            )
            if result.returncode == 0:
                for line in result.stdout.split('\n'):
                    if 'inet ' in line and 'inet6' not in line:
                        # Extract IP address
                        parts = line.strip().split()
                        if len(parts) >= 2:
                            return parts[1].split('/')[0]
        except (FileNotFoundError, subprocess.TimeoutExpired, Exception):
            pass
        return None
    
    def build_engine(self):
        """
        Build and return a QML application engine.
        
        Loads the main.qml file and sets up the QML context.
        
        Returns:
            QQmlApplicationEngine instance, or None if PySide6 unavailable
        
        Raises:
            ImportError: If PySide6 is not installed
        """
        try:
            from PySide6.QmlEngine import QQmlApplicationEngine
        except ImportError as e:
            raise ImportError(f"PySide6 not installed: {e}")
        
        engine = QQmlApplicationEngine()
        
        # Find main.qml in the app directory
        qml_file = Path(__file__).parent.parent / "main.qml"
        
        if not qml_file.exists():
            raise FileNotFoundError(f"QML file not found: {qml_file}")
        
        engine.load(str(qml_file))
        
        return engine


__all__ = ["UIController"]
