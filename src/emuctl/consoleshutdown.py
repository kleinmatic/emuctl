# SPDX-License-Identifier: GPL-2.0-only
"""`emuctl console-shutdown`: shut a Unix guest down over its console, from
whatever state the console is in. For use as a guest's `stop_command`.

Stop stages type a fixed sequence, so they assume the console is at a login
prompt. If someone is logged in, they wait for a `login:` that never comes.
This reads the console the way a person would: it lets the output settle,
looks at the last line, and acts on it.

    login:  ->  log in as root (the password from an environment variable)
    #       ->  type the shutdown command, then exit 0
    $ or %  ->  type `exit` (someone's shell), and look again

It gives up (exit 1) on a refused login or when nothing it knows appears in
time. It reaches the console through the guest's broker, as the supervisor
tells every stop_command (EMUCTL_BROKER_HOST and EMUCTL_BROKER_PORT).

    stop_command = emuctl console-shutdown --command "init 5"

A guest with no serial console can be reached through its own telnet server
instead, with --telnet HOST:PORT. Then it answers the server's option
negotiation (refusing all but echo and suppress-go-ahead), and after typing the
command it waits for the guest to close the session. Pair it with
`exits_on_halt`, so emuctl waits for the emulator to quit once the guest halts.

    stop_command = emuctl console-shutdown --telnet 127.0.0.1:2326 --command "shutdown -h now"
"""
import os
import re
import socket
import sys
import time

from .telnet import strip_telnet

SETTLE = 1.0            # seconds of quiet before the console's last line is read
LOGIN = re.compile(rb"(login|Login):\s*$")
PASSWORD = re.compile(rb"(Password|password):\s*$")
ROOT = re.compile(rb"#\s*$")
SHELL = re.compile(rb"[$%]\s*$")        # not ">": firmware prompts end in >>>
REFUSED = re.compile(rb"Login incorrect|incorrect password|Sorry", re.I)

IAC, SB, SE = 0xFF, 0xFA, 0xF0
WILL, WONT, DO, DONT = 0xFB, 0xFC, 0xFD, 0xFE
ACCEPTED = (1, 3)                       # the server may echo and suppress go-ahead


class Negotiator:
    """The client side of telnet option negotiation, enough for a login. It
    agrees to the server echoing and suppressing go-ahead and refuses every
    other option, so the session stays a plain NVT. Each question gets one
    answer, which keeps two refusing ends from looping."""

    def __init__(self):
        self.st, self.verb, self.answered = 0, None, set()

    def feed(self, data):
        """Returns (text, reply): the data without telnet commands, and the
        bytes to send back."""
        out, reply = bytearray(), bytearray()
        for b in data:
            if self.st == 0:                        # text
                if b == IAC:
                    self.st = 1
                else:
                    out.append(b)
            elif self.st == 1:                      # after IAC
                if b == IAC:
                    out.append(IAC)
                    self.st = 0
                elif b in (WILL, WONT, DO, DONT):
                    self.verb, self.st = b, 2
                elif b == SB:
                    self.st = 3
                else:
                    self.st = 0
            elif self.st == 2:                      # the option of WILL/WONT/DO/DONT
                self.st = 0
                if (self.verb, b) in self.answered or self.verb in (WONT, DONT):
                    continue
                self.answered.add((self.verb, b))
                if self.verb == WILL:
                    reply += bytes([IAC, DO if b in ACCEPTED else DONT, b])
                else:
                    reply += bytes([IAC, WONT, b])
            elif self.st == 3:                      # inside a subnegotiation
                if b == IAC:
                    self.st = 4
            else:                                   # IAC inside a subnegotiation
                self.st = 0 if b == SE else 3
        return bytes(out), bytes(reply)


def log(msg):
    sys.stdout.write(f"console-shutdown: {msg}\n")
    sys.stdout.flush()


class Console:
    def __init__(self, sock, telnet=False):
        self.sock, self.state, self.buf = sock, 0, b""
        self.telnet = Negotiator() if telnet else None
        self.enter = b"\r\n" if telnet else b"\r"     # a telnet server wants NVT's CR LF
        sock.settimeout(0.2)

    def send(self, text):
        self.sock.sendall(text.encode() + self.enter)

    def settle(self, deadline):
        """Read until the console has been quiet for SETTLE seconds (or the
        deadline). Returns the text since the last call."""
        got, quiet_since = b"", time.time()
        while time.time() < deadline:
            try:
                d = self.sock.recv(4096)
            except socket.timeout:
                if time.time() - quiet_since >= SETTLE:
                    break
                continue
            if not d:
                raise ConnectionError("the console closed")
            if self.telnet:
                clean, reply = self.telnet.feed(d)
                if reply:
                    self.sock.sendall(reply)
            else:
                clean, self.state = strip_telnet(d, self.state)
            got += clean
            quiet_since = time.time()
        self.buf = (self.buf + got)[-2000:]
        return got

    def wait_closed(self, deadline):
        """True once the other end closes the connection."""
        try:
            while time.time() < deadline:
                self.settle(deadline)
        except ConnectionError:
            return True
        return False


def last_line(buf):
    text = buf.replace(b"\r", b"\n").rstrip(b"\n")
    lines = [ln for ln in text.split(b"\n") if ln.strip()] or [b""]
    return lines[-1]


def shut_down(con, user, password, command, deadline, tries=8):
    """Drive the console to `command` at a root prompt. True once it is typed."""
    con.send("")                                    # wake it: a fresh prompt
    logins = 0
    for _ in range(tries * 3):
        if time.time() >= deadline:
            break
        got = con.settle(deadline)
        line = last_line(con.buf)
        if REFUSED.search(got):
            log("the login was refused; check the password")
            return False
        if PASSWORD.search(line):
            if password is None:
                log("asked for a password, and none is set")
                return False
            con.sock.sendall(password.encode() + con.enter)
            continue
        if LOGIN.search(line):
            logins += 1
            if logins > tries:
                log("still at the login prompt after several tries")
                return False
            log(f"at the login prompt: logging in as {user}")
            con.send(user)
            continue
        if ROOT.search(line):
            log(f"at a root prompt: {command}")
            con.send(command)
            return True
        if SHELL.search(line):
            log("someone's shell is open on the console: logging it out")
            con.send("exit")
            continue
        con.send("")                                # unknown: ask for a prompt again
    log("no prompt it knows appeared in time; last line: "
        + last_line(con.buf).decode("latin-1", "replace")[-80:])
    return False


def main(args, environ=None):
    env = os.environ if environ is None else environ
    if args.telnet:
        host, _, port = args.telnet.rpartition(":")
        if not host or not port.isdigit():
            log(f"--telnet wants HOST:PORT, not {args.telnet!r}")
            return 2
    else:
        host, port = env.get("EMUCTL_BROKER_HOST"), env.get("EMUCTL_BROKER_PORT")
        if not host or not port:
            log("EMUCTL_BROKER_HOST/PORT are not set: run it as a guest's stop_command, "
                "or name a telnet server with --telnet")
            return 2
    password = env.get(args.password_env) if args.password_env else None
    if args.password_env and password is None:
        log(f"{args.password_env} is not set in the environment")
        return 2
    try:
        sock = socket.create_connection((host, int(port)), timeout=10)
    except OSError as exc:
        log(f"cannot reach the console on {host}:{port}: {exc}")
        return 1
    deadline = time.time() + args.timeout
    try:
        con = Console(sock, telnet=bool(args.telnet))
        ok = shut_down(con, args.user, password, args.command, deadline)
        if ok and args.telnet:
            # The session ends when the guest's shutdown stops its telnet server.
            if con.wait_closed(deadline):
                log("the guest closed the session")
            else:
                log("the session is still open; the command was typed")
    except (OSError, ConnectionError) as exc:
        log(f"lost the console: {exc}")
        ok = False
    finally:
        sock.close()
    return 0 if ok else 1


def add_parser(sub):
    s = sub.add_parser("console-shutdown",
                       help="shut a Unix guest down over its console, from any state "
                            "(for stop_command)")
    s.add_argument("--command", default="init 5",
                   help='typed at the root prompt (default "init 5")')
    s.add_argument("--user", default="root")
    s.add_argument("--password-env", default="ROOT_PASSWORD",
                   help="the environment variable holding the password (default "
                        "ROOT_PASSWORD; empty for none)")
    s.add_argument("--timeout", type=float, default=120)
    s.add_argument("--telnet", metavar="HOST:PORT",
                   help="log in through the guest's own telnet server, not its console "
                        "(for a guest with console = none)")
    return s
