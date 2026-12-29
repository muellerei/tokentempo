// Announced usage periods in the page: no word about them, the note on converted weeks under the
// earlier weeks and the pace tile. Runs the real page with the sample data plus the fields of the core.
import { test } from "node:test";
import assert from "node:assert/strict";
import { liveData, runPage, sample } from "./pageharness.mjs";

const START = Date.UTC(2026, 11, 21, 19) / 1000; // 21 December, 20:00 in Berlin
const END = Date.UTC(2027, 0, 4, 0) / 1000; // 4 January, 01:00 in Berlin

const period = phase => ({ start: START, end: END, factor: 0.5, phase });
const metering = (periods, repriced_weeks = 0) => ({ factor: 1, repriced_weeks, periods });

async function viewOf(language, week = {}) {
  const page = await runPage(liveData(language, { week: { ...structuredClone(sample.week), ...week } }));
  return page.el("view").innerHTML;
}

// The app shows what the measurements show. An announcement is not one of them: the forecast uses it, the page
// does not repeat it.
test("no phase of an announced period is named in the app", async () => {
  for (const language of ["de", "en"]) {
    const without = await viewOf(language, { metering: metering([]) });
    for (const phase of ["upcoming", "running", "ended"]) {
      assert.equal(await viewOf(language, { metering: metering([period(phase)]) }), without, `${language} ${phase}`);
    }
  }
});

const NONE = /Balken zeigen|Bars show/;

test("a core without metering, with null or without periods says nothing and does not fail", async () => {
  const older = structuredClone(sample.week);
  delete older.metering;
  for (const week of [older, { ...older, metering: null }, { ...older, metering: metering([]) }, { ...older, metering: {} }]) {
    for (const language of ["de", "en"]) {
      const page = await runPage(liveData(language, { week }));
      const view = page.el("view").innerHTML;
      assert.match(view, /class="kpis"/, "the page is complete");
      assert.doesNotMatch(view, NONE);
    }
  }
});

const BARS = {
  de: {
    one: "Die Balken zeigen, was damals zählte. Für die Prognose ist 1 Woche umgerechnet, damit sie mit dieser Woche vergleichbar ist.",
    many: "Die Balken zeigen, was damals zählte. Für die Prognose sind 4 Wochen umgerechnet, damit sie mit dieser Woche vergleichbar sind.",
  },
  en: {
    one: "Bars show what counted at the time. For the forecast, 1 week is converted so that it can be compared with this week.",
    many: "Bars show what counted at the time. For the forecast, 4 weeks are converted so that they can be compared with this week.",
  },
};

for (const [language, sentences] of Object.entries(BARS)) {
  for (const [form, repriced] of [["one", 1], ["many", 4]]) {
    test(`${language}: ${repriced} converted week(s) are named under the earlier weeks`, async () => {
      const view = await viewOf(language, { metering: metering([], repriced) });
      const at = view.indexOf(sentences[form]);
      assert.ok(at > view.indexOf("<rect") && at > 0 && at < view.indexOf(language === "de" ? "Dein Rhythmus" : "Your rhythm"), view);
    });
  }
}

test("no converted week gives no sentence under the earlier weeks", async () => {
  for (const language of ["de", "en"]) {
    const view = await viewOf(language, { metering: metering([period("running")], 0) });
    assert.doesNotMatch(view, /Balken zeigen|Bars show/);
  }
});

// The pace tile: the sample figures give 1.64 the old way (24 h pace against the week average).
const paceFigures = { pace_24h: 16.4, pace_avg_24h: 10, pace_24h_estimated: false, elapsed: 50 };
const tileText = view => view.match(/<span class="l">(?:Pace last 24 h|Tempo letzte 24 h)<\/span><span class="v">[^<]*<\/span><span class="s">([^<]*)<\/span>/)[1];

test("pace_ratio decides the pace tile, not the two paces", async () => {
  assert.equal(tileText(await viewOf("en", { ...paceFigures, pace_ratio: 1 })), "● like your average");
  assert.equal(tileText(await viewOf("de", { ...paceFigures, pace_ratio: 1.2 })), "▲ schneller als dein Schnitt");
  assert.equal(tileText(await viewOf("en", { ...paceFigures, pace_ratio: 0.8 })), "▼ slower than your average");
});

test("a pace_ratio of null gives no comparison", async () => {
  assert.equal(tileText(await viewOf("en", { ...paceFigures, pace_ratio: null })), "");
});

test("a core without pace_ratio keeps the old comparison", async () => {
  const week = { ...structuredClone(sample.week), ...paceFigures };
  delete week.pace_ratio;
  const page = await runPage(liveData("en", { week }));
  assert.equal(tileText(page.el("view").innerHTML), "▲ faster than your average");
});

test("a usual value above 100 is shown as it is", async () => {
  const view = await viewOf("en", { used: 90, typical_now: 118, typical_now_estimated: false });
  assert.match(view, /<span class="v">118 %<\/span>/);
});
