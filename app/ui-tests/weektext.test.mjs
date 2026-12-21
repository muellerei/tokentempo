// Tests for weektext.js: the sentence under the week bar, word for word as the core says it.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const here = new URL("../ui/", import.meta.url);
const src = readFileSync(new URL("weektext.js", here), "utf8");
const html = readFileSync(new URL("index.html", here), "utf8");
const win = {};
win.window = win;
vm.runInNewContext(readFileSync(new URL("texts.js", here), "utf8"), win);
vm.runInNewContext(src, win);
const de = win.texts.create("de"), en = win.texts.create("en");
const note = (fc, tr = de) => win.weekNote({ status: "room", ...fc }, tr.t);

test("normal case names point and the high case", () => {
  assert.equal(note({ point: 81.446, high: 89.066 }), "Beim Reset wahrscheinlich 81 %, bei stärkerem Verlauf etwa 89 %.");
});

test("the same sentences in English", () => {
  assert.equal(note({ point: 81.446, high: 89.066 }, en), "Likely 81 % at the reset, about 89 % if the week runs high.");
  assert.equal(note({ point: 90, high: 120 }, en), "Likely 90 % at the reset; if the week runs high, the limit is reached before the reset.");
  assert.equal(note({ point: 40.2 }, en), "Likely 40 % at the reset.");
  assert.equal(note({ status: "early" }, en), "The week has just started. A forecast follows with the first usage.");
  assert.equal(note({ status: "limited" }, en), "");
});

test("high at 100 or more says the limit is reached", () => {
  assert.equal(note({ point: 90, high: 120 }),
    "Beim Reset wahrscheinlich 90 %, bei stärkerem Verlauf ist das Limit vor dem Reset erreicht.");
});

test("high null gives the point sentence", () => {
  assert.equal(note({ point: 40.2, high: null }), "Beim Reset wahrscheinlich 40 %.");
  assert.equal(note({ point: 40.2 }), "Beim Reset wahrscheinlich 40 %.");
});

test("early keeps today's sentence", () => {
  assert.equal(note({ status: "early", point: 10, high: 20 }),
    "Die Woche hat gerade erst begonnen. Eine Prognose folgt mit dem ersten Verbrauch.");
});

test("limited has no sentence", () => {
  assert.equal(note({ status: "limited", point: 100, high: 100 }), "");
});

test("half values round up, high 99.6 is the limit sentence", () => {
  assert.equal(note({ point: 52.5, high: 60.5 }), "Beim Reset wahrscheinlich 53 %, bei stärkerem Verlauf etwa 61 %.");
  assert.match(note({ point: 90, high: 99.6 }), /Limit vor dem Reset erreicht/);
  assert.match(note({ point: 90, high: 99.4 }), /bei stärkerem Verlauf etwa 99 %/);
});

test("no learned-from text and no plus-minus anywhere", () => {
  for (const fc of [{ point: 50, high: 60, log_weeks: 3, measured_days: 9, accuracy: 4 }, { point: 50, high: null }, { status: "early" }]) {
    const text = note(fc);
    assert.ok(!text.includes("Gelernt") && !text.includes("±"), text);
  }
  assert.ok(!html.includes("Gelernt aus") && !html.includes("±${"), "old text still in index.html");
});

test("the sample answer of today renders to a sentence from its point and high", () => {
  const data = JSON.parse(html.match(/id="sample-data">(.*?)<\/script>/s)[1]);
  assert.equal(win.weekNote(data.week, de.t), "Beim Reset wahrscheinlich 81 %, bei stärkerem Verlauf etwa 89 %.");
  assert.equal(win.weekNote(data.five, de.t), "Beim Reset wahrscheinlich 32 %.");
  assert.doesNotThrow(() => win.weekNote({}, de.t));
  assert.doesNotThrow(() => win.weekNote(null, de.t));
});

test("index.html loads texts.js before weektext.js and bumps the version", () => {
  assert.match(html, /<script src="texts\.js"><\/script>\s*<script src="weektext\.js"><\/script>/);
  assert.match(html, /APP_VERSION = "47"/);
});
