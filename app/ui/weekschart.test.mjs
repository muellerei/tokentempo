// Tests for the note under the weeks chart of index.html: the dashed-bar sentence only appears
// together with the dashed bar. The function is cut out of the page script and run without a DOM.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const html = readFileSync(new URL("index.html", import.meta.url), "utf8");
const start = html.indexOf("function weeksChart(");
const end = html.indexOf("function rhythmChart(");
assert.ok(start > 0 && end > start, "weeksChart not found in index.html");
const { weeksChart } = vm.runInNewContext(`${html.slice(start, end)}\n({ weeksChart });`, {});

const fc = (status, estimated = []) => ({
  status, point: 80,
  past_weeks: [[1700000000, 70], [1700604800, 72], [1701209600, 75]],
  estimated_weeks: estimated,
});

test("a forecast shows the dashed bar and its sentence", () => {
  const out = weeksChart(fc("room"));
  assert.match(out, /stroke-dasharray/);
  assert.match(out, /Gestrichelter Balken: Prognose für diese Woche\./);
});

test("early shows no dashed bar and says the forecast follows", () => {
  const out = weeksChart(fc("early"));
  assert.doesNotMatch(out, /stroke-dasharray/);
  assert.doesNotMatch(out, /Gestrichelter Balken/);
  assert.match(out, /Diese Woche: Prognose folgt, dann als gestrichelter Balken\./);
});

test("the hatched sentence depends on estimated weeks and follows the first sentence", () => {
  assert.doesNotMatch(weeksChart(fc("room")), /Schraffiert/);
  const out = weeksChart(fc("room", [[1699395200, 60]]));
  assert.ok(out.indexOf("Gestrichelter Balken") < out.indexOf("Schraffiert"));
  const early = weeksChart(fc("early", [[1699395200, 60]]));
  assert.ok(early.indexOf("Prognose folgt") < early.indexOf("Schraffiert"));
});

test("fewer than two weeks only show the placeholder", () => {
  const out = weeksChart({ status: "room", point: 80, past_weeks: [[1700000000, 70]], estimated_weeks: [] });
  assert.match(out, /Erscheint, sobald zwei volle Wochen/);
});
