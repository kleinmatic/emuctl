// SPDX-License-Identifier: GPL-2.0-only
// A guest's front panel: power and disk lights and the status code, or the
// ES40's 16-character text, as the emulator reports them (panel.py).
// Nothing here is invented: no reading means dark lights and dashes.
import { h, svg } from "./dom.js";
import { isUp } from "./format.js";

// Segments a-g in bits 0-6, as on the RS/6000's display.
export const SEGMENTS = {
  0: 0x3f, 1: 0x06, 2: 0x5b, 3: 0x4f, 4: 0x66, 5: 0x6d, 6: 0x7d, 7: 0x07, 8: 0x7f, 9: 0x6f,
  A: 0x77, b: 0x7c, C: 0x39, c: 0x58, d: 0x5e, E: 0x79, F: 0x71, "-": 0x40, " ": 0x00,
};
// a-g, each a hexagon on a 14 x 24 grid
const SEG_PATHS = [
  "M2.6 1.6L3.8 0.4H10.2L11.4 1.6L10.2 2.8H3.8Z",
  "M12.4 2.2L13.6 3.4V10.2L12.4 11.4L11.2 10.2V3.4Z",
  "M12.4 12.6L13.6 13.8V20.6L12.4 21.8L11.2 20.6V13.8Z",
  "M2.6 22.4L3.8 21.2H10.2L11.4 22.4L10.2 23.6H3.8Z",
  "M1.6 12.6L2.8 13.8V20.6L1.6 21.8L0.4 20.6V13.8Z",
  "M1.6 2.2L2.8 3.4V10.2L1.6 11.4L0.4 10.2V3.4Z",
  "M2.6 12.0L3.8 10.8H10.2L11.4 12.0L10.2 13.2H3.8Z",
];

// What the panel shows for a reading: a guest that is down shows nothing.
// Three digits, as on the RS/6000; a four-character firmware code gets four.
export function panelFace(reading, up) {
  const code = up && reading && typeof reading.code === "string" ? reading.code : null;
  const width = code !== null && code.length >= 4 ? 4 : 3;
  const digits = code === null ? ["-", "-", "-"] : [...code.padStart(width, " ")].slice(-width);
  return {
    power: Boolean(up),
    disk: Boolean(up && reading && reading.disk),
    digits: digits.map((c) => (c in SEGMENTS ? c : "-")),
    lit: code !== null,
    known: Boolean(up && reading),
  };
}

export const TEXT_WIDTH = 16;

// The ES40's panel: the last text SRM wrote, dashes before any.
export function textFace(reading, up) {
  const text = up && reading && typeof reading.text === "string" ? reading.text : null;
  return {
    power: Boolean(up),
    text: text === null ? "-".repeat(TEXT_WIDTH)
      : text.replace(/[^ -~]/g, " ").slice(0, TEXT_WIDTH).padEnd(TEXT_WIDTH),
    lit: text !== null,
    known: Boolean(up && reading),
  };
}

function digit(c, lit) {
  const on = SEGMENTS[c] || 0;
  return svg("svg", { class: "seg", viewBox: "0 0 14 24", "aria-hidden": "true" },
    ...SEG_PATHS.map((d, i) => svg("path", { d, class: lit && on & (1 << i) ? "on" : "off" })));
}

function light(label, on) {
  return h("span", { class: "panel-lamp" },
    h("span", { class: `panel-dot${on ? " on" : ""}` }), h("span", { class: "panel-label", text: label }));
}

function drawText(face, f) {
  face.setAttribute("aria-label", f.known
    ? `power ${f.power ? "on" : "off"}, panel ${f.lit ? f.text.trim() || "blank" : "blank"}`
    : "no reading from the emulator");
  face.replaceChildren(
    h("span", { class: f.power ? "panel-window" : "panel-window dark" },
      h("span", { class: f.lit ? "panel-text" : "panel-text off", text: f.text })),
    h("span", { class: "panel-lamps" }, light("power", f.power)));
}

// The panel; it follows store.panels by itself until it leaves the page.
// kind is "code" (digits and lights) or "text" (the ES40's line of text).
export function panelBox(name, store, kind = "code") {
  const face = h("div", { class: kind === "text" ? "panel-face ocp" : "panel-face", role: "img",
    title: "The front panel, live from the emulator" });
  const el = face;
  function draw() {
    const row = store.row(name);
    if (kind === "text") return drawText(face, textFace(store.panels[name], row && isUp(row.state)));
    const f = panelFace(store.panels[name], row && isUp(row.state));
    const code = f.lit ? f.digits.join("").trim() : "";
    face.setAttribute("aria-label", f.known
      ? `power ${f.power ? "on" : "off"}, disk ${f.disk ? "busy" : "idle"}, code ${code || "blank"}`
      : "no reading from the emulator");
    face.replaceChildren(h("span", { class: f.power ? "panel-window" : "panel-window dark" },
      f.digits.map((c) => digit(c, f.lit))),
      h("span", { class: "panel-lamps" }, light("disk", f.disk), light("power", f.power)));
  }
  let shown = false;      // made before it is on the page: drop it only once it has left
  const follow = () => {
    if (el.isConnected) { shown = true; draw(); } else if (shown) store.panelListeners.delete(follow);
  };
  store.panelListeners.add(follow);
  draw();
  return el;
}
