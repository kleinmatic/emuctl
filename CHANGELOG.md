# Changelog

## Unreleased

## 0.7.0 (2026-11-29)

- A guest's tabs are a column beside the guest list, and the console sizes
  itself to the room below it, so it can be larger.
- `panel = <QMP socket>`: a QEMU guest's front panel under its tabs, live:
  power and disk lights, and the status code from LEMU's 40P panel in a
  build that reports it. The
  supervisor reads it; the web daemon streams changes on the page's event
  feed. See docs/web.md.
- `panel = es40`: an es40 guest's front-panel text (`SRM V7.3-1`), read
  from es40's output.
- `emuctl console-shutdown`, a `stop_command` that shuts a Unix guest down
  over its console from whatever state it is in: it logs in as root at a
  login prompt, types the shutdown command at a root prompt, and logs out a
  user's shell first. Stop stages could only start from a login prompt.
  With `--telnet HOST:PORT` it logs in through the guest's own telnet server
  instead, for a guest with no serial console.
- `exits_on_halt = yes`: the emulator quits by itself once its guest halts
  (QEMU does for SunOS on a SPARCstation). After a successful in-guest
  shutdown, a stop waits for that instead of stopping the emulator at once.
- CPU limits: `cpu_quota` (a hard cap, in per cent of one CPU) and
  `cpu_weight` (a share when the host is busy) in a guest's conf, applied by
  `sudo emuctl limits` as a systemd drop-in, and at once to running guests.
  `emuctl check` warns until they are applied; `emuctl info` and the page
  show them.
- A guest's summary always shows its CPU limit, with the commands to change
  it on the host.
- The Display tab remembers Scale to fit per guest, and explains why a
  guest's mouse can drift from yours and how to keep them together.

## 0.6.0 (2026-11-23)

- Guests with no serial console, such as 86Box: `console = none`. Such a
  guest is `ready` after `ready_after` seconds; `stop_signal` chooses the
  signal that stops it (86Box needs `HUP`); and `display_command` starts a
  helper such as Xvnc before the emulator and stops it after, with
  `display_wait` naming the socket that must answer first. `emuctl console`
  and the web page's Console tab say there is no console.
- The Display tab and thumbnails can log in to a VNC server that uses
  TigerVNC's VeNCrypt X509Vnc (`display_auth = x509vnc`, with `display_ca`
  naming the certificate to trust), as 86Box guests' Xvnc servers do.
- The host page's guest table sorts by any column: click a heading, click
  again to reverse. Numbers start with the biggest; the choice is kept in
  the browser.
- A guest's summary shows how to reach it: `telnet`/`ssh` commands for its
  `guest_addr`, and for 86Box and QEMU guests on user-mode NAT, the ports
  forwarded from the host (read from `86box.cfg` or `hostfwd=`), each with a
  Copy button. `emuctl info --hardware` lists the forwards too.
- The page keeps its live updates through a restart of the daemon or a
  network blink; it used to stop updating until reloaded.
- A guest with no `display` says so on the Display tab instead of trying
  to connect.
- The Console and Display tabs connect by themselves when the guest comes
  up, from the page or anywhere else, without pressing Reconnect.
- The Display tab takes the shape of the guest's screen, up to the height
  of the window, instead of a fixed box with black bars.
- `emuctl check` reports a `display_ca` that is missing or that the
  checking account cannot read.
- `console = pty`: the supervisor makes a pseudo-terminal, publishes the
  emulator's end as `<run_dir>/<name>.tty`, and uses the other end as the
  console. For 86Box's "Serial Passthrough (COM)", so an 86Box guest with a
  serial console gets stages, a broker and the Console tab.
- `kind = 86box`, guessed from the program name: the Hardware tab and
  `emuctl info --hardware` read the machine's `86box.cfg`. A docs page for
  86Box and an example conf.

## 0.5.0 (2026-11-22)

- `locked = <reason>` in a guest's conf refuses every start, from
  `emuctl start`, the web page or the service manager, with that reason.
  `emuctl check`, `emuctl info` and the web page show it.
- The web page's guest summary lists what `emuctl check` finds, and a
  Notes tab shows the guest's `notes` file.
- The graphs can show the last day as well as the last hour. The day, one
  point a minute, is saved to `history_file` (in the daemon's state
  directory by default) and survives a restart.
- An Energy tab on the host shows what is up, for how long, and what CPU
  each guest has used now, over the hour and over the day.
- Guests with a display get a thumbnail of their screen on the summary, at
  most a minute old.
- Read-only API tokens for scripts and monitoring (`emuctl web token add
  <name>`), which read guest status and numbers but not logs or notes, and
  `/metrics` in Prometheus' format.
- The Console tab can look like a terminal: an 80 x 24 screen in amber,
  green or white phosphor, in a font after DEC's VT320 that has the
  line-drawing characters old systems draw forms with, with lamps showing
  ON LINE, LOCAL and KBD LOCKED. Or "modern": an ordinary terminal. Each
  user picks per guest; `console_look` in `web.conf` sets the default.
- A phone layout: the guest list folds behind a "Guests" button.
- The guest you are on stands out in the guest list, and state dots glow
  like front-panel LEDs (green ready, amber busy, orange stuck, red
  crashed); a guest that is off is an unlit dot.
- Logins survive a restart of the web daemon. Sessions are kept in
  `sessions.json` in its state directory, by the SHA-256 of each cookie only.

### Fixed

- The web daemon starts with a `tls_cert` that holds the whole chain (an
  ACME client's `fullchain.pem`); it used to fail logging the fingerprint.
- `emuctl check` no longer reports every port as in use for `bind = ::1`,
  flags a directory given as `command` or `stop_command`, and sees a port
  clash between `bind = localhost` and `bind = 127.0.0.1`.

## 0.4.0 (2026-11-22)

- The web page has a Display tab for guests whose emulator has a VNC
  server (`display` in the conf). The daemon logs in with the password in
  `display_password_file` and shows the screen with noVNC; the browser never
  sees the password.
- A stopped guest's Console tab shows its last output under a grey overlay
  that says it is not running.
- "Pop out" on the Console and Display tabs opens that screen alone in its
  own window.

## 0.3.0 (2026-11-22)

### Breaking

- `emuctl list` shows GUEST, STATE, UPTIME and DETAIL and fits in 80 columns.
  The NODE, OS and EMULATOR columns are gone by default; `--node`, `--os` and
  `--emulator` add them back, and `--usage` adds CPU% and MEM. A script that
  reads the table should use `--json`, which is unchanged.

### New

- A web interface, `emuctl web serve` (docs/web.md). It needs Python
  3.11 and aiohttp. It shows the host, every guest with its state, CPU,
  memory, disk and network use over the last hour, the guest's hardware,
  network and logs, and the host's bridges and warnings, updated live. It
  serves HTTPS on port 8600 with a self-signed certificate made on first
  start, has its own users (`emuctl web passwd`), and runs as its own
  account. `sudo ./install.sh web` sets it up.
- The web page can start guests and stop them cleanly, by force or at once,
  asking before anything that is a power cut. Each action is a task with
  its output, recorded with the user's name in a task log. Start is
  disabled, with the reason, when the start guard would refuse.
- The web page has each guest's serial console (xterm.js), shared with
  `emuctl console`. It opens watching, with the recent console log as
  scrollback; "Take keyboard" lets you type. It can send Ctrl-P, Ctrl-E,
  Ctrl-C and Ctrl-], paste slowly for consoles that drop fast input, and
  download the log.

## 0.2.0 (2026-11-22)

- `emuctl start` no longer reports `crashed` straight away when the previous
  run had crashed; it waits for the new run's own state.
- `emuctl list --usage` shows CPU% and memory in place of the node, OS and
  emulator labels, and fits in 80 columns. `list --json` and
  `status --json` now carry CPU time, memory, tasks, disk I/O and disk image
  sizes for each guest (docs/monitoring.md). The unit file turns on systemd's
  CPU, memory, task and I/O accounting.
- `emuctl stop --now` skips the guest's shutdown, or ends one under way, and
  stops the emulator at once. The supervisor treats SIGUSR2 as this request.
- A plain `emuctl stop` on a guest that is already stopping mentions `--now`.
  On systemd it still waits for the stop to finish; under rc.d it now does
  nothing, where it used to send a second SIGTERM that cut the shutdown short.
- New guest conf keys describe the machine: `kind`, `config`, `nics`,
  `display`, `display_auth`, `display_password_file`, `notes` and
  `hw.<label>` (docs/config.md). `emuctl info` shows them and `emuctl check`
  reports named files that are missing.
- `emuctl info <guest> --hardware` shows the emulated machine (CPU, memory,
  disks, network cards and their host interfaces) read from the SIMH, es40,
  gxemul or QEMU configuration.
- `emuctl net` shows the host's bridges, their members and the guests behind
  them; `emuctl net <guest>` shows a guest's interfaces, whether its MAC has
  been seen on its bridge, and its traffic. `emuctl check` now warns about
  missing interfaces, two guests sharing an interface or MAC, a ready guest
  whose MAC was never seen, and checksum offload on a veth
  (docs/networking.md). `list --json` carries each guest's network bytes.
- Linux with systemd is the supported platform, Debian 13 the reference;
  the core keeps running on FreeBSD (docs/platforms.md).
- `tools/devhost`: a throwaway host with four fake guests for trying emuctl
  without an emulator or root.

### Breaking

- `kind`, `display` and `display_auth` used to be ignored as unknown keys.
  They now have meanings, and a conf that sets one to a value emuctl does not
  accept fails to load (`emuctl check` says why). Rename or remove such a key.
- `nics` interface names must look like Linux interface names (letters,
  digits, `_`, `.`, `-`; up to 15 characters, not starting with `.` or `-`).
- Under rc.d, `emuctl stop` on a guest that is already stopping returns at
  once instead of cutting its shutdown short. Use `--now` for that.
- `emuctl info <guest> --json` without `--hardware` is an error; use
  `emuctl status <guest> --json`.

## 0.1.0 (2026-11-22)

First public version.

- One `emuctl` command: `list`, `info`, `status`, `start`, `stop`, `console`,
  `log`, `check`, `supervise`.
- Supervisor: console hold, boot stages, console log, multi-client broker,
  states (`booting`, `stuck`, `ready`, `halted`, `crashed`, `orphaned`),
  reattach after the emulator drops its console client.
- Clean stop: `stop.<n>` stages typed at the console, or a `stop_command`.
  `${NAME}` in a stage is filled in from the environment, so a password can
  stay out of the conf. `halt_grace` waits after the halted prompt. A
  `stop_command` that exits 0 with no `halted` pattern counts as a clean halt.
- Patterns ignore a line cut in half at the edge of the 400-byte window.
- Start guard: `exclusive_with`, open-disk scan, per-guest and per-disk locks.
  `emuctl start` runs the checks itself and reports a refusal.
- systemd template unit and FreeBSD rc.d script; `install.sh` for installing without pip.
  `elevate = mdo` for FreeBSD hosts without sudo.
- `emuctl --version` shows the git commit when installed from a checkout with
  `install.sh`. Releases are made by tag; see docs/releasing.md.
