// Tests for weektext.js: the sentence under the week bar, word for word as the core says it.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const here = new URL(".", import.meta.url);
const src = readFileSync(new URL("weektext.js", here), "utf8");
const html = readFileSync(new URL("index.html", here), "utf8");
const win = {};
win.window = win;
vm.runInNewContext(src, win);
const note = fc => win.weekNote({ status: "room", ...fc });

test("normal case names point and worst case", () => {
  assert.equal(note({ point: 81.446, high: 89.066 }), "Beim Reset wahrscheinlich 81 %, im ungünstigen Fall 89 %.");
});

test("high at 100 or more says the limit is reached", () => {
  assert.equal(note({ point: 90, high: 120 }),
    "Beim Reset wahrscheinlich 90 %, im ungünstigen Fall ist das Limit vor dem Reset erreicht.");
});

test("high null gives the point sentence", () => {
  assert.equal(note({ point: 40.2, high: null }), "Beim Reset wahrscheinlich 40 %.");
  assert.equal(note({ point: 40.2 }), "Beim Reset wahrscheinlich 40 %.");
});

test("early keeps today's sentence", () => {
  assert.equal(note({ status: "early", point: 10, high: 20 }),
    "Die Woche hat gerade erst begonnen. Eine Prognose folgt, sobald frühere Wochen zu dieser Stunde genug Verbrauch zum Vergleich haben.");
});

test("limited has no sentence", () => {
  assert.equal(note({ status: "limited", point: 100, high: 100 }), "");
});

test("half values round up, high 99.6 is the limit sentence", () => {
  assert.equal(note({ point: 52.5, high: 60.5 }), "Beim Reset wahrscheinlich 53 %, im ungünstigen Fall 61 %.");
  assert.match(note({ point: 90, high: 99.6 }), /Limit vor dem Reset erreicht/);
  assert.match(note({ point: 90, high: 99.4 }), /im ungünstigen Fall 99 %/);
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
  assert.equal(win.weekNote(data.week), "Beim Reset wahrscheinlich 81 %, im ungünstigen Fall 89 %.");
  assert.equal(win.weekNote(data.five), "Beim Reset wahrscheinlich 32 %.");
  assert.doesNotThrow(() => win.weekNote({}));
  assert.doesNotThrow(() => win.weekNote(null));
});

test("index.html loads weektext.js and bumps the version", () => {
  assert.match(html, /<script src="weektext\.js"><\/script>/);
  assert.match(html, /APP_VERSION = "19"/);
});
