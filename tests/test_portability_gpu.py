"""Portability tests for GPU/encoder detection on non-Intel machines."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core import environment
from app.core.sunshine import SunshineManager

FIXTURES = Path(__file__).parent / "fixtures" / "portability"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text()


@pytest.mark.parametrize("fixture_name", ["os_release_arch", "os_release_fedora",
                                          "os_release_debian", "os_release_ubuntu"])
def test_distro_names_from_os_release(fixture_name):
    name = environment._detect_distro(lambda path: fixture(fixture_name))
    assert name and name != "unknown"


@pytest.mark.parametrize("vendor,fixture_name", [
    ("intel", "lspci_intel.txt"),
    ("amd", "lspci_amd.txt"),
    ("nvidia", "lspci_nvidia.txt"),
])
def test_lspci_vendor_detection(vendor, fixture_name):
    def runner(argv):
        if argv[:1] == ["vainfo"]:
            return ""
        return fixture(fixture_name)

    gpu = environment._detect_gpu(runner, lambda path: "")
    assert gpu.vendor == vendor


def test_vaapi_encoder_from_intel_vainfo():
    gpu = environment._parse_vainfo_output(fixture("vainfo_intel.txt"))
    assert gpu.vendor == "intel"
    assert gpu.vaapi_h264 is True
    assert gpu.vaapi_hevc is True


@pytest.mark.parametrize("encoder", ["hevc_nvenc", "h264_nvenc", "hevc_amdvce", "h264_amdvce"])
@pytest.mark.xfail(
    strict=True,
    reason="portability: SunshineManager.parse_log only recognises *_vaapi encoder names, so NVIDIA/AMD logs report no encoder",
)
def test_sunshine_log_encoder_names_on_nvidia_and_amd(tmp_path, encoder):
    log = tmp_path / "sunshine.log"
    log.write_text(
        f"[2026-01-01 10:00:00.000]: Info: Found encoder {encoder}\n"
        "[2026-01-01 10:00:00.100]: Info: Stream 2360x1640\n"
    )
    entry = SunshineManager(log_path=str(log)).parse_log()
    assert entry.encoder == encoder


def test_sunshine_log_still_reads_vaapi(tmp_path):
    log = tmp_path / "sunshine.log"
    log.write_text("[2026-01-01]: Info: Found encoder hevc_vaapi\n")
    entry = SunshineManager(log_path=str(log)).parse_log()
    assert entry.encoder == "hevc_vaapi"
