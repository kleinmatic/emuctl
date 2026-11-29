// SPDX-License-Identifier: GPL-2.0-only
// The serial console: xterm.js on a WebSocket to the guest's console broker.
// It opens viewing; keys go to the guest only after "Take keyboard".
// The screen is 80 x 24, as the guests' consoles are, in a terminal's case
// whose lamps say what the page is doing: ON LINE when connected, LOCAL when
// not, KBD LOCKED while your keys are not sent.
import { FitAddon } from "../../vendor/xterm/addon-fit.mjs";
import { Terminal } from "../../vendor/xterm/xterm.mjs";
import { get, guestPath } from "../api.js";
import { h, overlay } from "../dom.js";
import { isUp } from "../format.js";
import { slowSend } from "../keys.js";
import { COLS, LOOKS, PHOSPHORS, ROWS, fontFor, storeLook, storedLook, xtermTheme } from "../phosphor.js";

const KEYS = [["Ctrl-P", "\x10"], ["Ctrl-E", "\x05"], ["Ctrl-C", "\x03"], ["Ctrl-]", "\x1d"]];

export function consoleView(name, store) {
  const enc = new TextEncoder();
  let look = storedLook(name, store.session && store.session.console_look);
  const term = new Terminal({ cols: COLS, rows: ROWS, scrollback: 5000, convertEol: false,
    cursorBlink: true, disableStdin: true, letterSpacing: 0, theme: xtermTheme(look),
    fontFamily: fontFor(look, 9999, 9999).family });
  const fit = new FitAddon();
  term.loadAddon(fit);
  const screen = h("div", { class: "terminal", "aria-label": `Console of ${name}` });
  const frame = h("div", { class: "terminal-frame" }, screen);
  const lamp = (label) => h("span", { class: "lamp", text: label });
  const lamps = { online: lamp("ON LINE"), local: lamp("LOCAL"), locked: lamp("KBD LOCKED") };
  const vt = h("div", { class: "vt", dataset: { look } },
    h("div", { class: "vt-case" },
      h("div", { class: "vt-bezel" }, frame),
      h("div", { class: "vt-strip" }, h("span", { class: "vt-badge", text: name }),
        h("span", { class: "lamps", "aria-hidden": "true" }, lamps.online, lamps.local, lamps.locked))));
  const box = h("div", { class: "vt-box", dataset: { look } }, vt);
  function setLamps(online, typingNow) {
    lamps.online.classList.toggle("on", online);
    lamps.local.classList.toggle("on", !online);
    lamps.locked.classList.toggle("on", online && !typingNow);
  }
  setLamps(false, false);
  const lookSel = h("select", { "aria-label": "Screen" },
    LOOKS.map((id) => h("option", { value: id, text: PHOSPHORS[id].label })));
  lookSel.value = look;
  lookSel.addEventListener("change", () => {
    look = lookSel.value;
    storeLook(name, look);
    vt.dataset.look = look;
    box.dataset.look = look;
    term.options.theme = xtermTheme(look);
    sizeScreen();
  });
  let veil = null;
  function cover(text) {
    if (veil) veil.remove();
    veil = overlay(text);
    frame.append(veil);
  }
  function uncover() { if (veil) { veil.remove(); veil = null; } }
  const bannerText = h("span");
  const takeBtn = h("button", { class: "btn warn", type: "button", text: "Take keyboard" });
  const banner = h("div", { class: "console-banner" }, bannerText, takeBtn);
  const keyBtns = KEYS.map(([label, bytes]) => h("button", { class: "btn mono", type: "button",
    text: label, disabled: true, onclick: () => { send(bytes); term.focus(); } }));
  const pasteBtn = h("button", { class: "btn", type: "button", text: "Paste slowly…", disabled: true,
    onclick: () => pasteDialog() });
  const reconnectBtn = h("button", { class: "btn hidden", type: "button", text: "Reconnect",
    onclick: () => connect() });
  const el = h("div", { class: "console" }, h("div", { class: "console-top" }, banner,
    h("div", { class: "toolbar" }, h("span", { class: "muted", text: "Send:" }), keyBtns, pasteBtn,
      h("span", { class: "spacer" }), h("label", { class: "inline" }, "Screen", lookSel), reconnectBtn,
      document.body.classList.contains("popout") ? null
        : h("button", { class: "btn", type: "button", text: "Pop out",
          onclick: () => import("./guest.js").then((m) => m.popOut(name, "console")) }),
      h("button", { class: "btn", type: "button", text: "Download log", onclick: download }))),
    box);

  let ws = null;
  let typing = false;
  let closed = false;
  let pasting = null;

  // Returns false when the keys could not go: then a slow paste stops.
  function send(text) {
    if (!(ws && ws.readyState === WebSocket.OPEN && typing)) return false;
    const bytes = enc.encode(text);
    for (let i = 0; i < bytes.length; i += 1024) ws.send(bytes.subarray(i, i + 1024));
    return true;
  }

  function stopPaste() {
    if (pasting) { pasting.cancel(); pasting = null; }
  }

  function setStatus(s) {
    typing = s.typing;
    if (!typing) stopPaste();       // never finish a paste after the keyboard went away
    term.options.disableStdin = !typing;
    setLamps(Boolean(s.running), typing);
    for (const b of [...keyBtns, pasteBtn]) b.disabled = !typing;
    banner.classList.toggle("typing", typing);
    const others = s.viewers > 1 ? ` · ${s.viewers - 1} other viewer${s.viewers > 2 ? "s" : ""}` : "";
    if (!s.running) {
      bannerText.textContent = s.message || `${name} is not running.`;
      cover(`${name} is not running. This is the end of its last session.`);
      takeBtn.classList.add("hidden");
      reconnectBtn.classList.remove("hidden");
      return;
    }
    takeBtn.classList.remove("hidden");
    reconnectBtn.classList.add("hidden");
    uncover();
    if (typing) {
      bannerText.textContent = `Typing. Your keys go to ${name}${others}.`;
      takeBtn.textContent = "Release keyboard";
    } else {
      const who = s.typist ? ` ${s.typist} has the keyboard.` : "";
      bannerText.textContent = `Viewing. Your keys are not sent.${who}${others}`;
      takeBtn.textContent = s.typist ? `Take keyboard from ${s.typist}` : "Take keyboard";
    }
    if (s.message) bannerText.textContent += ` (${s.message})`;
  }

  takeBtn.addEventListener("click", () => {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: typing ? "release" : "take" }));
      term.focus();
    }
  });

  term.onData((d) => send(d));

  function connect() {
    if (ws) ws.close();
    term.reset();
    bannerText.textContent = "Connecting…";
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    ws = new WebSocket(`${proto}//${location.host}${guestPath(name, "/console")}`);
    ws.binaryType = "arraybuffer";
    const mine = ws;
    ws.onmessage = (ev) => {
      if (ws !== mine) return;
      if (typeof ev.data === "string") {
        try { setStatus(JSON.parse(ev.data)); } catch (e) { /* ignore */ }
      } else {
        term.write(new Uint8Array(ev.data));
      }
    };
    ws.onclose = () => {
      if (closed || ws !== mine) return;
      stopPaste();
      typing = false;
      setLamps(false, false);
      term.options.disableStdin = true;
      for (const b of [...keyBtns, pasteBtn]) b.disabled = true;
      if (!bannerText.textContent.includes("not running")) {
        bannerText.textContent = "Disconnected.";
        cover("Disconnected. Reconnecting when the guest is up…");
      }
      takeBtn.classList.add("hidden");
      reconnectBtn.classList.remove("hidden");
    };
  }

  // When the guest comes up (started from this page, the command line or
  // anywhere), connect without waiting for Reconnect. The page's guest list
  // updates every 5 seconds; each update while the guest is up and the console
  // is not connected is one try, up to MAX_TRIES per change of state.
  const MAX_TRIES = 12;
  let tries = 0;
  let lastState = null;
  const onRows = () => {
    const row = store.row(name);
    if (closed || !row) return;
    if (row.state !== lastState) { lastState = row.state; tries = 0; }
    if (isUp(row.state) && (!ws || ws.readyState === WebSocket.CLOSED) && tries < MAX_TRIES) {
      tries += 1;
      connect();
    }
  };
  store.listeners.add(onRows);

  async function download() {
    const r = await get(guestPath(name, "/log?source=console&lines=5000"));
    const a = h("a", { download: `${name}-console.log` });
    a.href = URL.createObjectURL(new Blob([r.text || ""], { type: "text/plain" }));
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }

  function pasteDialog() {
    const text = h("textarea", { rows: "8", "aria-label": "Text to paste" });
    const delay = h("input", { type: "number", min: "0", max: "1000", value: "20", "aria-label": "Delay" });
    const box = h("dialog", { class: "dialog wide" },
      h("h2", { text: "Paste slowly" }),
      h("p", { text: "Old consoles drop characters sent too fast. Each character is sent after a pause." }),
      text, h("label", { class: "inline" }, "Pause between characters (ms) ", delay),
      h("div", { class: "buttons" },
        h("button", { class: "btn", type: "button", text: "Cancel", onclick: () => box.close() }),
        h("button", { class: "btn primary", type: "button", text: "Send", onclick: () => {
          const t = text.value.replace(/\r?\n/g, "\r");
          box.close();
          if (pasting) pasting.cancel();
          pasting = slowSend(t, Number(delay.value) || 0, send);
        } })));
    box.addEventListener("close", () => box.remove());
    document.body.append(box);
    box.showModal();
    text.focus();
  }

  // The largest font that shows the whole 80 x 24 screen in the room there
  // is; below the smallest size the screen scrolls sideways instead.
  function sizeScreen() {
    if (look === "modern") {
      // Modern: an ordinary terminal, as many columns and rows as fit.
      const f = fontFor(look);
      term.options.fontFamily = f.family;
      term.options.lineHeight = f.lineHeight;
      term.options.fontSize = f.size;
      try { fit.fit(); } catch (e) { /* not visible */ }
      return;
    }
    if (term.cols !== COLS || term.rows !== ROWS) term.resize(COLS, ROWS);
    // The room from the top of the terminal's case to the bottom of the
    // window, less the task list under it and the case around the screen.
    const tasks = document.getElementById("tasks");
    const below = tasks && tasks.offsetParent ? tasks.offsetHeight : 0;
    const width = Math.max(200, box.clientWidth - 80);
    const height = Math.max(240, window.innerHeight - box.getBoundingClientRect().top - below - 110);
    const f = fontFor(look, width, height);
    term.options.fontFamily = f.family;
    term.options.lineHeight = f.lineHeight;
    term.options.fontSize = f.size;
  }
  const onResize = () => sizeScreen();
  window.addEventListener("resize", onResize);
  requestAnimationFrame(async () => {
    // xterm.js measures the font when it opens, so it must have loaded.
    try { await document.fonts.load('20px "emuctl VT"'); } catch (e) { /* the fallback, then */ }
    if (closed) return;
    term.open(screen);
    sizeScreen();
    connect();
  });

  return {
    el,
    close() {
      closed = true;
      store.listeners.delete(onRows);
      if (pasting) pasting.cancel();
      window.removeEventListener("resize", onResize);
      if (ws) ws.close();
      term.dispose();
    },
  };
}
