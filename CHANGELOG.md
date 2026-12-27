# Changes

## Modern reconstruction
- Rebuilt the 2015 privacy gateway concept for supported Raspberry Pi OS releases and Debian packages; no historical code or commits existed in the available original repository.
- Added a secure WPA2 Wi-Fi AP profile, optional static wired LAN, DHCP-only service and systemd boot-order guard.
- Separated transparent Tor TCP/DNS mode from explicit I2P HTTP proxy mode, and added a hybrid mode.
- Added an atomic dedicated nftables ruleset and persistent forwarding shutdown, blocking unsupported IPv6, UDP, TCP DNS and plain forwarding, even if the selected proxy fails.
- Added opt-in ISO country allow/exclude policies for Tor normal exits using current GeoIP data.
- Added non-mutating configuration rendering, validation, mode switching, status, safe stop and explicit release/removal.
- Added least-privilege proxy service accounts, local service scoping and private credential handling.
- Added unit tests, ShellCheck, daemon-config checks and isolated network regression CI; documented what was and was not tested and the limitations.
