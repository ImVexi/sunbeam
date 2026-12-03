#!/bin/bash
# Capture Wi-Fi adapter facts (passive commands only, safe while streaming).
#
# This script runs iw commands to collect adapter capabilities, regulatory domain,
# interface status, and per-channel survey data. Outputs are scrubbed of personal
# data (MAC addresses -> xx:xx:xx:xx:xx:xx; SSIDs -> example-ssid) before saving
# to a timestamped directory under tests/fixtures/wifi/capture-*/
#
# Usage: ./scripts/capture-wifi-facts.sh [wifi_interface]
# Example: ./scripts/capture-wifi-facts.sh wlan0
#
# If wifi_interface is not specified, the first available managed interface is used.

set -e

# Color codes
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Defaults
IFACE=""
TIMESTAMP=$(date +%Y%m%d-%H%M%S)
CAPTURE_DIR="tests/fixtures/wifi/capture-${TIMESTAMP}"

# Find default interface if not specified
if [ -z "$1" ]; then
    # Try to find first managed interface
    IFACE=$(iw dev 2>/dev/null | grep "Interface" | head -1 | awk '{print $2}' || echo "")
    if [ -z "$IFACE" ]; then
        echo -e "${RED}Error: No Wi-Fi interface found. Please specify one.${NC}" >&2
        echo "Usage: $0 [wifi_interface]" >&2
        exit 1
    fi
else
    IFACE="$1"
fi

# Verify interface exists
if ! iw dev 2>/dev/null | grep -q "Interface ${IFACE}"; then
    echo -e "${RED}Error: Interface '${IFACE}' not found.${NC}" >&2
    exit 1
fi

echo -e "${YELLOW}Capturing Wi-Fi facts for ${IFACE}...${NC}"

# Create capture directory
mkdir -p "${CAPTURE_DIR}"

# Helper function to scrub personal data
scrub_data() {
    local file="$1"
    
    # Scrub MAC addresses (00:11:22:33:44:55 -> xx:xx:xx:xx:xx:xx)
    sed -i 's/[0-9a-fA-F]\{2\}:[0-9a-fA-F]\{2\}:[0-9a-fA-F]\{2\}:[0-9a-fA-F]\{2\}:[0-9a-fA-F]\{2\}:[0-9a-fA-F]\{2\}/xx:xx:xx:xx:xx:xx/g' "$file"
    
    # Scrub SSIDs: "SSID: MyNetwork" -> "SSID: example-ssid"
    # Only replace visible SSIDs, not the template marker itself
    sed -i 's/ssid\s\+[A-Za-z0-9_\-\.]*/ssid example-ssid/gi' "$file"
    
    # Scrub IP addresses (optional; keep for now as they're often empty in iw output)
    # sed -i 's/\([0-9]\{1,3\}\.\)\{3\}[0-9]\{1,3\}/x.x.x.x/g' "$file"
}

# 1. Capture iw list (adapter capabilities)
echo -n "  Capturing iw list... "
iw list > "${CAPTURE_DIR}/iw_list.txt" 2>&1
scrub_data "${CAPTURE_DIR}/iw_list.txt"
echo -e "${GREEN}OK${NC}"

# 2. Capture iw reg get (regulatory domain)
echo -n "  Capturing iw reg get... "
iw reg get > "${CAPTURE_DIR}/iw_reg_get.txt" 2>&1 || true
scrub_data "${CAPTURE_DIR}/iw_reg_get.txt"
echo -e "${GREEN}OK${NC}"

# 3. Capture iw dev (interface status)
echo -n "  Capturing iw dev... "
iw dev > "${CAPTURE_DIR}/iw_dev.txt" 2>&1
scrub_data "${CAPTURE_DIR}/iw_dev.txt"
echo -e "${GREEN}OK${NC}"

# 4. Capture iw dev <iface> survey dump (per-channel statistics)
echo -n "  Capturing iw dev ${IFACE} survey dump... "
iw dev "${IFACE}" survey dump > "${CAPTURE_DIR}/iw_survey.txt" 2>&1 || true
scrub_data "${CAPTURE_DIR}/iw_survey.txt"
echo -e "${GREEN}OK${NC}"

# 5. Capture nmcli device show (extra context, if available)
if command -v nmcli &> /dev/null; then
    echo -n "  Capturing nmcli device show... "
    nmcli device show "${IFACE}" > "${CAPTURE_DIR}/nmcli_device_show.txt" 2>&1 || true
    scrub_data "${CAPTURE_DIR}/nmcli_device_show.txt"
    echo -e "${GREEN}OK${NC}"
fi

# Summary
echo ""
echo -e "${GREEN}Capture complete!${NC}"
echo "Files saved to: ${CAPTURE_DIR}/"
echo ""
echo "Files captured:"
ls -lh "${CAPTURE_DIR}"/ | tail -n +2 | awk '{printf "  - %s (%s)\n", $9, $5}'

echo ""
echo "These files are ready for use in tests/fixtures/wifi/ or further analysis."
echo "Scrubbing applied: MAC addresses -> xx:xx:xx:xx:xx:xx, SSIDs -> example-ssid"
