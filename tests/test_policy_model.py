"""Offline rule-text policy model. This is NOT a Linux/netfilter emulator."""
from dataclasses import dataclass, replace
import ipaddress
import shlex
import unittest
from test_render import module


@dataclass
class Packet:
    src: str
    dst: str
    proto: str
    port: int
    inp: str = "wlan0"
    out: str = "eth0"
    sport: int = 32768
    state: str = "new"
    dnat: bool = False


def extract_chains(rules):
    chains = {}
    chain = None
    for line in rules.splitlines():
        line = line.strip()
        if line.startswith("chain "):
            chain = line.split()[1]
            chains[chain] = []
        elif line == "}":
            chain = None
        elif chain is not None and line and not line.startswith(("type ", "#")):
            chains[chain].append(line)
    return chains


def decision(text, packet, gateway):
    # Only the expressions emitted by the renderer are supported; any added
    # unknown expression fails the test rather than being silently ignored.
    t = shlex.split(text)
    i = 0
    matches = True
    while i < len(t):
        key = t[i]
        i += 1
        if key in ("iifname", "oifname"):
            matches &= (packet.inp if key == "iifname" else packet.out) == t[i]
            i += 1
        elif key == "meta":
            actual = "ipv6" if ":" in packet.dst else "ipv4"
            if t[i] == "l4proto":
                actual = packet.proto
            elif t[i] != "nfproto":
                raise AssertionError(f"unsupported meta: {text}")
            matches &= actual == t[i+1]
            i += 2
        elif key == "ip":
            addr = packet.src if t[i] == "saddr" else packet.dst
            assert t[i] in ("saddr", "daddr")
            i += 1
            negate = t[i] == "!="
            i += int(negate)
            if t[i] == "{":
                end = t.index("}", i)
                targets = [x.rstrip(",") for x in t[i+1:end]]
                i = end + 1
            else:
                targets = [t[i]]
                i += 1
            hit = any(ipaddress.ip_address(addr) in ipaddress.ip_network(x, strict=False)
                      for x in targets)
            matches &= (":" not in addr) and (hit != negate)
        elif key in ("tcp", "udp"):
            assert t[i] in ("sport", "dport")
            actual = packet.sport if t[i] == "sport" else packet.port
            i += 1
            if t[i] == "{":
                end = t.index("}", i)
                ports = [int(x.rstrip(",")) for x in t[i+1:end]]
                i = end + 1
            else:
                ports = [int(t[i])]
                i += 1
            matches &= packet.proto == key and actual in ports
        elif key == "ct":
            if t[i:i+2] == ["status", "dnat"]:
                matches &= packet.dnat
            elif t[i] == "state":
                matches &= packet.state == t[i+1]
            else:
                raise AssertionError(f"unsupported conntrack: {text}")
            i += 2
        elif key == "fib":
            assert t[i:i+3] == ["daddr", "type", "local"]
            matches &= packet.dst == gateway
            i += 3
        elif key == "counter":
            pass
        elif key in ("accept", "drop", "return"):
            assert i == len(t)
            return key if matches else None
        elif key == "redirect":
            assert t[i] == "to" and i + 2 == len(t)
            return ("redirect", int(t[i+1][1:])) if matches else None
        else:
            raise AssertionError(f"unmodeled rule: {text}")
    raise AssertionError(f"rule does not end in a verdict: {text}")


def first_match(chain, packet, gateway):
    for line in chain:
        result = decision(line, packet, gateway)
        if result:
            return result
    return "accept"


def simulate(rules, packet, gateway, proxies_alive=True):
    chains = extract_chains(rules)
    if ":" not in packet.dst and ":" not in packet.src:
        result = first_match(chains["prerouting"], packet, gateway)
        if isinstance(result, tuple) and result[0] == "redirect":
            packet = replace(packet, dst=gateway, port=result[1], dnat=True)
    local = packet.dst in (gateway, "255.255.255.255")
    verdict = first_match(chains["input" if local else "forward"], packet, gateway)
    if verdict == "drop":
        return "blocked"
    if not local:
        return "DIRECT_LEAK"
    if packet.port == 67:
        return "dhcp"
    if not proxies_alive:
        return "blocked"
    return {9040: "tor", 9053: "tor-dns", 4444: "i2p"}.get(packet.port, "LOCAL_LEAK")


class PolicyModelTests(unittest.TestCase):
    def test_mode_and_failure_matrix(self):
        gateway = "192.168.77.1"
        def client(dst, proto, port, **kw):
            return Packet("192.168.77.2", dst, proto, port, **kw)
        for mode in ("tor", "i2p", "hybrid"):
            tor = mode in ("tor", "hybrid")
            i2p = mode in ("i2p", "hybrid")
            rules = module.firewall(module.configuration(mode, "wlan0", gateway + "/24", ap="Test"))
            cases = [
                (client("198.18.0.2", "tcp", 443), "tor" if tor else "blocked"),
                (client("8.8.8.8", "udp", 53), "tor-dns" if tor else "blocked"),
                (client(gateway, "udp", 53), "tor-dns" if tor else "blocked"),
                (client("8.8.8.8", "tcp", 53), "blocked"),
                (client("198.18.0.2", "udp", 443), "blocked"),
                (client("198.18.0.2", "icmp", 0), "blocked"),
                (Packet("fd00:77::2", "fd00:78::2", "tcp", 443), "blocked"),
                (Packet("fd00:77::2", "fd00:78::2", "udp", 53), "blocked"),
                (client(gateway, "tcp", 22), "blocked"),
                (client(gateway, "tcp", 9040), "blocked"),
                (client(gateway, "tcp", 4444), "i2p" if i2p else "blocked"),
                (Packet("198.18.0.2", gateway, "tcp", 4444, inp="eth0"), "blocked"),
                (Packet("198.18.0.2", gateway, "tcp", 9040, inp="eth0"), "blocked"),
                (Packet("198.18.0.2", gateway, "udp", 9053, inp="eth0"), "blocked"),
                (Packet("198.18.0.2", "192.168.77.2", "tcp", 443, inp="eth0", out="wlan0"), "blocked"),
                (Packet("203.0.113.2", "198.18.0.2", "tcp", 443), "blocked"),
                (Packet("0.0.0.0", "255.255.255.255", "udp", 67, sport=68), "dhcp"),
            ]
            for packet, expected in cases:
                with self.subTest(mode=mode, packet=packet):
                    self.assertEqual(simulate(rules, packet, gateway), expected)
                    failed = simulate(rules, packet, gateway, proxies_alive=False)
                    self.assertEqual(failed, "dhcp" if expected == "dhcp" else "blocked")


if __name__ == "__main__":
    unittest.main()
