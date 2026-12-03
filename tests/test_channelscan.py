"""Channel choice from a scan rather than from a default table."""

from app.core import channelscan
from app.core.channelscan import Nearby


SCAN = """BSS aa:bb:cc:00:00:01(on wlan0)
\tsignal:  -62.00 dBm
\tSSID: Neighbour One
\tDS Parameter set: channel 36
BSS aa:bb:cc:00:00:02(on wlan0)
\tsignal:  -58.00 dBm
\tSSID: Neighbour Two
\tDS Parameter set: channel 44
\tHT operation:
\t\t * primary channel: 44
\t\t * channel width: 40 MHz
BSS aa:bb:cc:00:00:03(on wlan0)
\tsignal:  -88.00 dBm
\tSSID: Far Away
\tDS Parameter set: channel 48
"""


def test_parse_scan_reads_signal_and_channel():
    aps = channelscan.parse_scan(SCAN)
    assert [(a.channel, a.signal) for a in aps] == [(36, -62), (44, -58), (48, -88)]
    assert aps[1].width == 40


def test_block_for_groups_twenty_mhz_channels():
    assert channelscan.block_for(36, 20) == (36,)
    assert channelscan.block_for(36, 40) == (36, 40)
    assert channelscan.block_for(40, 40) == (36, 40)
    assert channelscan.block_for(36, 80) == (36, 40, 44, 48)


def test_quiet_band_picks_the_widest_block():
    picked = channelscan.best_5ghz([])
    assert (picked["channel"], picked["width"]) == (36, 80)


def test_crowded_low_band_moves_up_the_spectrum():
    aps = [Nearby(36, -50), Nearby(44, -55), Nearby(149, -90)]
    picked = channelscan.best_5ghz(aps)
    assert picked["channel"] == 149
    assert picked["width"] == 80


def test_weak_neighbours_do_not_count():
    aps = [Nearby(36, -90), Nearby(40, -85)]
    picked = channelscan.best_5ghz(aps)
    assert picked["channel"] == 36 and picked["width"] == 80


def test_everything_loud_falls_back_to_narrow():
    aps = [Nearby(c, -50) for c in channelscan.NON_DFS_5GHZ]
    picked = channelscan.best_5ghz(aps)
    assert picked["width"] == 20
    assert picked["interference"] >= 1


def test_24ghz_uses_one_six_eleven():
    aps = [Nearby(1, -55), Nearby(11, -90)]
    picked = channelscan.best_for_band("2.4 GHz", aps, [40, 20])
    # Channel 1 is loud, 11 is far away: 6 is the clear one, and 40 MHz fits around it.
    assert picked["channel"] == 6
    assert picked["width"] == 40


def test_nmcli_list_parsing_handles_colons_in_ssid():
    text = "36:-62:5180:Vex:Lab\n44:-80:5220:Other\n"
    aps = channelscan.parse_nmcli_wifi_list(text)
    assert aps[0].ssid == "Vex:Lab"
    assert [(a.channel, a.signal) for a in aps] == [(36, -62), (44, -80)]


def test_nmcli_percentage_is_converted_to_dbm():
    """nmcli reports 0-100 quality, not dBm; 100 must not read as a deafening neighbour."""
    aps = channelscan.parse_nmcli_wifi_list("36:100:5180:Loud\n44:30:5220:Quiet\n")
    assert aps[0].signal == -50
    assert aps[1].signal == -85
