#!/usr/bin/env bash
# Real nftables integration in a fresh network namespace. No public network or host changes.
set -Eeuo pipefail
REPO=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
[[ $EUID == 0 ]] || { echo 'Run with sudo on a disposable Debian/Ubuntu test VM.' >&2; exit 1; }
if [[ ${1:-} != --inside ]]; then
  export DP_ORIGIN_NETNS
  DP_ORIGIN_NETNS=$(readlink /proc/self/ns/net)
  exec unshare --net --mount --propagation private -- "$0" --inside
fi
[[ -n ${DP_ORIGIN_NETNS:-} && $(readlink /proc/self/ns/net) != "$DP_ORIGIN_NETNS" ]] ||
  { echo 'Refusing to run outside a new network namespace.' >&2; exit 1; }
for cmd in ip nft sysctl python3; do command -v "$cmd" >/dev/null; done
TEMP=$(mktemp -d)
CLIENT=dp-client-$$
UPSTREAM=dp-up-$$
proxy_pid=''
upstream_pid=''
cleanup() {
  [[ -z $proxy_pid ]] || kill "$proxy_pid" 2>/dev/null || true
  [[ -z $upstream_pid ]] || kill "$upstream_pid" 2>/dev/null || true
  ip netns del "$CLIENT" 2>/dev/null || true
  ip netns del "$UPSTREAM" 2>/dev/null || true
  rm -rf -- "$TEMP"
}
trap cleanup EXIT
ip netns add "$CLIENT"
ip netns add "$UPSTREAM"
ip link set lo up
ip link add dp-lan type veth peer name c-lan
ip link add dp-wan type veth peer name u-wan
ip link set c-lan netns "$CLIENT"
ip link set u-wan netns "$UPSTREAM"
# Explicit IPv6 interface state for independent, repeatable controls. Do not
# depend on inherited runner defaults, RA, link-local DAD or neighbor timing.
for dev in dp-lan dp-wan; do
  sysctl -w "net.ipv6.conf.$dev.disable_ipv6=0" "net.ipv6.conf.$dev.accept_dad=0" \
    "net.ipv6.conf.$dev.accept_ra=0" >/dev/null
done
ip netns exec "$CLIENT" sysctl -w net.ipv6.conf.c-lan.disable_ipv6=0 \
  net.ipv6.conf.c-lan.accept_dad=0 net.ipv6.conf.c-lan.accept_ra=0 >/dev/null
ip netns exec "$UPSTREAM" sysctl -w net.ipv6.conf.u-wan.disable_ipv6=0 \
  net.ipv6.conf.u-wan.accept_dad=0 net.ipv6.conf.u-wan.accept_ra=0 >/dev/null
ip addr add 192.168.77.1/24 dev dp-lan
ip addr add 198.18.0.1/30 dev dp-wan
ip -6 addr add fd00:77::1/64 dev dp-lan nodad
ip -6 addr add fd00:78::1/64 dev dp-wan nodad
ip link set dp-lan up
ip link set dp-wan up
ip -n "$CLIENT" link set lo up
ip -n "$CLIENT" addr add 192.168.77.2/24 dev c-lan
ip -n "$CLIENT" -6 addr add fd00:77::2/64 dev c-lan nodad
ip -n "$CLIENT" link set c-lan up
ip -n "$CLIENT" route add default via 192.168.77.1
ip -n "$CLIENT" -6 route add default via fd00:77::1 dev c-lan
ip -n "$UPSTREAM" link set lo up
ip -n "$UPSTREAM" addr add 198.18.0.2/30 dev u-wan
ip -n "$UPSTREAM" -6 addr add fd00:78::2/64 dev u-wan nodad
ip -n "$UPSTREAM" link set u-wan up
ip -n "$UPSTREAM" route add 192.168.77.0/24 via 198.18.0.1
ip -n "$UPSTREAM" -6 route add fd00:77::/64 via fd00:78::1 dev u-wan
# Deliberately enable forwarding *only in the disposable network namespace*,
# proving the firewall catches leaks even when the kernel could route traffic.
sysctl -w net.ipv4.ip_forward=1 net.ipv6.conf.all.forwarding=1 \
  net.ipv6.conf.dp-lan.forwarding=1 net.ipv6.conf.dp-wan.forwarding=1 >/dev/null
# Pin each veth pair's IPv6 neighbors, isolating the routing test from the
# asynchronous neighbor-discovery and DAD timing of the CI runner.
mac() { "$@" | python3 -c 'import json,sys; print(json.load(sys.stdin)[0]["address"])'; }
gateway_lan_mac=$(mac ip -j link show dev dp-lan)
gateway_wan_mac=$(mac ip -j link show dev dp-wan)
client_mac=$(mac ip -j -n "$CLIENT" link show dev c-lan)
upstream_mac=$(mac ip -j -n "$UPSTREAM" link show dev u-wan)
ip -6 neigh replace fd00:77::2 lladdr "$client_mac" nud permanent dev dp-lan
ip -6 neigh replace fd00:78::2 lladdr "$upstream_mac" nud permanent dev dp-wan
ip -n "$CLIENT" -6 neigh replace fd00:77::1 lladdr "$gateway_lan_mac" nud permanent dev c-lan
ip -n "$UPSTREAM" -6 neigh replace fd00:78::1 lladdr "$gateway_wan_mac" nud permanent dev u-wan
python3 "$REPO/tests/fixture_server.py" 192.168.77.1,tcp,9040,TOR \
  192.168.77.1,udp,9053,DNS 192.168.77.1,tcp,4444,I2P >"$TEMP/proxy.log" 2>&1 &
proxy_pid=$!
ip netns exec "$UPSTREAM" python3 "$REPO/tests/fixture_server.py" \
  198.18.0.2,tcp,17890,DIRECT 198.18.0.2,tcp,53,DIRECT \
  198.18.0.2,udp,53,DIRECT 198.18.0.2,udp,443,DIRECT \
  fd00:78::2,tcp,17890,DIRECT >"$TEMP/up.log" 2>&1 &
upstream_pid=$!
for _ in {1..30}; do
  if grep -q READY "$TEMP/proxy.log" && grep -q READY "$TEMP/up.log"; then break; fi
  sleep 0.1
done
grep -q READY "$TEMP/proxy.log"; grep -q READY "$TEMP/up.log"
probe() { ip netns exec "$CLIENT" python3 "$REPO/tests/probe.py" "$@"; }
wan_probe() { ip netns exec "$UPSTREAM" python3 "$REPO/tests/probe.py" "$@"; }
load() {
  "$REPO/darkportal" render "$1" dp-lan 192.168.77.1/24 "$TEMP/$1" --ap TestLAN
  nft -c -f "$TEMP/$1/firewall.nft"
  nft -f "$TEMP/$1/firewall.nft"
  # A second load and a mode switch must be valid atomic replacements.
  nft -f "$TEMP/$1/firewall.nft"
}
echo 'Control: without guard, upstream fixtures must be reachable.'
probe 198.18.0.2 tcp 17890 DIRECT
probe 198.18.0.2 udp 53 DIRECT
if ! probe fd00:78::2 tcp 17890 DIRECT; then
  echo 'IPv6 control failed: gateway/client/upstream route and neighbor diagnostics' >&2
  ip -6 addr show; ip -6 route show; ip -6 neigh show
  sysctl net.ipv6.conf.all.forwarding net.ipv6.conf.dp-lan.forwarding net.ipv6.conf.dp-wan.forwarding
  ip -n "$CLIENT" -6 addr show; ip -n "$CLIENT" -6 route show; ip -n "$CLIENT" -6 neigh show
  ip -n "$UPSTREAM" -6 addr show; ip -n "$UPSTREAM" -6 route show; ip -n "$UPSTREAM" -6 neigh show
  exit 1
fi
echo 'Tor mode'
load tor
probe 198.18.0.2 tcp 17890 TOR
probe 198.18.0.2 udp 53 DNS
probe 192.168.77.1 udp 53 DNS
probe 198.18.0.2 tcp 53 BLOCKED
probe 198.18.0.2 udp 443 BLOCKED
probe fd00:78::2 tcp 17890 BLOCKED
probe 192.168.77.1 tcp 9040 BLOCKED
probe 192.168.77.1 tcp 4444 BLOCKED
wan_probe 192.168.77.1 tcp 9040 BLOCKED
echo 'I2P mode'
load i2p
probe 192.168.77.1 tcp 4444 I2P
probe 198.18.0.2 tcp 17890 BLOCKED
probe 198.18.0.2 udp 53 BLOCKED
probe 198.18.0.2 udp 443 BLOCKED
probe fd00:78::2 tcp 17890 BLOCKED
wan_probe 192.168.77.1 tcp 4444 BLOCKED
echo 'Hybrid mode'
load hybrid
probe 198.18.0.2 tcp 17890 TOR
probe 198.18.0.2 udp 53 DNS
probe 192.168.77.1 tcp 4444 I2P
probe 198.18.0.2 udp 443 BLOCKED
probe fd00:78::2 tcp 17890 BLOCKED
echo 'Proxy failure: upstream remains reachable from gateway, clients must not escape.'
kill "$proxy_pid"; wait "$proxy_pid" || true; proxy_pid=
probe 198.18.0.2 tcp 17890 BLOCKED
probe 198.18.0.2 udp 53 BLOCKED
probe 192.168.77.1 tcp 4444 BLOCKED
echo 'PASS isolated packet path regression tests'
