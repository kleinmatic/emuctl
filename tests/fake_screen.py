#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""A stand-in for an emulator with no serial console, such as 86Box.

    fake_screen.py [--hup-only] [--needs PATH] [--die-after S]
                   [--telnet PORT --unix PASSWORD]

Runs until signalled. --hup-only ignores SIGTERM and SIGINT and exits on
SIGHUP, as 86Box does. --needs exits 3 at once unless PATH exists (the X
server it would draw on). --die-after exits 3 after that many seconds.

--telnet runs the guest's own telnet server on PORT, with fake_emulator's
Unix login behind it. Like BSD telnetd it asks for the terminal type and waits
for an answer before the login prompt. After `init 5` the guest halts, and the
emulator exits 0 a moment later, as QEMU does for SunOS.
"""
import argparse
import os
import signal
import sys
import time

ap = argparse.ArgumentParser()
ap.add_argument("--hup-only", action="store_true")
ap.add_argument("--needs")
ap.add_argument("--die-after", type=float)
ap.add_argument("--telnet", type=int)
ap.add_argument("--unix")
args = ap.parse_args()
if args.needs and not os.path.exists(args.needs):
    print(f"fake_screen: cannot open display {args.needs}", flush=True)
    sys.exit(3)
quit_ = lambda *_: sys.exit(0)                       # noqa: E731
if args.hup_only:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    signal.signal(signal.SIGINT, signal.SIG_IGN)
else:
    signal.signal(signal.SIGTERM, quit_)
signal.signal(signal.SIGHUP, quit_)


def telnet_server(port):
    import socket
    import threading

    from fake_emulator import unix_shell
    IAC, WILL, WONT, DO = 0xFF, 0xFB, 0xFC, 0xFD

    class Stripped:
        """The connection, with the client's telnet commands taken out."""
        def __init__(self, con):
            self.con, self.sendall, self.settimeout = con, con.sendall, con.settimeout

        def recv(self, n):
            d, out, skip = self.con.recv(n), bytearray(), 0
            for b in d:
                if skip:
                    skip -= 1
                elif b == IAC:
                    skip = 2
                else:
                    out.append(b)
            if d and not out:
                raise socket.timeout()              # only telnet commands: nothing typed
            return bytes(out).replace(b"\r\n", b"\r")     # telnetd: NVT Enter is one CR

    def halted(con):
        con.close()
        threading.Timer(0.5, lambda: os._exit(0)).start()   # QEMU quits once SunOS halts

    ls = socket.socket()
    ls.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    ls.bind(("127.0.0.1", port))
    ls.listen(2)
    while True:
        con = ls.accept()[0]
        con.sendall(bytes([IAC, DO, 24, IAC, WILL, 1, IAC, WILL, 3]))
        got, deadline = b"", time.time() + 5
        con.settimeout(0.2)
        while bytes([IAC, WONT, 24]) not in got and time.time() < deadline:
            try:
                got += con.recv(64)
            except socket.timeout:
                pass
        if bytes([IAC, WONT, 24]) not in got:
            con.close()                                     # never answered: no login
            continue
        unix_shell(Stripped(con), args, on_halt=lambda c=con: halted(c))


if args.telnet:
    import threading
    threading.Thread(target=telnet_server, args=(args.telnet,), daemon=True).start()
started = time.time()
while True:
    time.sleep(0.05)
    if args.die_after and time.time() - started > args.die_after:
        sys.exit(3)
