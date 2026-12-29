// Announced usage periods in the page: no word about them, the note on converted weeks under the
// earlier weeks and the pace tile. The user's own entries, in contrast, are named. Runs the real page with the sample data plus the fields of the core.
import { test } from "node:test";
import assert from "node:assert/strict";
import { liveData, runPage, sample } from "./pageharness.mjs";

process.env.TZ = "Europe/Berlin";

const START = Date.UTC(2026, 11, 21, 19) / 1000; // 21 December, 20:00 in Berlin
const END = Date.UTC(2027, 0, 4, 0) / 1000; // 4 January, 01:00 in Berlin

const period = phase => ({ start: START, end: END, factor: 0.5, phase });
const metering = (periods, repriced_weeks = 0) => ({ factor: 1, repriced_weeks, periods });

async function viewOf(language, week = {}, extra = {}) {
  const page = await runPage(liveData(language, { ...extra, week: { ...structuredClone(sample.week), ...week } }));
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

// -------------------------------------------------------------- own entries

const at = (year, month, day, hour = 0) => new Date(year, month - 1, day, hour).getTime() / 1000; // local time
const NOW = sample.now; // November 2026
const own = (start, end, factor, phase) => ({ start, end, factor, source: "own", phase });
const lasting = (start, factor) => ({ start, factor });
const state = (periods, changes) => ({ factor: 1, repriced_weeks: 0, periods, ...(changes === undefined ? {} : { changes }) });
const OWN = /\((eigener Eintrag|your entry)\)/;
const sentences = view => [...view.matchAll(/<p class="note">([^<]*\((?:eigener Eintrag|your entry)\)\.)<\/p>/g)].map(m => m[1]);
const BEFORE = NOW - 86400, AFTER = NOW + 86400;
const OWN_FROM = at(2027, 2, 3, 14), OWN_TO = at(2027, 2, 4, 1);

test("every own entry gets its sentence in both languages", async () => {
  const later = at(2027, 2, 3, 14); // after the clock of the sample data
  const past = at(2026, 2, 3, 14);
  const cases = [
    [state([], [lasting(past, 4)]),
      "Seit 3. Februar zählt Verbrauch 4-mal so viel (eigener Eintrag).",
      "Since 3 February, usage counts 4 times as much (your entry)."],
    [state([], [lasting(later, 4)]),
      "Ab 3. Februar 2027 zählt Verbrauch 4-mal so viel (eigener Eintrag).",
      "From 3 February 2027, usage counts 4 times as much (your entry)."],
    [state([own(OWN_FROM, OWN_TO, 4, "upcoming")], []),
      "Von 3. Februar 2027, 14:00 bis 4. Februar 2027, 01:00 zählt Verbrauch 4-mal so viel (eigener Eintrag).",
      "From 3 February 2027, 14:00 until 4 February 2027, 01:00, usage counts 4 times as much (your entry)."],
    [state([own(OWN_FROM, OWN_TO, 4, "running")], []),
      "Bis 4. Februar 2027, 01:00 zählt Verbrauch 4-mal so viel (eigener Eintrag).",
      "Until 4 February 2027, 01:00, usage counts 4 times as much (your entry)."],
    [state([own(OWN_FROM, OWN_TO, 4, "ended")], []),
      "Von 3. Februar 2027, 14:00 bis 4. Februar 2027, 01:00 zählte Verbrauch 4-mal so viel (eigener Eintrag).",
      "From 3 February 2027, 14:00 until 4 February 2027, 01:00, usage counted 4 times as much (your entry)."],
  ];
  for (const [metering, de, en] of cases) {
    for (const [language, expected] of [["de", de], ["en", en]]) {
      const view = await viewOf(language, { metering });
      assert.deepEqual(sentences(view), [expected]);
      assert.ok(view.indexOf(expected) > view.indexOf('viewBox="0 0 360 34"'), "under the week bar");
      assert.ok(view.indexOf(expected) < view.indexOf("<section"), "above the sections");
    }
  }
});

// A lasting entry has no age limit, so day and month alone would become ambiguous.
const DAY = 86400;
const NEW_YEAR = at(2027, 1, 1);
const since = async (language, now, start) => sentences(await viewOf(language, { metering: state([], [lasting(start, 4)]) }, { now }));

test("a moment in another calendar year carries the year", async () => {
  const now = at(2027, 6, 1);
  assert.deepEqual(await since("de", now, at(2026, 2, 3)), ["Seit 3. Februar 2026 zählt Verbrauch 4-mal so viel (eigener Eintrag)."]);
  assert.deepEqual(await since("en", now, at(2026, 2, 3)), ["Since 3 February 2026, usage counts 4 times as much (your entry)."]);
  assert.deepEqual(await since("de", now, at(2027, 2, 3)), ["Seit 3. Februar zählt Verbrauch 4-mal so viel (eigener Eintrag)."]);
  // The local calendar year counts: half an hour after midnight in Berlin is still the old year in UTC.
  assert.deepEqual(await since("de", now, at(2027, 1, 1) + 1800), ["Seit 1. Januar zählt Verbrauch 4-mal so viel (eigener Eintrag)."]);
});

test("each moment of a sentence gets the year on its own, before the time", async () => {
  const metering = state([own(at(2025, 2, 3, 14), at(2027, 2, 4, 1), 4, "running"), own(at(2025, 3, 5, 14), at(2027, 3, 6, 1), 4, "ended")], []);
  assert.deepEqual(sentences(await viewOf("de", { metering }, { now: at(2027, 6, 1) })), [
    "Bis 4. Februar, 01:00 zählt Verbrauch 4-mal so viel (eigener Eintrag).",
    "Von 5. März 2025, 14:00 bis 6. März, 01:00 zählte Verbrauch 4-mal so viel (eigener Eintrag).",
  ]);
  const upcoming = state([own(at(2027, 2, 3, 14), at(2027, 2, 4, 1), 4, "upcoming")], []);
  assert.deepEqual(sentences(await viewOf("en", { metering: upcoming }, { now: at(2026, 6, 1) })),
    ["From 3 February 2027, 14:00 until 4 February 2027, 01:00, usage counts 4 times as much (your entry)."]);
});

test("closer than 60 days to now the year stays out, across the turn of the year", async () => {
  for (const [now, start, shown] of [
    [NEW_YEAR, NEW_YEAR - 60 * DAY + 1, false], [NEW_YEAR, NEW_YEAR - 60 * DAY, true],
    [NEW_YEAR - DAY, NEW_YEAR - DAY + 60 * DAY - 1, false], [NEW_YEAR - DAY, NEW_YEAR - DAY + 60 * DAY, true],
  ]) {
    // The 60th day before 1 January 2027 is in November 2026, the 60th after 31 December in February or March 2027.
    const [sentence] = await since("de", now, start);
    assert.equal(/ 202[67] zählt/.test(sentence), shown, sentence);
  }
  assert.match((await since("de", NEW_YEAR, at(2026, 12, 20)))[0], /^Seit 20\. Dezember zählt/);
});

test("the factor reads as a number of the language, one as normal", async () => {
  for (const [factor, de, en] of [
    [1, "normal", "normally"], [1.001, "normal", "normally"], [0.5, "0,5-mal so viel", "0.5 times as much"],
    [0.25, "0,25-mal so viel", "0.25 times as much"], [0.333333, "0,33-mal so viel", "0.33 times as much"],
    [20, "20-mal so viel", "20 times as much"], [2.0, "2-mal so viel", "2 times as much"],
  ]) {
    const metering = state([own(OWN_FROM, OWN_TO, factor, "running")]);
    assert.deepEqual(sentences(await viewOf("de", { metering })), [`Bis 4. Februar 2027, 01:00 zählt Verbrauch ${de} (eigener Eintrag).`]);
    assert.deepEqual(sentences(await viewOf("en", { metering })), [`Until 4 February 2027, 01:00, usage counts ${en} (your entry).`]);
  }
});

test("several entries stand in the order they start, and announced or detected periods get no sentence", async () => {
  const metering = state([
    { ...own(at(2027, 2, 3), at(2027, 2, 5), 0.5, "upcoming"), source: "announced" },
    { ...own(at(2027, 2, 3), at(2027, 2, 5), 0.5, "upcoming"), source: "detected" },
    own(at(2027, 2, 6), at(2027, 2, 7), 3, "upcoming"),
  ], [lasting(at(2026, 2, 3), 4)]);
  const out = sentences(await viewOf("de", { metering }));
  assert.equal(out.length, 2, out.join("\n"));
  assert.match(out[0], /^Seit 3\. Februar/);
  assert.match(out[1], /^Von 6\. Februar 2027, 00:00 bis/);
});

test("more than three entries: three show, the rest behind a button, and nothing is lost", async () => {
  // Two that ended long ago rank below the lasting change and the two that still count.
  const metering = state([
    own(at(2026, 1, 1), at(2026, 1, 2), 2, "ended"), own(at(2026, 1, 3), at(2026, 1, 4), 3, "ended"),
    own(at(2027, 2, 3), at(2027, 2, 4), 5, "running"), own(at(2027, 2, 6), at(2027, 2, 7), 6, "upcoming"),
  ], [lasting(at(2025, 12, 1), 4)]);
  const page = await runPage(liveData("de", { week: { ...structuredClone(sample.week), metering } }));
  const view = () => page.el("view").innerHTML;
  const factors = () => sentences(view()).map(s => Number(s.match(/(\d)-mal/)[1]));
  assert.deepEqual(factors(), [4, 5, 6]);
  assert.match(view(), /<button type="button" id="ownMoreBtn" aria-expanded="false">Mehr zeigen \(2\)<\/button>/);
  page.el("ownMoreBtn").onclick();
  await page.settle();
  assert.deepEqual(factors(), [4, 2, 3, 5, 6]);
  assert.match(view(), /id="ownMoreBtn" aria-expanded="true">Weniger zeigen</);
  page.el("ownMoreBtn").onclick();
  await page.settle();
  assert.deepEqual(factors(), [4, 5, 6]);
});

test("three entries need no button", async () => {
  const metering = state([], [lasting(1, 2), lasting(3601, 3), lasting(7201, 4)]);
  const view = await viewOf("en", { metering });
  assert.equal(sentences(view).length, 3);
  assert.doesNotMatch(view, /ownMoreBtn/);
});

test("broken or missing values give no sentence and no error", async () => {
  const good = own(OWN_FROM, OWN_TO, 4, "running");
  const periods = [null, 1, "x", [], {}, { ...good, start: null }, { ...good, end: null }, { ...good, end: "soon" },
    { ...good, end: 1e20 }, { ...good, start: 1e20 }, { ...good, factor: null }, { ...good, factor: "4" },
    { ...good, factor: 0 }, { ...good, factor: -1 }, { ...good, factor: 0.001 }, { ...good, phase: "later" },
    { ...good, phase: undefined }, { ...good, source: undefined }];
  const changes = [null, "x", {}, { start: null, factor: 4 }, { start: 1e20, factor: 4 }, { start: OWN_FROM }, { start: OWN_FROM, factor: "4" }];
  const older = structuredClone(sample.week);
  delete older.metering;
  for (const metering of [...periods.map(p => state([p], [])), ...changes.map(c => state([], [c])),
    state("x", "y"), state(null, null), state({}, {}), "x", 5]) {
    const view = await viewOf("de", { metering });
    assert.match(view, /class="kpis"/, "the page is complete");
    assert.doesNotMatch(view, OWN, JSON.stringify(metering));
    assert.doesNotMatch(view, /NaN|undefined|\[object|Invalid/);
  }
  assert.doesNotMatch(await viewOf("de", older), OWN);
});

test("a core without `changes` still shows the entries with an end", async () => {
  assert.equal(sentences(await viewOf("de", { metering: state([own(OWN_FROM, OWN_TO, 4, "running")]) })).length, 1);
});

test("folded, an ended entry that stays visible keeps its place in time", async () => {
  const metering = state([
    own(at(2026, 1, 1), at(2026, 1, 2), 2, "ended"), own(at(2026, 1, 3), at(2026, 1, 4), 3, "ended"),
    own(at(2027, 2, 3), at(2027, 2, 4), 5, "running"),
  ], [lasting(at(2025, 12, 1), 4)]);
  const out = sentences(await viewOf("de", { metering }));
  assert.deepEqual(out.map(s => Number(s.match(/(\d)-mal/)[1])), [4, 3, 5]);
});
