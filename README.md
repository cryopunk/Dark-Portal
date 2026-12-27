# Dark Portal

**A small, fail-closed Tor / I2P Wi-Fi gateway for Raspberry Pi.**

*Dedicated to Lady3Jane and the code monkeys at the Metalab.*

Dark Portal is a new implementation of a 2015 idea: turn a Raspberry Pi into a dedicated privacy gateway. Connect a client to the Pi's Wi-Fi access point (or its separate wired LAN), then only traffic that can use the selected privacy network is permitted. Unsupported traffic is blocked, rather than silently routed to the ordinary internet.

> **Read this first:** Dark Portal is not a VPN, an anonymity guarantee, or a replacement for Tor Browser. Tor carries TCP streams, not arbitrary IP packets. I2P is an application overlay, not a general internet gateway. This project disables system-wide kernel IP forwarding and isolates a dedicated client interface. Do not run it on your usual desktop, production router, SSH uplink, or any host with existing forwarding duties. Use a monitor/keyboard or a trusted management uplink, and keep a backup SD card.

## What the modes do

| Mode | Ordinary outbound IPv4 TCP | UDP family / IPv6 | I2P websites |
|---|---|---|---|
| `tor` | Transparent Tor TransPort | UDP DNS redirected to Tor DNSPort; other UDP, TCP DNS, ICMP, and IPv6 blocked | No I2P proxy |
| `i2p` | Direct connections blocked | DNS and other direct traffic blocked; no public DNS | Explicit HTTP proxy on Pi port 4444; no public outproxy |
| `hybrid` | Transparent Tor TransPort | Same Tor restrictions | Explicit HTTP proxy on Pi port 4444 |

Hybrid means both overlays operate side by side, **not Tor over I2P or I2P over Tor**. I2P traffic must deliberately use the I2P proxy; do not send I2P hostnames to ordinary DNS. Tor's DNSPort supports common address and reverse lookups, not every DNS type, and can't accept TCP DNS. DNS-over-HTTPS over TCP is itself a Tor stream in Tor modes; QUIC/HTTP3, VPN protocols over UDP, multiplayer UDP, and other unsupported traffic are blocked. An app may fall back to TCP if it supports that. Some stream destinations or Tor exits may not work.

DHCP and ARP are necessary local network control traffic, not internet traffic. Tor and i2pd's own uplink connections must leave the Pi to reach their networks. The Pi's own ordinary traffic and unrelated devices are not anonymized.

```
                                        Internet / Tor relay
                                                  ^
                                                  |  encrypted Tor link
client Wi-Fi --> dedicated LAN --> nftables --> Tor TransPort / DNSPort
                       |                       |
                       |               explicit I2P HTTP proxy
                       |                       |
                       +--> direct bypass X    v
                                            I2P peers
```

## Hardware and operating system

- Raspberry Pi OS Lite, **Bookworm or Trixie** (systemd, NetworkManager, nftables). A supported Debian release with equivalent packages can use the wired LAN mode.
- Recommended: Pi 3, 4, 5, or a current equivalent with AP-capable Wi-Fi and wired Ethernet uplink. A Pi Zero with one network interface needs an extra adapter. Pi 1 and 2 have no built-in Wi-Fi; use a supported USB Wi-Fi adapter. Legacy boards have considerably less RAM/CPU; package availability and compatibility (especially Pi 1 ARMv6) depend on the actual OS image and architecture. Do not use an obsolete, unsupported OS just to run the script.
- Two distinct network interfaces: e.g. `eth0` for your ordinary internet uplink and `wlan0` for the protected access point. Never bridge these interfaces. Do not use the same radio for both the AP and the uplink.
- If you use a wireless adapter, verify it supports AP mode and configure the Wi-Fi regulatory domain for your country in Raspberry Pi OS. Some adapters/drivers lack AP support or client isolation; don't use the Wi-Fi profile when these controls are unavailable.

All dependencies come from your OS's package manager. There is no curl-to-shell installer, no embedded credentials, and no external script download. Install only the modes you need:

```sh
sudo apt update
sudo apt install -y nftables iproute2 python3 network-manager dnsmasq-base
# Tor mode:
sudo apt install -y tor tor-geoipdb
# I2P mode:
sudo apt install -y i2pd
# For hybrid, install both sets.
```

Packages may start their own stock services. Dark Portal uses distinct `darkportal-*` units, directories and listeners. On a dedicated fresh Pi, you may stop stock instances to avoid unnecessary resource use, **only if you do not use them for anything else**:

```sh
# Only for packages you installed:
sudo systemctl disable --now tor.service tor@default.service
sudo systemctl disable --now i2pd.service
```

If the package manager cannot supply current supported packages for your architecture, do not substitute random builds. Prefer a newer supported board/OS.

## 1. Prepare your network

On the Pi, using your console or trusted upstream SSH connection:

```sh
ip -br address
ip route show default
nmcli device status
nmcli -g WIFI-PROPERTIES.AP device show wlan0
```

Check that the uplink has the default route, that the AP interface is a different, disconnected Wi-Fi device, and that the AP capability says `yes`. If your interface names differ, replace `eth0` / `wlan0` throughout. Configure the uplink normally first. Verify your chosen LAN subnet is not already used by another network; this guide uses `192.168.77.0/24`. If that overlaps your existing subnet, choose a different private subnet. The reserved Tor virtual address pool `10.192.0.0/10` must not overlap.

If `wlan0` is an active **client** connection but not your uplink, disconnect it deliberately:

```sh
sudo nmcli device disconnect wlan0
```

Do not run this if `wlan0` is your only management or internet interface. Remove/disable old auto-connect client Wi-Fi profiles for the dedicated AP radio using NetworkManager's own tools before using this project.

## 2. Review and install

Clone/download this repository and read the entry point, generated configuration and unit files before becoming root. Run the non-mutating renderer from the checkout; it writes only to the output directory:

```sh
./darkportal render tor wlan0 192.168.77.1/24 rendered/ --ap DarkPortal
cat rendered/firewall.nft
cat rendered/torrc
cat rendered/dnsmasq.conf
```

The normal install command creates the Wi-Fi AP, DHCP-only server, firewall tables and selected proxy service:

```sh
sudo ./darkportal install tor wlan0 192.168.77.1/24 --dedicated --ap DarkPortal
```

Choose a 16–63 character, high-entropy WPA2 passphrase when prompted (letters, digits, dots, underscores, hyphens). The password is read without echo, never placed in the command-line arguments or JSON configuration, and written only to the root-owned NetworkManager keyfile (0600). The Wi-Fi SSID may be changed in the install command. AP isolation is requested from NetworkManager and the Wi-Fi configuration uses manual IPv4 and disables IPv6, **never** NetworkManager's "shared" NAT mode. The AP profile is activated by a systemd service that requires the firewall guard to start successfully, rather than independently auto-connecting at boot.

For I2P only or hybrid, choose the respective mode instead:

```sh
sudo ./darkportal install i2p wlan0 192.168.77.1/24 --dedicated --ap DarkPortal
# OR (not an additional install)
sudo ./darkportal install hybrid wlan0 192.168.77.1/24 --dedicated --ap DarkPortal
```

The guard applies before the AP is brought up. DHCP gives clients a LAN address, default gateway, and the Pi's DNS address; dnsmasq is DHCP-only (`port=0`) and cannot forward DNS to ordinary resolvers. Proxy services use unprivileged distribution service accounts.

If you prefer a **wired LAN** or preconfigured external AP, configure the separate LAN interface's static IPv4 address yourself (no gateway, no shared/NAT mode, IPv6 disabled). Skip `--ap`:

```sh
# Example for a dedicated USB Ethernet interface eth1; adapt to your device:
sudo nmcli connection add type ethernet con-name darkportal-wired ifname eth1 \
  ipv4.method manual ipv4.addresses 192.168.77.1/24 ipv4.never-default yes ipv6.method disabled
sudo nmcli connection up darkportal-wired
sudo ./darkportal install tor eth1 192.168.77.1/24 --dedicated
```

Without `--ap`, the script doesn't create DHCP or change the network profile. Configure a client manually on the wired LAN: address `192.168.77.2/24`, default gateway `192.168.77.1`, DNS `192.168.77.1`. An external AP should bridge clients to the dedicated Pi LAN only — never the ordinary uplink — and must not advertise an alternative router.

## 3. Connect a client

Connect to `DarkPortal` using the passphrase. Use automatic IPv4 (DHCP); no special DNS settings are necessary in Tor modes. A client should receive a `192.168.77.x` address and router/DNS settings pointing to `192.168.77.1`.

- **Tor:** web and compatible TCP applications use the gateway automatically; leave ordinary HTTP proxy settings off.
- **I2P:** in the browser's manual proxy settings use HTTP proxy host `192.168.77.1`, port `4444`; use that proxy for HTTPS requests when supported by I2P services. Do not put `.i2p` or I2P destinations on a proxy bypass list. Use the network's own I2P names or known Base32 destinations. This mode intentionally does not resolve public DNS or permit direct IPv4 TCP connections.
- **Hybrid:** use normal Tor connectivity in an ordinary client and configure a separate browser profile or app for the explicit I2P HTTP proxy. Keep proxy-dependent I2P applications separate; an application that ignores the proxy may try to resolve an I2P name through Tor DNS instead.

Disconnect other client network connections (cellular, a second Ethernet/Wi-Fi adapter, VPN or other router) during verification. Dark Portal protects traffic that actually reaches its LAN; it cannot control a device's alternative network path or malicious local software.

## 4. Verify services and traffic

On the Pi:

```sh
sudo darkportal status
sudo darkportal check
sudo systemctl is-active darkportal-firewall.service
sudo systemctl is-active darkportal-ap.service darkportal-dhcp.service
sudo systemctl is-active darkportal-tor.service darkportal-i2p.service
sudo journalctl -b -u darkportal-tor.service -n 50 --no-pager
sudo journalctl -b -u darkportal-i2p.service -n 50 --no-pager
sudo ss -lntup
```

The firewall and, for script-created APs, AP/DHCP services should be active. Expect only your selected mode's proxy services to run. Tor's log should eventually show successful bootstrap with 100% progress; I2P may need substantially longer to reseed/build usable tunnels. The local check confirms configured addresses, forwarding sysctls, the existence of the expected nftables chains, rule-file syntax, and expected active services; it does not independently fingerprint every loaded rule or prove network behavior. A service that is "active" is **not** proof of successful routing. Inspect logs for failures and complete the client tests below. The intended proxy listeners are:

- Tor TCP TransPort **9040**, UDP DNSPort **9053**, bound to the LAN gateway address.
- I2P HTTP proxy TCP **4444**, bound to the LAN gateway address.
- DHCP UDP **67** when using the script's AP. The Pi's DHCP server listens only for the AP interface's DHCP requests. No dnsmasq DNS resolver is enabled.

The I2P process also has its normal P2P transport sockets; these are not HTTP proxy endpoints. Do not expose management consoles/ports on the public internet or forward them through your upstream router.

From the **client, not the Pi**, in Tor or hybrid mode:

```sh
# This contacts the Tor Project service, which observes your Tor exit address.
curl -4 --max-time 30 https://check.torproject.org/api/ip
# Expected JSON: "IsTor": true. If not, disconnect and investigate.

# A DNS query to a fixed public resolver address should be redirected to Tor,
# not transmitted directly to that resolver. Check nft counters on the Pi.
dig +time=3 +tries=1 @8.8.8.8 example.org A

# Unsupported traffic must fail (not find a plain-internet path):
dig +tcp +time=3 +tries=1 @8.8.8.8 example.org A
curl -6 --max-time 8 https://example.org/
```

Install `curl` and `dnsutils` on the test client if needed. `dig` successful UDP replies alone don't prove which resolver supplied them; inspect the NAT and forward counters in `sudo darkportal status`. For high-assurance tests use an upstream network you control and a packet capture containing only your own test traffic. The Pi itself may still communicate with package servers, NTP, resolvers or other host services; look for a *client* bypass rather than confusing those with host traffic.

From a client in I2P or hybrid mode:

```sh
# Choose a known, available .i2p service; names may need address-book bootstrap.
curl --max-time 90 --proxy http://192.168.77.1:4444 http://stats.i2p/
# No public outproxy is configured, so this must not yield an ordinary
# example.org response through I2P (an I2P proxy error is normal):
curl --max-time 20 --proxy http://192.168.77.1:4444 http://example.org/
```

In **I2P-only** mode, a direct ordinary internet request must fail:

```sh
curl --noproxy '*' --max-time 10 https://example.org/
dig +time=3 +tries=1 @8.8.8.8 example.org A
```

To prove the kill switch, temporarily stop the overlay(s) on the Pi, then repeat the previously successful client checks:

```sh
sudo darkportal stop
# From the client: both ordinary TCP and explicit proxy requests should fail;
# direct DNS/UDP/IPv6 must remain blocked.
sudo darkportal start
```

Repeat after a reboot and with the uplink unplugged (using a local console). Do not trust the gateway with sensitive traffic until the normal-mode and failure-mode tests pass on your own hardware.

## 5. Switch modes and optionally choose Tor exit countries

```sh
sudo darkportal switch hybrid
sudo darkportal switch i2p
sudo darkportal switch tor
```

In Tor modes, country selectors are optional, unrestricted by default. They are normalized and validated against ISO 3166-1 alpha-2 codes, and contradictory allow/block choices are rejected.

```sh
sudo darkportal switch tor --allow-exit-countries CA,US --block-exit-countries CN,RU
sudo darkportal switch hybrid --allow-exit-countries none --block-exit-countries GB
sudo darkportal switch tor --allow-exit-countries none --block-exit-countries none
```

The same flags work at installation and in offline previews. Lists persist across mode switches unless changed; they have no effect in I2P-only mode. Tor uses `ExitNodes` and `ExcludeExitNodes` for normal exit selection, and the installer requires the distro `tor-geoipdb` data for country rules. Unknown-country relays are excluded when country policy is active. `StrictNodes` applies to a different Tor option (`ExcludeNodes`), not these exit options, so the script does not misuse it.

These selectors concern Tor's classification of an Internet **exit relay**, not every Tor relay, not onion-service circuits, and not verified physical geography. Explicit Tor exit overrides and stale/inaccurate GeoIP data limit what can be inferred. A narrow selection can hurt availability and reduce your anonymity set. An unavailable allowed country should mean browsing stops working, not ordinary routing. Use the unrestricted default if you don't need exit-country control.

## 6. Stop, recover and remove

```sh
sudo darkportal stop       # stop proxy services; firewall + AP/DHCP stay up
sudo darkportal start      # restore selected mode
sudo darkportal status     # inspect rules, services and forwarding sysctls
```

If a configuration or proxy fails, the installed guard remains in place and kernel IPv4/IPv6 forwarding remains disabled. The command reports the failed operation; inspect the units and logs instead of setting up alternative NAT. Never manually enable IP forwarding as a "fix". AP activation is gated on the firewall and mismatched LAN addresses or missing dependencies fail preflight. A managed-mode switch can briefly disconnect Wi-Fi clients.

For an intentionally unprotected, decommissioned device, use:

```sh
sudo darkportal remove --release
```

This stops managed services and the AP (if created), removes the project-specific firewall tables, unit files, AP profile and project configuration. It **does not restore prior system-wide networking settings or turn forwarding back on**. A manually configured wired LAN/uplink stays unchanged. Tor/I2P state directories and the installed helper/launcher remain for investigation; if you want to remove identity state, review `/var/lib/darkportal-tor`, `/var/lib/darkportal-i2pd`, `/var/lib/darkportal-dhcp` and remove it yourself only after understanding the consequences. Stock OS packages/services are not uninstalled. Do not delete other firewall tables.

If a first install was interrupted before configuration files were saved, inspect `sudo nft list table inet darkportal_guard` and `sudo nft list table ip darkportal_nat` using the console. Do not blindly reinstall over existing tables. Retain protection until you can either recover the installation or deliberately decommission it. Avoid GUI "internet connection sharing", Docker, firewalld, UFW, bridge managers or any other service which modifies forwarding or flushes nftables. Changing the client interface or LAN address requires removing/reinstalling the project from the console.

## Security model and limits

- The nftables guard blocks **all forwarded packets** to/from the protected LAN (IPv4 and IPv6); only the explicitly allowed local services can accept LAN packets. Tor-mode NAT intercepts supported TCP and UDP/53 IPv4 traffic into local Tor sockets; I2P-only mode has no redirection. The guard refuses spoofed non-LAN IPv4 source addresses, isolates management services on the Pi from the LAN and blocks proxy access from other interfaces. Kernel forwarding is disabled and persisted independently of the guard.
- The script only manages its two named tables, not the entire system firewall. Loads replace both tables in one nftables batch. Other administrators or software can still break your configuration. A separate input firewall may prevent the permitted services from working. Root access, kernel compromise, a malicious Pi, rogue AP, compromised client, app-level identifiers, peer-to-peer LAN paths outside the Pi and alternate device connections are outside its security boundary. Wi-Fi client isolation is requested, but driver support varies.
- No logging of proxied URLs or DNS queries is explicitly enabled. Firewall counters expose traffic volume; normal service journals, DHCP leases and router identity state remain on the Pi. Observe ordinary operational privacy precautions and protect the SD card.
- Tor exits may see plaintext application traffic. Use HTTPS and trusted software. Browser fingerprinting, cookies, user logins, DNS-over-HTTPS provider visibility and WebRTC/app disclosures are not prevented merely by routing TCP through Tor. Tor Browser provides browser-level protections a transparent gateway doesn't reproduce (see Tor's [staying anonymous guidance](https://support.torproject.org/faq/staying-anonymous/)); use it in its normal, supported configuration when anonymity is important. The project does not guarantee anonymity, conceal the use of Tor/I2P from your ISP, or protect devices that use another route.
- I2P-only intentionally supports an explicit HTTP application proxy without configured clearnet outproxies, no public internet TCP gateway. Other I2P protocols require deliberately configured application tunnels, not blanket packet forwarding.

## Development and verification

Run non-mutating unit tests and distro daemon configuration checks:

```sh
python3 -m unittest discover -s tests -p 'test_*.py' -v
bash -n darkportal
shellcheck darkportal tests/netns.sh tests/config.sh
tests/config.sh
```

On a disposable Linux VM with root and network namespace support, run the real nftables regression suite:

```sh
sudo tests/netns.sh
```

This creates a fresh isolated network namespace with separate synthetic client and upstream namespaces, no physical interface, and local fixture sockets. It verifies normal Tor-style interception, DNS interception, blocked UDP, TCP/53, IPv6, unauthorized proxy access, I2P-only policy, hybrid policy, idempotent ruleset loading and blocked traffic after fixture proxy failure. It tests packet paths, not Tor/I2P circuit anonymity or actual Wi-Fi drivers. The repository includes CI configuration to run these tests in an appropriately privileged runner.

**Validation at the time of reconstruction:** Bash/ShellCheck and ten unit tests passed, including an offline rule-text model of 51 mode/packet cases and a second pass simulating proxy failure; the model is not a kernel emulator. NetworkManager nmcli 1.52.1 accepted and round-tripped the AP keyfile offline (manual IPv4, disabled IPv6, WPA2 and AP isolation preserved). Tor 0.4.9.15 accepted unrestricted and country-policy configurations. dnsmasq 2.91 accepted the DHCP-only configuration. i2pd 2.56.0 parsed the config and began initialization inside a disposable network namespace without internet access (bootstrap naturally could not complete). Upstream v2.56.0 [configuration source](https://github.com/PurpleI2P/i2pd/blob/2.56.0/libi2pd/Config.cpp) and [HTTP proxy source](https://github.com/PurpleI2P/i2pd/blob/2.56.0/libi2pd_client/HTTPProxy.cpp) explicitly reject non-I2P destinations when the outproxy URL is empty. The build sandbox refused netlink access even in a disposable namespace; the real nftables packet-path suite therefore could not run there. No real Raspberry Pi or Wi-Fi adapter was available for hardware testing. This is a reviewable implementation, **not a claim of hardware or end-to-end anonymity certification**. The checks in Section 4 are essential before use.

## Notes and upstream documentation

This is a modern reconstruction of an earlier project concept; no historical source or commit history was available to restore.

- [Tor configuration manual](https://manpages.debian.org/trixie/tor/torrc.5.en.html)
- [i2pd configuration documentation](https://i2pd.readthedocs.io/en/latest/user-guide/configuration/)
- [Raspberry Pi network configuration](https://www.raspberrypi.com/documentation/computers/configuration.html)
- [NetworkManager Wi-Fi settings](https://networkmanager.dev/docs/api/latest/settings-802-11-wireless.html)
- [NetworkManager keyfile settings](https://networkmanager.dev/docs/api/latest/nm-settings-keyfile.html)
- [dnsmasq manual](https://thekelleys.org.uk/dnsmasq/docs/dnsmasq-man.html)
- [nftables documentation](https://wiki.nftables.org/)

No license is asserted by this reconstruction. See the repository owner's eventual license decision before redistributing or incorporating the code elsewhere.
