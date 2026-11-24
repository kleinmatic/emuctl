# SPDX-License-Identifier: GPL-2.0-only
"""CPU limits for guests: `cpu_quota` and `cpu_weight` in a guest's conf.

systemd enforces them, as CPUQuota= and CPUWeight= on the guest's unit, so
they cover the supervisor, the emulator and its helpers together, and the
cgroup accounting `emuctl list --usage` reads counts against them. They are
written as a drop-in per guest, which survives restarts, and set on a running
guest at once (`systemctl set-property --runtime`), without restarting it.

`cpu_quota` is a hard cap in per cent of one CPU: 50 lets the emulator use
half a core, however busy the guest is. `cpu_weight` only matters when the
host's CPUs are all busy: it is the guest's share then (100 is everyone's
default). An emulator that never idles keeps the host busy around the clock;
a quota is what stops that. Too low a quota slows the guest's own clock on
some emulators; try a value and watch the guest before relying on it.
"""
import os
import subprocess

from .config import ConfigError, load_config
from .state import effective_state, read_state

SYSTEMD_DIR = os.environ.get("EMUCTL_SYSTEMD_DIR", "/etc/systemd/system")
DROPIN = "emuctl-limits.conf"
LIVE = ("starting", "booting", "stuck", "ready", "degraded", "halted", "stopping", "orphaned")


class LimitsError(Exception):
    pass


def dropin_path(settings, name, systemd_dir=None):
    unit = settings.unit.format(name=name)
    return os.path.join(systemd_dir or SYSTEMD_DIR, f"{unit}.d", DROPIN)


def properties(cfg):
    """[(property, value)] for the guest's unit; an empty value clears one."""
    return [("CPUQuota", f"{cfg.cpu_quota}%" if cfg.cpu_quota else ""),
            ("CPUWeight", str(cfg.cpu_weight) if cfg.cpu_weight else "")]


def render(cfg):
    """The drop-in's text, or None when the conf sets no limit."""
    lines = [f"{k}={v}" for k, v in properties(cfg) if v]
    if not lines:
        return None
    return ("# Written by `emuctl limits` from cpu_quota / cpu_weight in the guest's conf.\n"
            "# Edit the conf and run it again rather than this file.\n[Service]\n"
            + "\n".join(lines) + "\n")


def current(settings, name, systemd_dir=None):
    try:
        with open(dropin_path(settings, name, systemd_dir)) as fh:
            return fh.read()
    except OSError:
        return None


def in_step(settings, cfg, systemd_dir=None):
    """True if the drop-in on disk says what the conf says."""
    return current(settings, cfg.name, systemd_dir) == render(cfg)


def apply(settings, names, run=subprocess.run, systemd_dir=None, out=print):
    """Write or remove each guest's drop-in, reload systemd if anything changed,
    and set the limits on running guests now. Returns the number of guests
    whose limits could not be applied."""
    if settings.service != "systemd":
        raise LimitsError("CPU limits need systemd; this host's service manager is "
                          f"{settings.service}")
    changed, failed, live = False, 0, []
    for name in names:
        try:
            cfg = load_config(settings.conf_path(name))
        except (OSError, ConfigError) as exc:
            out(f"{name}: skipped, the conf cannot be read: {exc}")
            failed += 1
            continue
        path = dropin_path(settings, name, systemd_dir)
        want = render(cfg)
        have = current(settings, name, systemd_dir)
        try:
            if want is None and have is not None:
                os.unlink(path)
                changed = True
            elif want is not None and want != have:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                tmp = f"{path}.tmp"
                with open(tmp, "w") as fh:
                    fh.write(want)
                os.chmod(tmp, 0o644)
                os.replace(tmp, path)
                changed = True
        except OSError as exc:
            out(f"{name}: cannot write {path}: {exc.strerror or exc} (run it as root)")
            failed += 1
            continue
        desc = ", ".join(f"{k}={v}" for k, v in properties(cfg) if v) or "no limits"
        out(f"{name}: {desc}")
        if effective_state(read_state(settings.run_dir, name)) in LIVE:
            live.append(cfg)
    if changed:
        run(["systemctl", "daemon-reload"], check=False)
    for cfg in live:
        argv = ["systemctl", "set-property", "--runtime", settings.unit.format(name=cfg.name)]
        argv += [f"{k}={v}" for k, v in properties(cfg)]
        r = run(argv, check=False)
        if getattr(r, "returncode", 0) != 0:
            out(f"{cfg.name}: could not set the limits on the running guest; they apply "
                f"from its next start")
            failed += 1
        else:
            out(f"{cfg.name}: applied to the running guest")
    return failed
