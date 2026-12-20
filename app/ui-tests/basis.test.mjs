// The tile "Usual at this time" names how many weeks its value is the mean of, on a line of its own above the comparison.
import { test } from "node:test";
import assert from "node:assert/strict";
import { liveData, runPage } from "./pageharness.mjs";

const strip = text => text.replace(/<[^>]*>/g, " ").replace(/\s+/g, " ");

async function tile(language, weeks) {
  const d = liveData(language);
  d.week = { ...d.week, typical_now: 36.9, typical_now_estimated: false, used: 55.1 };
  if (weeks === undefined) delete d.week.typical_weeks;
  else d.week.typical_weeks = weeks;
  return strip((await runPage(d)).el("view").innerHTML);
}

test("the tile names the basis before the comparison", async () => {
  assert.match(await tile("de", 8), /Schnitt aus 8 Wochen du: ▲ \+18 Punkte/);
  assert.match(await tile("en", 8), /mean of 8 weeks you: ▲ \+18 points/);
});

test("one week reads in the singular", async () => {
  assert.match(await tile("de", 1), /Schnitt aus 1 Woche du:/);
  assert.match(await tile("en", 1), /mean of 1 week you:/);
});

test("an older core without typical_weeks leaves the line as before", async () => {
  const de = await tile("de", undefined);
  assert.match(de, /du: ▲ \+18 Punkte/);
  assert.doesNotMatch(de, /Schnitt aus/);
  const none = await tile("en", null);
  assert.doesNotMatch(none, /mean of/);
});
