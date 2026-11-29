# SPDX-License-Identifier: GPL-2.0-only
"""The supervisor's state file, and the rule for trusting it.

A recorded state is a claim, not a fact: a killed supervisor leaves its last
state behind. Every read is checked against live processes before it is
believed.
"""
import json
import os
import stat
import subprocess
import tempfile

STATES = ("down", "starting", "booting", "stuck", "ready", "halted",
          "stopping", "crashed", "orphaned")


def _path(rundir, name):
    return os.path.join(rundir, f"{name}.json")


def write_state(rundir, name, **fields):
    """Atomically replace the state file."""
    _write(rundir, name, fields)


def _write(rundir, name, fields):
    os.makedirs(rundir, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=rundir, prefix=f".{name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(fields, fh)
        # mkstemp creates 0600. State is not secret (pids, ports, timestamps)
        # and `emuctl list` is usually run by a different user.
        os.chmod(tmp, 0o644)
        os.replace(tmp, _path(rundir, name))
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_state(rundir, name):
    try:
        with open(_path(rundir, name)) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


# The panel (panel.py) has a directory of its own: guest names may contain
# dots, so no suffix beside the state files could be told apart from one.
def _panel_dir(rundir):
    return os.path.join(rundir, "panel")


def write_panel(rundir, name, reading):
    """What the guest's panel shows now: {"code", "disk"}, or None (no answer)."""
    _write(_panel_dir(rundir), name, {"reading": reading})


PANEL_MAX = 4096        # bytes; a reading is a few dozen


def read_panel(rundir, name):
    """The last panel reading as (reading, mtime), or (None, None) if there is none.

    The web daemon calls this, so it reads only a small regular file and
    never follows a link."""
    path = _path(_panel_dir(rundir), name)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None, None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > PANEL_MAX:
            return None, None
        return json.loads(os.read(fd, PANEL_MAX)).get("reading"), st.st_mtime
    except (OSError, ValueError, AttributeError):
        return None, None
    finally:
        os.close(fd)


def clear_panel(rundir, name):
    try:
        os.unlink(_path(_panel_dir(rundir), name))
    except OSError:
        pass


def proc_alive(pid):
    """True if `pid` exists, including a process owned by another user."""
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True                     # exists, just not ours to signal
    except (OSError, TypeError, OverflowError, ValueError):
        return False


def proc_matches(pid, needle):
    """True if `pid` still looks like the emulator that was launched. Guards
    against a recycled pid."""
    if not needle:
        return True
    try:
        out = subprocess.run(["ps", "-o", "command=", "-p", str(pid)],
                             capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return False
    return os.path.basename(needle.split()[0]) in out


def effective_state(state, alive=proc_alive, matches=proc_matches):
    """The state to report, from the recorded claim plus live process facts."""
    if not state:
        return "down"
    recorded = state.get("state", "down")
    if recorded == "crashed":
        return "crashed"
    pid = state.get("pid")
    if not pid or not alive(pid) or not matches(pid, state.get("cmd", "")):
        return "down"                   # emulator gone, or the pid was recycled
    sup = state.get("supervisor_pid")
    if sup and not alive(sup):
        return "orphaned"               # emulator alive, nothing owns it
    return recorded if recorded in STATES else "down"


def supervisor_matches(pid, name):
    """True if `pid` is the supervisor for guest `name`, not a recycled pid."""
    try:
        out = subprocess.run(["ps", "-o", "command=", "-p", str(pid)],
                             capture_output=True, text=True, timeout=5).stdout.split()
    except Exception:
        return False
    return any(w == "supervise" and i + 1 < len(out) and out[i + 1] == name
               for i, w in enumerate(out))
