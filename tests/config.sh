#!/usr/bin/env bash
# Non-mutating configuration checks using installed distro tools.
set -Eeuo pipefail
REPO=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
TEMP=$(mktemp -d)
trap 'rm -rf "$TEMP"' EXIT
"$REPO/darkportal" render hybrid wlan0 192.168.77.1/24 "$TEMP" --ap DarkPortal \
  --allow-exit-countries CA,US --block-exit-countries CN,RU
tor --verify-config -f "$TEMP/torrc" --DataDirectory "$TEMP/tor-state"
dnsmasq --test --conf-file="$TEMP/dnsmasq.conf"
# Exercise NetworkManager's offline parser; use only a throwaway fixture PSK.
if command -v nmcli >/dev/null; then
  printf '%s' 'OfflineFixturePassword1234' | python3 "$REPO/lib/render.py" ap-profile "$TEMP/config.json" "$TEMP/test.nmconnection"
  nmcli --offline connection modify connection.autoconnect no < "$TEMP/test.nmconnection" > "$TEMP/roundtrip.nmconnection"
  grep -Fx 'autoconnect=false' "$TEMP/roundtrip.nmconnection"
  grep -Fx 'ap-isolation=1' "$TEMP/roundtrip.nmconnection"
  grep -Fx 'mode=ap' "$TEMP/roundtrip.nmconnection"
  grep -Fx 'method=manual' "$TEMP/roundtrip.nmconnection"
  grep -Fx 'method=disabled' "$TEMP/roundtrip.nmconnection"
fi
