// Tests for the heat map of index.html: note with period and date, frame on the current hour, tooltip per cell.
// The function is cut out of the page script and run without a DOM.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const html = readFileSync(new URL("../ui/index.html", import.meta.url), "utf8");
const start = html.indexOf("function rhythmChart(");
const end = html.indexOf("// ------", start);
assert.ok(start > 0 && end > start, "rhythmChart not found in index.html");
const win = { window: null };
win.window = win;
vm.runInNewContext(readFileSync(new URL("../ui/texts.js", import.meta.url), "utf8"), win);

const chartFor = lang => {
  const I18N = win.texts.create(lang);
  const esc = s => String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  return vm.runInNewContext(`const txt = (k, v) => I18N.t(k, v);\n${html.slice(start, end)}\n({ rhythmChart });`, { I18N, esc, Math, Date }).rhythmChart;
};

// Wednesday 9 December 2026, 14:30 local time.
const NOW = new Date(2026, 11, 9, 14, 30).getTime() / 1000;
const matrix = () => {
  const m = Array.from({ length: 7 }, () => Array(24).fill(1));
  m[1][14] = 4;
  return m;
};
const own = { matrix: matrix(), days: 20 };
const logs = { matrix: matrix(), days: 9, source: "logs", own_days: 4 };

test("the note names the period of the own measurement", () => {
  assert.match(chartFor("de")(own, NOW), /Durchschnittliche Woche aus 20 Tagen Messung\./);
  assert.match(chartFor("en")(own, NOW), /Average week from 20 days of measurement\./);
});

test("the note names the period and the date of the log estimate", () => {
  assert.match(chartFor("de")(logs, NOW), /Summe aus 9 Tagen Claude-Code-Verlauf, vorläufig bis ca\. 19\.12\./);
  assert.match(chartFor("en")(logs, NOW), /Sum of 9 days of Claude Code history, preliminary until about 19 Dec\./);
});

test("the date counts from the own days and never lies in the past", () => {
  const en = chartFor("en");
  assert.match(en({ ...logs, own_days: 0 }, NOW), /until about 23 Dec\./);
  assert.match(en({ ...logs, own_days: 30 }, NOW), /until about 09 Dec\./);
  const { own_days, ...legacy } = logs;
  assert.match(en(legacy, NOW), /until about 23 Dec\./);
});

test("the current hour is framed once, on the right cell, without taking the tooltip", () => {
  const out = chartFor("de")(own, NOW);
  const frames = out.match(/<rect class="now"[^>]*\/>/g);
  assert.equal(frames.length, 1);
  const cw = (360 - 26 - 4) / 24;
  assert.ok(frames[0].includes(`x="${26 + 14 * cw}"`), frames[0]);
  assert.ok(frames[0].includes('y="26"'), frames[0]);
  assert.match(frames[0], /fill="none"/);
  assert.match(frames[0], /stroke="var\(--fg\)"/);
  assert.match(frames[0], /pointer-events="none"/);
});

test("Sunday is the last row, Monday the first", () => {
  const frame = ts => chartFor("en")(own, ts).match(/<rect class="now"[^>]*\/>/)[0];
  assert.ok(frame(new Date(2026, 11, 13, 23, 5).getTime() / 1000).includes('y="70"'));
  assert.ok(frame(new Date(2026, 11, 7, 0, 5).getTime() / 1000).includes('y="4"'));
});

test("every cell has a title with weekday, hours and percent of the peak", () => {
  const de = chartFor("de")(own, NOW), en = chartFor("en")(own, NOW);
  assert.equal(de.match(/<title>/g).length, 7 * 24);
  assert.ok(de.includes("<title>Di 14–15 Uhr: 100 %</title>"));
  assert.ok(de.includes("<title>Mo 0–1 Uhr: 25 %</title>"));
  assert.ok(en.includes("<title>Tue 14–15: 100 %</title>"));
  assert.ok(en.includes("<title>Sun 23–24: 25 %</title>"));
});

test("the note says what the frame is", () => {
  assert.match(chartFor("de")(own, NOW), /Der Rahmen markiert die aktuelle Stunde\./);
  assert.match(chartFor("en")(logs, NOW), /The frame marks the current hour\./);
});
