#!/usr/bin/env python3
"""Assert controlled test traffic reaches the intended fixture, or is blocked."""
import socket
import sys

host, transport, port, expected = sys.argv[1:]
family = socket.AF_INET6 if ":" in host else socket.AF_INET
with socket.socket(family, socket.SOCK_STREAM if transport == "tcp" else socket.SOCK_DGRAM) as s:
    s.settimeout(1.5 if expected == "BLOCKED" else 5.0)
    try:
        if transport == "tcp":
            s.connect((host, int(port)))
            if expected == "BLOCKED":
                raise AssertionError(f"unexpected TCP connection to {host}:{port}")
        else:
            s.connect((host, int(port)))
            s.send(b"probe")
        reply = s.recv(2048).decode()
    except OSError:
        if expected != "BLOCKED":
            raise
        print(f"PASS {transport} {host}:{port} blocked")
    else:
        if reply != expected:
            raise AssertionError(f"{transport} {host}:{port}: expected {expected}, got {reply!r}")
        print(f"PASS {transport} {host}:{port} -> {reply}")
