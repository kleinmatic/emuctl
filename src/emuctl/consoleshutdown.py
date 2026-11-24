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


def log(msg):
    sys.stdout.write(f"console-shutdown: {msg}\n")
    sys.stdout.flush()


class Console:
    def __init__(self, sock):
        self.sock, self.state, self.buf = sock, 0, b""
        sock.settimeout(0.2)

    def send(self, text):
        self.sock.sendall(text.encode() + b"\r")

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
            clean, self.state = strip_telnet(d, self.state)
            got += clean
            quiet_since = time.time()
        self.buf = (self.buf + got)[-2000:]
        return got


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
            con.sock.sendall(password.encode() + b"\r")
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
    host, port = env.get("EMUCTL_BROKER_HOST"), env.get("EMUCTL_BROKER_PORT")
    if not host or not port:
        log("EMUCTL_BROKER_HOST/PORT are not set: run it as a guest's stop_command")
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
    try:
        ok = shut_down(Console(sock), args.user, password, args.command,
                       time.time() + args.timeout)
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
    return s
