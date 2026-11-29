# Guest configuration

One file per guest, `<guest_dir>/<name>.conf`. Lines are `key = value`; `#`
starts a comment. In `ready`, `halted`, `command`, `stop_command` and the
`boot.`, `stop.` and `stuck.` families a `#` is part of the value, so put
comments on their own line there.

`emuctl check <name>` validates a conf against the host: paths, ports, peers.

## Required

| Key | Meaning |
|---|---|
| `name` | The guest's name. Must match the file name. Letters, digits, `.`, `_`, `-`. |
| `workdir` | Absolute path. The emulator runs here; `console.log` and `<name>.out` are written here. |
| `command` | The emulator command line, split like a shell would (quotes work; no variables or redirection). |
| `disks` | Comma-separated disk images the guest writes to, relative to `workdir` or absolute. The start guard watches these. Leave empty only with `diskless = yes`. |
| `serials` | Comma-separated TCP ports the emulator listens on for its serial lines. The first is the console. The rest are only held open. |
| `broker` | TCP port where emuctl re-serves the console. |
| `ready` | Regular expression that means the guest finished booting, usually its login prompt. |

A guest with no serial console sets `console = none` and leaves out
`serials`, `broker` and `ready`; see [below](#guests-with-no-serial-console).
An emulator that reaches its serial port through a terminal device rather
than a TCP port (86Box) sets `console = pty` and leaves out `serials`; see
[below](#a-console-on-a-pseudo-terminal).

## Boot

| Key | Default | Meaning |
|---|---|---|
| `boot.<n>` | none | `prompt \| command`. When the literal text `prompt` appears on the console, type `command` and Enter. Stages run in numeric order, once each. No stages means the guest boots by itself. |
| `boot_timeout` | 900 | Seconds after which a guest that is not `ready` is noted in the log. Nothing is stopped. |
| `console_timeout` | 180 | Seconds to wait for the emulator to open its console port before giving up. |
| `stuck.<n>` | none | Regular expression for console text that means the boot is waiting for a person. While it matches at the tail of the console the state is `stuck`. |

`ready`, `halted` and `stuck.<n>` are matched against the last 400 bytes of
console output, so text that scrolled by earlier cannot satisfy them. If those
400 bytes begin partway through a line, that partial line is left out.

In the command half of a `boot.<n>` or `stop.<n>` stage, `${NAME}` is replaced
with the environment variable `NAME` from the supervisor's environment. Use it
for a password, so the password lives in a root-only file and not in the conf.
The log shows the stage as written, never the value. If a stop stage names a
variable that is not set, emuctl skips the whole stop sequence and says so. A
boot stage with an unset variable is logged and not sent.

The value is typed at the guest's console, and anything the guest echoes back
goes into `console.log` and to everyone watching the console. Use a variable
only at a prompt that does not echo, such as `Password:`.

## Stopping

See [stopping.md](stopping.md) for what each choice does to the guest.

| Key | Default | Meaning |
|---|---|---|
| `halted` | none | Regular expression for the console text a shut-down guest leaves, usually the firmware prompt. Gives the `halted` state, and tells a stop when the guest is down. |
| `stop.<n>` | none | `prompt \| command` stages typed at the console when a stop is requested, before the emulator is stopped. |
| `stop_wake` | yes | Send one Enter before the stop stages, so an idle console reprints its prompt. |
| `stop_command` | none | A program to run instead of `stop.<n>` stages. Use it when shutting down needs a credential. Not both. |
| `stop_timeout` | 300 | Seconds allowed for the in-guest shutdown before the emulator is stopped anyway. |
| `exits_on_halt` | no | The emulator quits by itself once its guest has halted, as QEMU does for SunOS on a SPARCstation. After a `stop_command` that exits 0, or the stop stages, emuctl waits (within `stop_timeout`) for it to go before stopping it. For a guest with no console, where nothing else tells emuctl the guest is down. |
| `halt_grace` | 0 | Seconds to wait after `halted` appears during a stop, before stopping the emulator. For a guest whose last console line comes before it has finished writing to disk. |
| `stop_mode` | `signal` | How the emulator itself is stopped: `signal` (SIGTERM, or `stop_signal`), `monitor` (QEMU `quit`), or `freeze` (SIMH save and quit). |
| `stop_signal` | `TERM` | The signal `stop_mode = signal` sends: `TERM`, `HUP`, `INT` or `QUIT`. 86Box ignores SIGTERM and needs `HUP`. |
| `monitor` | none | Path of QEMU's monitor socket. Required for `stop_mode = monitor`. |

A `stop_command` gets these in its environment, plus the guest's `env` and
whatever the service manager provides (for example a systemd
`EnvironmentFile`):

| Variable | Value |
|---|---|
| `EMUCTL_GUEST`, `EMUCTL_NODE` | the guest's `name` and `node` |
| `EMUCTL_WORKDIR` | `workdir` |
| `EMUCTL_BROKER_HOST`, `EMUCTL_BROKER_PORT` | where to reach the console |
| `EMUCTL_GUEST_ADDR` | `guest_addr`, or empty |

## Optional

| Key | Default | Meaning |
|---|---|---|
| `node` | `name` | The machine's own name for itself, when it differs. Shown in `list`. |
| `os`, `emulator` | empty | Free-text labels shown in `list` and `info`. |
| `env` | none | Space-separated `KEY=VALUE` pairs added to the emulator's environment. |
| `bind` | `127.0.0.1` | Address of the serial ports and the broker. See the README's security note before changing it. |
| `guest_addr`, `guest_port` | none, 23 | The guest's own network address and a TCP port that answers when it is healthy. A `ready` guest that does not accept a connection there is shown as `degraded`. |
| `exclusive_with` | none | Comma-separated guests that must not run at the same time as this one, for example two images of one machine identity. |
| `diskless` | no | `yes` allows an empty `disks`, for a guest that boots from the network. |

Unknown keys are ignored, and `emuctl check` lists them.

## CPU limits

| Key | Default | Meaning |
|---|---|---|
| `cpu_quota` | none | A hard cap, in per cent of one CPU: `50` lets the guest use half a core however busy it is, `200` two cores. |
| `cpu_weight` | none | The guest's share when every CPU on the host is busy; 100 is everyone's default, so `20` yields to other guests. It costs nothing when the host has CPU to spare. |

Many emulators never idle: they use a whole core while the guest sits at a
prompt. A `cpu_quota` stops one keeping the host busy around the clock. After
changing either key, run `sudo emuctl limits` (or `sudo emuctl limits
<guest>`): it writes a systemd drop-in for each guest's unit
(`/etc/systemd/system/emuctl-guest@<guest>.service.d/emuctl-limits.conf`) and
sets the limits on running guests at once, without restarting them. `emuctl
check` warns while the conf and the unit disagree. systemd only.

Too low a quota slows a guest's own clock on emulators that keep time by the
work they do, and a guest under heavy load runs slower. Set a value, watch
the guest (its clock, its network, its console) for a while, and adjust.

## A console on a pseudo-terminal

`console = pty` is for an emulator that can attach its serial port to a
terminal device but not to a TCP port, such as 86Box's "Serial Passthrough
(COM)". The supervisor makes a pseudo-terminal before it starts the
emulator, and publishes the emulator's end as `<run_dir>/<name>.tty` (with
the default `run_dir`, `/run/emuctl/<name>.tty`); point the emulator at that
path. The supervisor holds the other end as the console, so everything else
is as for a TCP console: `broker`, `ready`, `halted`, stages, the console log,
`emuctl console` and the web page's Console tab. `serials` is not used.


Some emulators have only a screen: 86Box draws a PC's display and has no
serial console emuctl can hold. Such a guest says so:

| Key | Default | Meaning |
|---|---|---|
| `console` | `serial` | `serial` (TCP ports), `pty` ([above](#a-console-on-a-pseudo-terminal)), or `none` for a guest with no serial console. Then `serials`, `broker` and `ready` are not needed, and stages, `halted`, `stop_wake`, `console_timeout`, `bind` and `stop_mode = freeze` are refused, since each needs a console. `emuctl console` says there is none; the web page shows no Console tab. |
| `ready_after` | 10 | Seconds after the emulator starts before the guest counts as `ready`. With `guest_addr`, a guest that does not answer there is still `degraded`. |
| `display_command` | none | A helper the supervisor starts before the emulator and stops after it, such as the `Xvnc` server 86Box draws on. Split like `command`; it gets the guest's `env`. Any guest may use it. |
| `display_wait` | none | An absolute path that must exist before the emulator starts, for example the X server's socket `/tmp/.X11-unix/X1`. If it is a socket, it must also accept a connection: an X server makes the file before it listens. The start fails if it does not answer within 15 seconds. Needs `display_command`. |

Stopping such a guest is a power cut for its OS unless a `stop_command` shuts
it down first (over the network, say); `emuctl check` warns otherwise.

## Describing the machine

These keys add nothing to how a guest runs. They tell `emuctl info`, the
monitoring commands and the web page what the guest is and where to look.

| Key | Default | Meaning |
|---|---|---|
| `kind` | guessed | `simh`, `es40`, `qemu`, `gxemul`, `86box` or `other`. Guessed from the program name in `command`; set it when the guess is wrong, for example a SIMH binary with an unusual name. Decides how the emulator's config file is read for hardware details. |
| `config` | none | The emulator's own config files, comma-separated, relative to `workdir`. emuctl reads them for hardware details and never changes them. `emuctl check` reports one that is missing. QEMU takes its configuration on the command line, so QEMU guests need no `config`. |
| `nics` | found in `config` | Host network interfaces the guest uses (taps or veths), comma-separated. Only needed when emuctl cannot find them in the emulator's config. |
| `display` | none | A VNC server showing the guest's screen, as `vnc://host:port`. |
| `panel` | none | A QMP socket for emuctl alone, relative to `workdir`, from which the web page shows the guest's front panel; or `es40`, for the ES40's panel text from es40's output. See [web.md](web.md#a-guests-front-panel). |
| `display_auth` | `vnc` if a password file is set, else `none` | How to log in to that VNC server: `none`, `vnc` (a VNC password), or `x509vnc` (TigerVNC's VeNCrypt X509Vnc: TLS checked against `display_ca`, then the VNC password inside it). |
| `display_password_file` | none | A file holding the VNC password on its first line, relative to `workdir`. The web page's Display tab reads it to log in for you, so the `emuctl-web` account must be able to read it; nothing else should. It may not be under `/etc/emuctl/env/`, which the web daemon never reads. See [web.md](web.md#a-guests-screen). |
| `display_ca` | none | For `display_auth = x509vnc`: the VNC server's certificate (Xvnc's are often self-signed), or the CA that signed it, relative to `workdir`. The daemon trusts that and nothing else, and does not check the host name in it. |
| `notes` | none | A text file about the guest, shown on the web page's Notes tab. |
| `locked` | none | A reason the guest must not be started, such as `locked = disk image being copied`. Not `yes` or `no`: `locked = no` is refused, since any reason locks. Every start is refused with that reason: `emuctl start`, the web page and the service manager alike. Stopping is not affected. Remove the line to allow starts again. |
| `hw.<label>` | none | A hardware line stated by hand, such as `hw.memory = 128 MB` or `hw.cpu = R3000, 25 MHz`. Shown as given, and used in place of anything read from `config` under the same label. |

`emuctl info <guest> --hardware` (add `--json` for scripts) shows what emuctl
read:

```
$ emuctl info vms-alpha --hardware
machine     AlphaServer ES40
cpu         1 × EV68CB, 800 MHz
memory      1 GB
disk        disk0.0: file, dka0.img
nic         pci0.4: DEC 21143, 02:00:00:00:00:03, on tap2
read from   /srv/emu/vms-alpha/es40.cfg
```

SIMH `.ini`, es40 `.cfg` and gxemul `machine.json` files are read from
`config`, or found in `command` when `config` is not set. QEMU guests are read
from `command`. A line emuctl does not understand is left out, never an
error. Where the result is wrong or thin, add `hw.` lines.

## Host settings

`/etc/emuctl/emuctl.conf` (`/usr/local/etc/emuctl/emuctl.conf` on FreeBSD), all
optional. Each can also be set by an `EMUCTL_<KEY>` environment variable, and
`EMUCTL_CONF` names a different file.

| Key | Default | Meaning |
|---|---|---|
| `guest_dir` | `/etc/emuctl/guests` | Where guest confs live. |
| `run_dir` | `/run/emuctl` | State files and locks. |
| `service` | `systemd` or `rcd` | The service manager `start`, `stop` and `log` use. |
| `unit` | `emuctl-guest@{name}.service` | systemd unit name for a guest. |
| `rc_script` | `emuctl` | FreeBSD rc.d script name. |
| `elevate` | `sudo` | Command put in front of service-manager calls when not root: `sudo`, `doas`, `mdo` (FreeBSD) or `none`. |
