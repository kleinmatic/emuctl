# SPDX-License-Identifier: GPL-2.0-only
"""The front panel: QMP, parsing a reading, the watcher, the reading files."""
import json
import os
import socket
import threading

import pytest

from emuctl import panel
from emuctl.config import parse_config
from emuctl.state import clear_panel, read_panel, write_panel

LEMU = 'panel: code "553", disk light on, disk ops 1239'


class FakeQmp:
    """A QMP server on a Unix socket that answers from a dict of replies."""

    def __init__(self, path, replies, greeting=True):
        self.path, self.replies, self.greeting = path, replies, greeting
        self.calls = []
        self.ls = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.ls.bind(path)
        self.ls.listen(4)
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                c, _ = self.ls.accept()
            except OSError:
                return
            threading.Thread(target=self.client, args=(c,), daemon=True).start()

    def client(self, c):
        f = c.makefile("rwb")
        f.write(b'{"QMP": {"version": {}}}\n' if self.greeting else b'{"hello": 1}\n')
        f.flush()
        for line in f:
            cmd = json.loads(line)["execute"]
            self.calls.append(cmd)
            reply = self.replies.get(cmd, {"error": {"desc": f"no {cmd}"}})
            if callable(reply):
                reply = reply()
            f.write(b'{"event": "SOMETHING"}\n')       # events come between replies
            f.write(json.dumps(reply).encode() + b"\n")
            f.flush()

    def close(self):
        self.ls.close()


def blockstats(ops):
    return {"return": [{"device": "hd0", "stats": {"rd_operations": ops, "wr_operations": 1}},
                       {"device": "cd0", "stats": {}}]}


@pytest.fixture
def sock(tmp_path):
    return str(tmp_path / "p.qmp")


def test_disk_ops_and_panel_status():
    assert panel.disk_ops(blockstats(5)["return"]) == 6
    assert panel.disk_ops(None) == 0
    assert panel.panel_status({"device-status": ["other: 7", LEMU]}) == ("553", True)
    blank = 'panel: code "   ", disk light off'
    assert panel.panel_status({"device-status": [blank]}) == ("   ", False)
    assert panel.panel_status({"device-status": ["panel: disk light off"]}) == (None, False)
    assert panel.panel_status({"device-status": []}) == (None, None)
    assert panel.panel_status(None) == (None, None)


def test_reader_lemu(sock):
    ops = iter([10, 10, 12])
    srv = FakeQmp(sock, {"qmp_capabilities": {"return": {}},
                         "query-blockstats": lambda: blockstats(next(ops)),
                         "vm-info": {"return": {"device-status": [LEMU.replace("on", "off")]}}})
    r = panel.Reader(sock)
    assert r.read() == {"code": "553", "disk": False}     # the first reading has nothing to compare
    assert r.read() == {"code": "553", "disk": False}
    assert r.read() == {"code": "553", "disk": True}      # operations moved: the light comes on
    r.close()
    srv.close()


def test_reader_plain_qemu_asks_vm_info_once(sock):
    srv = FakeQmp(sock, {"qmp_capabilities": {"return": {}}, "query-blockstats": blockstats(3)})
    r = panel.Reader(sock)
    assert r.read() == {"code": None, "disk": False}
    assert r.read() == {"code": None, "disk": False}
    assert srv.calls.count("vm-info") == 1
    r.close()
    srv.close()


def test_reader_no_socket_then_reconnects(sock):
    r = panel.Reader(sock)
    assert r.read() is None
    srv = FakeQmp(sock, {"qmp_capabilities": {"return": {}}, "query-blockstats": blockstats(1),
                         "vm-info": {"return": {"device-status": [LEMU]}}})
    assert r.read() == {"code": "553", "disk": True}      # the light as the machine sets it
    r.close()
    srv.close()


def test_not_a_qmp_socket(sock):
    srv = FakeQmp(sock, {}, greeting=False)
    with pytest.raises(panel.QmpError, match="not a QMP"):
        panel.Qmp(sock)
    assert panel.Reader(sock).read() is None
    srv.close()


def test_qmp_closed_and_garbage(sock):
    ls = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    ls.bind(sock)
    ls.listen(2)

    def serve(payload):
        c, _ = ls.accept()
        c.sendall(payload)
        c.close()
    for payload, match in ((b"", "closed"), (b"not json\n", "not JSON")):
        t = threading.Thread(target=serve, args=(payload,))
        t.start()
        with pytest.raises(panel.QmpError, match=match):
            panel.Qmp(sock)
        t.join()
    ls.close()


def test_watch_publishes_changes_only():
    readings = iter([{"code": "1", "disk": False}, {"code": "1", "disk": False}, None,
                     {"code": "2", "disk": True}])
    seen, waits, left = [], [], [4]

    class R:
        closed = False

        def read(self):
            return next(readings)

        def close(self):
            R.closed = True

    def running():
        left[0] -= 1
        return left[0] >= 0
    panel.watch("x", running, seen.append, every=0.25, retry=2, sleep=waits.append, reader=R())
    assert seen == [{"code": "1", "disk": False}, None, {"code": "2", "disk": True}]
    assert waits == [0.25, 0.25, 2, 0.25]
    assert R.closed


def test_reading_files(tmp_path):
    run = str(tmp_path)
    assert read_panel(run, "g1") == (None, None)
    write_panel(run, "g1", {"code": "553", "disk": True})
    reading, mtime = read_panel(run, "g1")
    assert reading == {"code": "553", "disk": True} and mtime
    assert os.path.exists(os.path.join(run, "panel", "g1.json"))
    write_panel(run, "g1", None)
    assert read_panel(run, "g1")[0] is None
    clear_panel(run, "g1")
    clear_panel(run, "g1")
    assert read_panel(run, "g1") == (None, None)


def test_conf_key():
    base = ("name = g1\nworkdir = /srv/g1\ncommand = qemu-system-ppc\ndisks = d.img\n"
            "serials = 1\nbroker = 2\nready = login:\n")
    assert parse_config(base).panel is None
    assert parse_config(base + "panel = panel.qmp\n").panel == "/srv/g1/panel.qmp"
    assert parse_config(base + "panel = /run/x.qmp\n").unknown == []


def test_reading_files_are_read_carefully(tmp_path):
    run = str(tmp_path)
    write_panel(run, "g1", {"code": "1", "disk": False})
    d = tmp_path / "panel"
    secret = tmp_path / "secret.json"
    secret.write_text('{"reading": "from somewhere else"}')
    os.symlink(secret, d / "g2.json")
    (d / "g3.json").write_text('{"reading": "' + "x" * 5000 + '"}')
    os.mkdir(d / "g4.json")
    (d / "g5.json").write_text("[1, 2]")
    for name in ("g2", "g3", "g4", "g5"):
        assert read_panel(run, name) == (None, None)
    assert read_panel(run, "g1")[0] == {"code": "1", "disk": False}


def test_ocp_reader(tmp_path):
    out = tmp_path / "g1.out"
    out.write_bytes(b"%%DPR-I-OCP: OCP message: [from last run   ]\n")
    r = panel.OcpReader(str(out), out.stat().st_size)
    assert r.read() == {"text": None}                   # nothing yet from this run
    with open(out, "ab") as fh:
        fh.write(b"0%....90%..%%DPR-I-OCP: OCP message: [testing memory  ]\n"
                 b"%%DPR-I-OCP: OCP message: [probe I/O\x07subs]\n%%DPR-I-OCP: OCP mess")
    assert r.read() == {"text": "probe I/O subs"}       # the last whole line; no control chars
    with open(out, "ab") as fh:
        fh.write(b"age: [SRM V7.3-1      ]\nP00>>>")
    assert r.read() == {"text": "SRM V7.3-1      "}
    assert r.read() == {"text": "SRM V7.3-1      "}     # kept while nothing new comes
    r.close()
    assert panel.OcpReader(str(tmp_path / "none.out")).read() is None


def test_conf_key_es40():
    base = ("name = g1\nworkdir = /srv/g1\ncommand = es40\ndisks = d.img\n"
            "serials = 1\nbroker = 2\nready = P00>>>\n")
    assert parse_config(base + "panel = es40\n").panel == "es40"
