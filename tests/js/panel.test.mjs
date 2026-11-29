// SPDX-License-Identifier: GPL-2.0-only
import assert from "node:assert/strict";
import { test } from "node:test";
import { SEGMENTS, TEXT_WIDTH, panelFace, textFace } from "../../src/emuctl/web/static/js/panel.js";

test("a running guest shows its code and lights", () => {
  assert.deepEqual(panelFace({ code: "553", disk: true }, true),
    { power: true, disk: true, digits: ["5", "5", "3"], lit: true, known: true });
  assert.deepEqual(panelFace({ code: "0c31", disk: false }, true).digits, ["0", "c", "3", "1"]);
});

test("no reading, no code or a stopped guest shows dashes, never an old code", () => {
  const dark = { power: false, disk: false, digits: ["-", "-", "-"], lit: false, known: false };
  assert.deepEqual(panelFace({ code: "553", disk: true }, false), dark);
  assert.deepEqual(panelFace(null, true), { ...dark, power: true });
  assert.deepEqual(panelFace({ code: null, disk: true }, true),
    { power: true, disk: true, digits: ["-", "-", "-"], lit: false, known: true });
});

test("characters the display cannot show become dashes; long codes keep the last four", () => {
  assert.deepEqual(panelFace({ code: "x9", disk: false }, true).digits, [" ", "-", "9"]);
  assert.deepEqual(panelFace({ code: "   ", disk: false }, true).digits, [" ", " ", " "]);
  assert.deepEqual(panelFace({ code: "123456", disk: false }, true).digits, ["3", "4", "5", "6"]);
  assert.equal(SEGMENTS[8], 0x7f);
});

test("the ES40's panel shows its text, padded to 16; dashes when there is none", () => {
  assert.deepEqual(textFace({ text: "SRM V7.3-1" }, true),
    { power: true, text: "SRM V7.3-1      ", lit: true, known: true });
  assert.equal(textFace({ text: "x".repeat(20) }, true).text.length, TEXT_WIDTH);
  assert.equal(textFace({ text: "a\tb" }, true).text.trim(), "a b");
  const dashes = "-".repeat(TEXT_WIDTH);
  assert.deepEqual(textFace({ text: "SRM V7.3-1" }, false),
    { power: false, text: dashes, lit: false, known: false });
  assert.deepEqual(textFace({ text: null }, true), { power: true, text: dashes, lit: false, known: true });
  assert.deepEqual(textFace(null, true), { power: true, text: dashes, lit: false, known: false });
});
