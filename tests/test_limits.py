# SPDX-License-Identifier: GPL-2.0-only
"""limits.py: cpu_quota / cpu_weight as systemd drop-ins."""
import os
import types

import pytest
from test_cli import add_guest

from emuctl import cli, limits
from emuctl.config import ConfigError, parse_config
from emuctl.state import write_state


def test_drop_in_written_applied_live_and_removed(settings, tmp_path):
    add_guest(settings, tmp_path, extra="cpu_quota = 50\ncpu_weight = 20")
    add_guest(settings, tmp_path, name="g2", serial=21010, broker=2310)
    write_state(settings.run_dir, "g1", state="ready", pid=os.getpid(),
                supervisor_pid=os.getpid(), cmd="", started_at=0)
    ran, said = [], []
    run = lambda argv, check: ran.append(argv) or types.SimpleNamespace(returncode=0)  # noqa: E731
    sd = str(tmp_path / "systemd")
    assert limits.apply(settings, ["g1", "g2"], run=run, systemd_dir=sd, out=said.append) == 0
    text = open(limits.dropin_path(settings, "g1", sd)).read()
    assert "CPUQuota=50%" in text and "CPUWeight=20" in text
    assert not os.path.exists(limits.dropin_path(settings, "g2", sd))
    assert ["systemctl", "daemon-reload"] in ran
    assert ["systemctl", "set-property", "--runtime", "emuctl-guest@g1.service",
            "CPUQuota=50%", "CPUWeight=20"] in ran
    # Unchanged: no reload. Removed from the conf: the drop-in goes and the limit is cleared.
    ran.clear()
    limits.apply(settings, ["g1"], run=run, systemd_dir=sd, out=said.append)
    assert ["systemctl", "daemon-reload"] not in ran
    with open(settings.conf_path("g1")) as fh:
        conf = fh.read().replace("cpu_quota = 50\ncpu_weight = 20", "")
    with open(settings.conf_path("g1"), "w") as fh:
        fh.write(conf)
    ran.clear()
    limits.apply(settings, ["g1"], run=run, systemd_dir=sd, out=said.append)
    assert not os.path.exists(limits.dropin_path(settings, "g1", sd))
    assert ran[-1][-2:] == ["CPUQuota=", "CPUWeight="]


def test_check_warns_until_limits_are_applied(settings, tmp_path, monkeypatch):
    monkeypatch.setattr(limits, "SYSTEMD_DIR", str(tmp_path / "systemd"))
    add_guest(settings, tmp_path, extra="cpu_quota = 25")
    _, warnings = cli.check_guest(settings, "g1")
    assert any("sudo emuctl limits g1" in w for w in warnings)
    limits.apply(settings, ["g1"], run=lambda *a, **k: types.SimpleNamespace(returncode=0),
                 out=lambda s: None)
    _, warnings = cli.check_guest(settings, "g1")
    assert not any("emuctl limits" in w for w in warnings)


def test_limits_need_systemd(settings):
    import dataclasses
    with pytest.raises(limits.LimitsError, match="need systemd"):
        limits.apply(dataclasses.replace(settings, service="rc.d"), [])


@pytest.mark.parametrize("line", ["cpu_quota = 0", "cpu_quota = lots", "cpu_weight = 20000"])
def test_bad_limits(line):
    with pytest.raises(ConfigError):
        parse_config("name = g\nworkdir = /w\nconsole = none\ncommand = x\ndisks = d\n"
                     f"{line}\n")
