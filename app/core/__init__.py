"""Core modules for iPad bridge: connection, display, sunshine, networking."""

from .connection import Connection, ConnectionKind, detect_connection
from .display import DisplayManager, DisplayMode
from .sunshine import SunshineManager
from .net import NetworkManager

__all__ = [
    "Connection",
    "ConnectionKind",
    "detect_connection",
    "DisplayManager",
    "DisplayMode",
    "SunshineManager",
    "NetworkManager",
]
