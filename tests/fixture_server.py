#!/usr/bin/env python3
"""Socket fixtures inside disposable test namespaces, not Tor or I2P daemons."""
import selectors
import socket
import sys

# address, transport, port, response label, repeated.
selector = selectors.DefaultSelector()
for arg in sys.argv[1:]:
    host, proto, port, label = arg.split(",")
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    s = socket.socket(family, socket.SOCK_STREAM if proto == "tcp" else socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if family == socket.AF_INET6:
        s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
    s.bind((host, int(port)))
    if proto == "tcp":
        s.listen(16)
    selector.register(s, selectors.EVENT_READ, (proto, label.encode()))
print("READY", flush=True)
while True:
    for key, _ in selector.select():
        sock = key.fileobj
        proto, label = key.data
        if proto == "tcp":
            connection, _ = sock.accept()
            with connection:
                connection.sendall(label)
        else:
            _, address = sock.recvfrom(2048)
            sock.sendto(label, address)
