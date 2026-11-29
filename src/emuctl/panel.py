# SPDX-License-Identifier: GPL-2.0-only
"""A guest's front panel: its disk light and status code, read from the emulator.

QEMU only. The guest's command opens a QMP socket for emuctl alone
(`-qmp unix:<path>,server=on,wait=off`), and `panel = <path>` names it. Any
QEMU answers query-blockstats, which gives the disk light. LEMU also answers
vm-info, whose device-status lists what a machine's own panel shows, such as
the 40P's (`-M 40p,panel=on`):  panel: code "553", disk light on, disk ops 1239

es40 has no QMP: `panel = es40` reads the text SRM writes to the ES40's
16-character front panel (OCP), which es40 prints to its output:
  %%DPR-I-OCP: OCP message: [testing memory  ]

The supervisor reads the panel a few times a second and writes what it saw
to the run directory (state.write_panel); the web daemon passes that on.
"""
import json
import re
import socket
import time

TIMEOUT = 2             # seconds for one QMP exchange
EVERY = 0.25            # seconds between readings
RETRY = 2               # seconds before reconnecting after a failure

CODE = re.compile(r'code "([^"]*)"')
OCP = re.compile(rb"OCP message: \[([^\]\n]{0,16})\]")
OCP_READ = 65536        # most bytes of new output to read at once
LIGHT = re.compile(r"disk light (on|off)")


class QmpError(Exception):
    pass


class Qmp:
    """One QMP connection: the greeting, qmp_capabilities, then commands."""

    def __init__(self, path, timeout=TIMEOUT):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(timeout)
        try:
            self.sock.connect(path)
            self.buf = b""
            greeting = self._read()
            if "QMP" not in greeting:
                raise QmpError("not a QMP socket")
            self.execute("qmp_capabilities")
        except BaseException:
            self.sock.close()
            raise

    def _read(self):
        while b"\n" not in self.buf:
            data = self.sock.recv(65536)
            if not data:
                raise QmpError("the emulator closed the socket")
            self.buf += data
        line, self.buf = self.buf.split(b"\n", 1)
        try:
            return json.loads(line)
        except ValueError:
            raise QmpError("not JSON")

    def execute(self, command):
        self.sock.sendall(json.dumps({"execute": command}).encode() + b"\n")
        while True:
            reply = self._read()
            if "return" in reply:
                return reply["return"]
            if "error" in reply:
                raise QmpError(reply["error"].get("desc", "error"))
            # anything else is an asynchronous event: skip it

    def close(self):
        self.sock.close()


def disk_ops(blockstats):
    """Reads and writes so far on every block device."""
    total = 0
    for dev in blockstats or ():
        stats = dev.get("stats") or {}
        total += int(stats.get("rd_operations") or 0) + int(stats.get("wr_operations") or 0)
    return total


def panel_status(info):
    """The code and disk light from a vm-info reply, or (None, None)."""
    for entry in (info or {}).get("device-status") or ():
        code, light = CODE.search(entry), LIGHT.search(entry)
        if code or light:
            return (code.group(1) if code else None,
                    (light.group(1) == "on") if light else None)
    return None, None


class Reader:
    """Reads one guest's panel; keeps the connection between readings."""

    def __init__(self, path, connect=Qmp):
        self.path, self.connect = path, connect
        self.qmp = None
        self.ops = None
        self.has_vm_info = True

    def read(self):
        """{"code": str|None, "disk": bool} or None when the socket does not answer."""
        try:
            if self.qmp is None:
                self.qmp = self.connect(self.path)
                self.ops, self.has_vm_info = None, True
            ops = disk_ops(self.qmp.execute("query-blockstats"))
            code, light = None, None
            if self.has_vm_info:
                try:
                    code, light = panel_status(self.qmp.execute("vm-info"))
                except QmpError:
                    self.has_vm_info = False        # a QEMU that is not LEMU
        except (OSError, QmpError):
            self.close()
            return None
        moved = self.ops is not None and ops != self.ops
        self.ops = ops
        return {"code": code, "disk": bool(light) or moved}

    def close(self):
        if self.qmp:
            self.qmp.close()
        self.qmp = None


class OcpReader:
    """Reads es40's OCP messages from its output file, from offset on."""

    def __init__(self, path, offset=0):
        self.path, self.offset = path, offset
        self.tail = b""
        self.text = None

    def read(self):
        """{"text": the last message or None}, or None when the file cannot be read."""
        try:
            with open(self.path, "rb") as fh:
                fh.seek(self.offset)
                data = fh.read(OCP_READ)
        except OSError:
            return None
        self.offset += len(data)
        data = self.tail + data
        cut = data.rfind(b"\n") + 1                # only whole lines
        self.tail = data[cut:][-4096:]
        for m in OCP.finditer(data[:cut]):
            self.text = "".join(c if " " <= c <= "~" else " "
                                for c in m.group(1).decode("latin-1"))
        return {"text": self.text}

    def close(self):
        pass


def watch(path, running, publish, every=EVERY, retry=RETRY, sleep=time.sleep, reader=None):
    """Read the panel while running() is true; publish(reading) on each change.

    A reading of None (no answer) is published too, so a page shows "--"
    rather than an old code."""
    reader = reader or Reader(path)
    last = object()
    try:
        while running():
            reading = reader.read()
            if reading != last:
                publish(reading)
                last = reading
            sleep(every if reading is not None else retry)
    finally:
        reader.close()
