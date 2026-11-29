# SPDX-License-Identifier: GPL-2.0-only
"""emuctl console-shutdown as a guest's stop_command, end to end: a real
Supervisor, the fake emulator in --unix mode, and the command run by the
supervisor as it would be on a host."""
import argparse
import os
import sys

import pytest

from emuctl import consoleshutdown

PW = "s3cret-root"
SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")


def stop_conf(timeout=20):
    return (f"stop_command = {sys.executable} -m emuctl.cli console-shutdown "
            f"--timeout {timeout}\n"
            f"env = ROOT_PASSWORD={PW} PYTHONPATH={SRC}\n")


def log_in(g, user, password):
    """Someone logs in on the console through the broker, and stays."""
    import time
    c = g.client()
    seen = b""
    for text, want in (("", b"login:"), (user, b"Password:"), (password, b"$ " if user != "root"
                                                                    else b"# ")):
        c.sendall(text.encode() + b"\r")
        deadline = time.time() + 5
        while want not in seen and time.time() < deadline:
            seen += c.recv(4096)
        assert want in seen, seen[-200:]
        seen = b""
    c.close()


@pytest.mark.parametrize("state", [None, "root", "user"])
def test_shuts_down_from_any_console_state(guest, state):
    g = guest(fake_args=f"--self-boot --unix {PW}", extra=stop_conf()).start()
    g.wait_state("ready")
    if state:
        log_in(g, state, PW if state == "root" else "anything")
    g.stop()
    log = g.console()
    assert b"system halted" in log, log[-400:]
    assert PW.encode() not in log                       # the password is never logged
    assert g.state() == "down"


def test_a_wrong_password_gives_up(guest, capfd):
    g = guest(fake_args="--self-boot --unix not-the-password", extra=stop_conf(8)).start()
    g.wait_state("ready")
    g.stop()
    assert b"system halted" not in g.console()
    assert "the login was refused" in capfd.readouterr().out


def test_it_needs_the_broker_the_supervisor_names():
    p = argparse.ArgumentParser()
    consoleshutdown.add_parser(p.add_subparsers())
    assert consoleshutdown.main(p.parse_args(["console-shutdown"]), environ={}) == 2


# --- the same logic in this process, against the fake console over a socket pair ---

def drive(start_as=None, password=PW, attempt_pw=PW, cmd="init 5"):
    import importlib.util
    import socket
    import threading
    import time
    spec = importlib.util.spec_from_file_location(
        "fake_emulator", os.path.join(os.path.dirname(__file__), "fake_emulator.py"))
    fake = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fake)
    a, b = socket.socketpair()
    args = argparse.Namespace(unix=password)
    t = threading.Thread(target=fake.unix_shell, args=(b, args), daemon=True)
    t.start()
    con = consoleshutdown.Console(a)
    if start_as:                                   # someone logged in first
        for text in ("", start_as, attempt_pw if start_as == "root" else "x"):
            a.sendall(text.encode() + b"\r")
            time.sleep(0.2)
        con.settle(time.time() + 3)
    ok = consoleshutdown.shut_down(con, "root", attempt_pw, cmd, time.time() + 20)
    con.settle(time.time() + 3)
    a.close()
    return ok, con.buf


@pytest.mark.parametrize("start_as", [None, "root", "user"])
def test_the_logic_from_each_state(start_as, monkeypatch):
    monkeypatch.setattr(consoleshutdown, "SETTLE", 0.3)
    ok, buf = drive(start_as)
    assert ok and b"system halted" in buf


def test_the_logic_gives_up_on_a_wrong_password(monkeypatch):
    monkeypatch.setattr(consoleshutdown, "SETTLE", 0.3)
    ok, buf = drive(attempt_pw="wrong")
    assert not ok and b"Login incorrect" in buf


def test_last_line_ignores_trailing_blank_lines():
    assert consoleshutdown.last_line(b"one\r\nfake login: \r\n\r\n") == b"fake login: "


def test_main_refuses_without_a_password_and_reports_an_unreachable_console():
    import socket
    p = argparse.ArgumentParser()
    consoleshutdown.add_parser(p.add_subparsers())
    a = p.parse_args(["console-shutdown"])
    env = {"EMUCTL_BROKER_HOST": "127.0.0.1", "EMUCTL_BROKER_PORT": "1"}
    assert consoleshutdown.main(a, environ=env) == 2            # ROOT_PASSWORD unset
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()                                                   # nothing listens there now
    env = {"EMUCTL_BROKER_HOST": "127.0.0.1", "EMUCTL_BROKER_PORT": str(port),
           "ROOT_PASSWORD": "x"}
    assert consoleshutdown.main(a, environ=env) == 1


def test_at_a_firmware_prompt_it_types_nothing_but_enter_and_gives_up(monkeypatch):
    import socket
    import threading
    import time
    monkeypatch.setattr(consoleshutdown, "SETTLE", 0.2)
    a, b = socket.socketpair()
    typed = []

    def firmware():
        b.settimeout(0.2)
        b.sendall(b"\r\n>>> ")
        while True:
            try:
                d = b.recv(1024)
            except socket.timeout:
                continue
            except OSError:
                return
            if not d:
                return
            typed.append(d)
            try:
                b.sendall(b"\r\n>>> ")
            except OSError:                         # the client has gone
                return
    threading.Thread(target=firmware, daemon=True).start()
    ok = consoleshutdown.shut_down(consoleshutdown.Console(a), "root", "pw", "init 5",
                                   time.time() + 4)
    a.close()
    assert not ok and typed and set(typed) == {b"\r"}       # only Enter, never `exit`


# --- telnet negotiation ---

def test_negotiation_accepts_echo_and_sga_and_refuses_the_rest():
    n = consoleshutdown.Negotiator()
    IAC, WILL, WONT, DO, DONT, SB, SE = 255, 251, 252, 253, 254, 250, 240
    text, reply = n.feed(bytes([IAC, DO, 24, IAC, WILL, 1, IAC, WILL, 3, IAC, WILL, 34])
                         + b"login: ")
    assert text == b"login: "
    assert reply == bytes([IAC, WONT, 24, IAC, DO, 1, IAC, DO, 3, IAC, DONT, 34])
    # The same question again, and acknowledgements, get no answer: no loop.
    assert n.feed(bytes([IAC, DO, 24, IAC, WONT, 5, IAC, DONT, 6])) == (b"", b"")
    # A subnegotiation is dropped whole; an escaped 0xFF is text. Split reads keep state.
    assert n.feed(bytes([IAC, SB, 24, 1, IAC])) == (b"", b"")
    assert n.feed(bytes([SE, IAC, IAC]) + b"#") == (b"\xff#", b"")


def test_main_wants_host_and_port_for_telnet():
    p = argparse.ArgumentParser()
    consoleshutdown.add_parser(p.add_subparsers())
    a = p.parse_args(["console-shutdown", "--telnet", "nohost"])
    assert consoleshutdown.main(a, environ={"ROOT_PASSWORD": "x"}) == 2


def test_main_over_telnet_logs_in_shuts_down_and_waits_for_the_close(monkeypatch, capsys):
    import importlib.util
    import socket
    import threading
    monkeypatch.setattr(consoleshutdown, "SETTLE", 0.3)
    spec = importlib.util.spec_from_file_location(
        "fake_emulator", os.path.join(os.path.dirname(__file__), "fake_emulator.py"))
    fake = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fake)
    ls = socket.socket()
    ls.bind(("127.0.0.1", 0))
    ls.listen(1)
    port = ls.getsockname()[1]
    answers = []

    class Telnetd:
        """A telnet server in front of the fake Unix login: asks for the
        terminal type, keeps the client's answer, passes typed text through."""
        def __init__(self, con):
            self.con, self.sendall, self.settimeout = con, con.sendall, con.settimeout

        def recv(self, n):
            got = d = self.con.recv(n)
            while b"\xff" in d:                     # answers can share a read with text
                i = d.index(b"\xff")
                answers.append(d[i:i + 3])
                d = d[:i] + d[i + 3:]
            if got and not d:
                raise socket.timeout()              # only answers: nothing typed
            return d.replace(b"\r\n", b"\r")     # NVT Enter is one CR

    def serve():
        con = ls.accept()[0]
        con.sendall(bytes([255, 253, 24, 255, 251, 1]))          # DO TTYPE, WILL ECHO
        fake.unix_shell(Telnetd(con), argparse.Namespace(unix=PW), on_halt=con.close)
    threading.Thread(target=serve, daemon=True).start()
    p = argparse.ArgumentParser()
    consoleshutdown.add_parser(p.add_subparsers())
    a = p.parse_args(["console-shutdown", "--telnet", f"127.0.0.1:{port}", "--timeout", "15"])
    assert consoleshutdown.main(a, environ={"ROOT_PASSWORD": PW}) == 0
    ls.close()
    out = capsys.readouterr().out
    assert "at a root prompt: init 5" in out and "the guest closed the session" in out
    assert bytes([255, 252, 24]) in answers and bytes([255, 253, 1]) in answers
