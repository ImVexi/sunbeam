"""Export telemetry snapshots to CSV and redacted JSON."""

import json
import re
import csv
from io import StringIO
from typing import List, Optional, Any
from .metrics import Snapshot, Metric


class SnapshotExporter:
    """Export Snapshot objects to various formats with optional redaction."""
    
    # Regex patterns for sensitive data
    IPV4_PATTERN = re.compile(r'\b(?:\d{1,3}\.){3}\d{1,3}\b')
    IPV6_PATTERN = re.compile(r'(?:[0-9a-fA-F]{0,4}:){2,7}[0-9a-fA-F]{0,4}')
    MAC_PATTERN = re.compile(r'(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}')
    
    @staticmethod
    def _redact_ipv4(text: str) -> str:
        """Replace IPv4 addresses with 'X.X.X.X'."""
        return SnapshotExporter.IPV4_PATTERN.sub('X.X.X.X', text)
    
    @staticmethod
    def _redact_ipv6(text: str) -> str:
        """Replace IPv6 addresses with 'X:X:X:X:X:X:X:X'."""
        return SnapshotExporter.IPV6_PATTERN.sub('X:X:X:X:X:X:X:X', text)
    
    @staticmethod
    def _redact_mac(text: str) -> str:
        """Replace MAC addresses with 'XX:XX:XX:XX:XX:XX'."""
        return SnapshotExporter.MAC_PATTERN.sub('XX:XX:XX:XX:XX:XX', text)
    
    @staticmethod
    def _redact_value(value: Any, keep_sensitive: bool = False) -> Any:
        """Redact a value if it contains sensitive data."""
        if keep_sensitive:
            return value
        
        if not isinstance(value, str):
            return value
        
        # Apply redactions
        redacted = value
        redacted = SnapshotExporter._redact_ipv4(redacted)
        redacted = SnapshotExporter._redact_ipv6(redacted)
        redacted = SnapshotExporter._redact_mac(redacted)
        
        return redacted
    
    @staticmethod
    def to_csv(snapshots: List[Snapshot], keep_sensitive: bool = False) -> str:
        """
        Export snapshots to CSV format.
        
        One row per sample per metric, with stable column order:
        timestamp, metric_name, value, unit, status, reason
        
        Args:
            snapshots: List of Snapshot objects
            keep_sensitive: If False (default), redact IPs, MACs, etc.
        
        Returns:
            CSV-formatted string
        """
        output = StringIO()
        writer = csv.writer(output)
        
        # Write header
        writer.writerow(["timestamp", "metric_name", "value", "unit", "status", "reason"])
        
        # Collect all metrics
        for snapshot in snapshots:
            for metric in snapshot.metrics:
                row = [
                    snapshot.timestamp.isoformat(),
                    metric.name,
                    SnapshotExporter._redact_value(str(metric.value) if metric.value is not None else "", keep_sensitive),
                    metric.unit,
                    metric.status.value,
                    SnapshotExporter._redact_value(metric.reason, keep_sensitive),
                ]
                writer.writerow(row)
        
        return output.getvalue()
    
    @staticmethod
    def to_json(
        snapshot: Snapshot,
        keep_sensitive: bool = False,
        pretty: bool = True
    ) -> str:
        """
        Export a snapshot to JSON format with optional redaction.
        
        Redacts IPv4, IPv6, MAC addresses by default.
        
        Args:
            snapshot: Snapshot object
            keep_sensitive: If False (default), redact IPs, MACs, etc.
            pretty: If True, format with indentation
        
        Returns:
            JSON-formatted string
        """
        # Convert snapshot to dict
        data = {
            "timestamp": snapshot.timestamp.isoformat(),
            "metrics": [],
        }
        
        for metric in snapshot.metrics:
            metric_dict = {
                "name": metric.name,
                "value": metric.value,
                "unit": metric.unit,
                "status": metric.status.value,
                "reason": metric.reason,
                "timestamp": metric.timestamp.isoformat() if metric.timestamp else None,
            }
            
            # Redact if needed
            if not keep_sensitive:
                if isinstance(metric_dict["value"], str):
                    metric_dict["value"] = SnapshotExporter._redact_value(metric_dict["value"], False)
                if metric_dict["reason"]:
                    metric_dict["reason"] = SnapshotExporter._redact_value(metric_dict["reason"], False)
            
            data["metrics"].append(metric_dict)
        
        # Redact the entire JSON string as well (for nested values)
        json_str = json.dumps(data, indent=2 if pretty else None)
        
        if not keep_sensitive:
            json_str = SnapshotExporter._redact_ipv4(json_str)
            json_str = SnapshotExporter._redact_ipv6(json_str)
            json_str = SnapshotExporter._redact_mac(json_str)
        
        return json_str
    
    @staticmethod
    def to_dict(snapshot: Snapshot, keep_sensitive: bool = False) -> dict:
        """
        Export a snapshot to a dictionary.
        
        Args:
            snapshot: Snapshot object
            keep_sensitive: If False (default), redact IPs, MACs, etc.
        
        Returns:
            Dictionary representation
        """
        data = {
            "timestamp": snapshot.timestamp.isoformat(),
            "metrics": [],
        }
        
        for metric in snapshot.metrics:
            metric_dict = {
                "name": metric.name,
                "value": metric.value,
                "unit": metric.unit,
                "status": metric.status.value,
                "reason": metric.reason,
            }
            
            # Redact if needed
            if not keep_sensitive:
                if isinstance(metric_dict["value"], str):
                    metric_dict["value"] = SnapshotExporter._redact_value(metric_dict["value"], False)
                if metric_dict["reason"]:
                    metric_dict["reason"] = SnapshotExporter._redact_value(metric_dict["reason"], False)
            
            data["metrics"].append(metric_dict)
        
        return data
