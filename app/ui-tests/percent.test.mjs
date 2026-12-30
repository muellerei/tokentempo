// What a percent of the week limit brought: the badge next to the stage, the sentence under the week
// bar, the foldable section with its two charts and the two switches in the settings. Runs the real page.
import { test } from "node:test";
import assert from "node:assert/strict";
import { liveData, openSettings, runPage, sample } from "./pageharness.mjs";

const at = (month, day, hour = 12) => Date.UTC(2026, month - 1, day, hour) / 1000;
const FROM = at(12, 21);
const UNTIL = at(13, 4); // 4 January of the next year
const RESET = sample.week.resets_at;
const WEEK = 7 * 86400;

const change = (phase, ratio) => ({ from: FROM, until: phase === "ended" ? UNTIL : null, ratio, phase });
const week = (back, value, extra = {}) => ({ reset: RESET - back * WEEK, value, points: 61, tokens: Math.round(value * 61), opus_share: 0.42, changed: null, running: back === 0, ...extra });
const course = () => Array.from({ length: 112 }, (_, i) => [FROM - (111 - i) * 10800, 5 + (i % 5) / 2]);
const values = (extra = {}) => ({
  now: 10.5, usual: 6.2, weeks: [week(2, 6.1), week(1, 6.3), week(0, 10.5, { changed: "more" })],
  course: course(), usual_range: [5.1, 7.2], ...extra,
});

function data(language, extra = {}) {
  const d = liveData(language);
  d.week = { ...d.week, percent_change: null, tokens_per_point: values(), ...extra };
  return d;
}
const OPEN = { "tokentempo.settings": JSON.stringify({ showPercent: true }) };
const viewOf = async (d, options = {}) => (await runPage(d, options)).el("view").innerHTML;
const opened = async (language, extra = {}) => sectionOf(await viewOf(data(language, extra), { stored: OPEN }));
const sectionOf = view => view.match(/<section id="percentSection">[\s\S]*?<\/section>/)?.[0] ?? "";
const dirrow = view => view.match(/<div class="dirrow">[\s\S]*?<\/div>/)[0];
const BAD = /NaN|undefined|Infinity|\bnull\b|\[object/;

// -------------------------------------------------------------- badge and sentence

const ROWS = [
  ["running", 1.8, {
    de: ["1 % reicht weiter", "Seit etwa 21. Dezember bringt ein Prozent deutlich mehr als üblich."],
    en: ["1 % goes further", "Since about 21 December, one percent has gone much further than usual."],
  }],
  ["running", 0.6, {
    de: ["1 % reicht weniger weit", "Seit etwa 21. Dezember bringt ein Prozent deutlich weniger als üblich."],
    en: ["1 % goes less far", "Since about 21 December, one percent has gone much less far than usual."],
  }],
  ["ended", 1.8, {
    de: [null, "Etwa vom 21. Dezember bis 4. Januar brachte ein Prozent deutlich mehr als üblich."],
    en: [null, "From about 21 December to 4 January, one percent went much further than usual."],
  }],
  ["ended", 0.6, {
    de: [null, "Etwa vom 21. Dezember bis 4. Januar brachte ein Prozent deutlich weniger als üblich."],
    en: [null, "From about 21 December to 4 January, one percent went much less far than usual."],
  }],
];
const ANY = /1 % reicht|1 % goes|bringt ein Prozent deutlich|brachte ein Prozent deutlich|one percent (has gone|went)/;

for (const [phase, ratio, texts] of ROWS) {
  for (const language of ["de", "en"]) {
    test(`${language}: ${phase} ${ratio > 1 ? "more" : "less"} gives its badge and sentence, with and without announced periods`, async () => {
      const [badge, sentence] = texts[language];
      const metering = { factor: 1, repriced_weeks: 0, periods: [{ start: FROM, end: UNTIL, factor: 0.5, phase: "running" }] };
      for (const extra of [{}, { metering }]) {
        const view = await viewOf(data(language, { percent_change: change(phase, ratio), ...extra }));
        const under = view.slice(0, view.indexOf("<section"));
        assert.ok(under.includes(sentence), under);
        assert.ok(under.indexOf(sentence) > under.indexOf('viewBox="0 0 360 34"'), "under the week bar");
        if (badge) {
          assert.match(dirrow(view), new RegExp(`<span class="badge pct [^"]*"><span class="sym" aria-hidden="true">.</span>${badge}</span>`));
          assert.doesNotMatch(dirrow(view), /<button/, "the badge is no button");
          assert.equal(view.split(badge).length, 2, "once, not in the 5-hour window");
        } else {
          assert.doesNotMatch(view, /1 % (reicht|goes)/);
        }
      }
    });
  }
}

test("no change, an older core or a broken field gives neither badge nor sentence", async () => {
  const older = data("de");
  delete older.week.percent_change;
  delete older.week.tokens_per_point;
  const broken = [older, data("de"), ...[
    {}, "x", 5, { phase: "running", ratio: 1.8 }, { ...change("running", 1.8), from: "x" }, { ...change("running", 1.8), ratio: null },
    { ...change("running", 1) }, { ...change("running", 0) }, { ...change("ended", 1.8), until: null }, { ...change("running", 1.8), phase: "soon" },
  ].map(percent_change => data("de", { percent_change }))];
  for (const d of broken) {
    const view = await viewOf(d, { stored: OPEN });
    assert.match(view, /class="kpis"/);
    assert.doesNotMatch(view, ANY, JSON.stringify(d.week.percent_change));
    assert.doesNotMatch(view, BAD);
  }
});

test("a promotion is only named among the possible reasons, a discount never", async () => {
  for (const [language, word, never] of [["de", /Aktion/g, /Rabatt/], ["en", /promotion/g, /discount/i]]) {
    for (const [phase, ratio] of ROWS) {
      const view = await viewOf(data(language, { percent_change: change(phase, ratio) }), { stored: OPEN });
      const reasons = view.match(language === "de" ? /Mögliche Gründe: eine Aktion/g : /Possible reasons: a promotion/g);
      assert.equal(reasons?.length, 1);
      assert.equal(view.match(word).length, 1);
      assert.doesNotMatch(view, never);
    }
  }
});

// -------------------------------------------------------------- the fold

test("the section stands after the earlier weeks once two weeks have a value", async () => {
  const view = await viewOf(data("de"));
  const place = text => view.indexOf(text);
  assert.ok(place('id="percentSection"') > place("Endstand der letzten Wochen"));
  assert.ok(place('id="percentSection"') < place("Dein Rhythmus"));
});

test("one week, also in two parts, no values or an older core give no section", async () => {
  const older = data("de");
  delete older.week.tokens_per_point;
  const cases = [older, ...[null, {}, "x", values({ weeks: [] }), values({ weeks: null }), values({ weeks: [week(0, 6)] }),
    values({ weeks: [week(0, 6), week(0, 9, { changed: "more" })] }), values({ weeks: [week(1, 6), week(0, null)] }),
    values({ weeks: [week(1, 6), null, "x"] })].map(tokens_per_point => data("de", { tokens_per_point }))];
  for (const d of cases) assert.equal(sectionOf(await viewOf(d, { stored: OPEN })), "", JSON.stringify(d.week.tokens_per_point));
});

test("without a stored state the section is closed, also while a change runs", async () => {
  for (const [language, title, line] of [["de", "Was ein Prozent bringt", "10,5 Mio., üblich 6,2"], ["en", "What one percent buys", "10.5M, usually 6.2"]]) {
    const out = sectionOf(await viewOf(data(language, { percent_change: change("running", 1.8) })));
    assert.match(out, /<h2[^>]*><button type="button" id="percentBtn" aria-expanded="false">/);
    assert.ok(out.includes(title));
    assert.ok(out.replace(/<[^>]*>/g, "").includes(line), out);
    assert.doesNotMatch(out, /<svg/);
    assert.doesNotMatch(out, ANY);
  }
});

test("the closed line copes with a missing value of this week or a missing usual one", async () => {
  const text = async over => sectionOf(await viewOf(data("de", { tokens_per_point: values(over) }))).replace(/<[^>]*>/g, "");
  assert.match(await text({ now: null }), /diese Woche noch zu wenig Verbrauch/);
  const noUsual = await text({ usual: null });
  assert.match(noUsual, /10,5 Mio\./);
  assert.doesNotMatch(noUsual, /üblich/);
});

test("the heading opens and closes it, keeps the keyboard focus, and the state outlives a refresh and a restart", async () => {
  const d = data("de");
  const page = await runPage(d);
  const out = () => sectionOf(page.el("view").innerHTML);
  page.log.calls.length = 0;
  page.el("percentBtn").onclick({ detail: 0 });
  await page.settle();
  assert.match(out(), /aria-expanded="true"/);
  assert.equal(out().match(/<svg viewBox/g).length, 2, "both charts");
  assert.equal(page.log.focused, "percentBtn");
  assert.equal(page.log.calls.length, 0, "drawn from the data in hand");
  assert.equal(JSON.parse(page.log.stored["tokentempo.settings"]).showPercent, true);
  page.tick();
  await page.settle();
  assert.match(out(), /aria-expanded="true"/);
  const again = await runPage(d, { stored: page.log.stored });
  assert.match(sectionOf(again.el("view").innerHTML), /aria-expanded="true"/);
  again.el("percentBtn").onclick({ detail: 1 });
  await again.settle();
  assert.match(sectionOf(again.el("view").innerHTML), /aria-expanded="false"/);
  assert.equal(JSON.parse(again.log.stored["tokentempo.settings"]).showPercent, false);
  assert.equal(again.log.focused, undefined, "a mouse click draws no focus ring");
});

// -------------------------------------------------------------- the content

test("open: the values, the sentence with the reasons and the notes in both languages", async () => {
  const de = await opened("de", { percent_change: change("running", 1.8) });
  const plain = de.replace(/<[^>]*>/g, "");
  assert.match(plain, /10,5 Mio\. Tokens je Prozent in dieser Woche, üblich sind 6,2/);
  assert.match(plain, /Seit etwa 21\. Dezember bringt ein Prozent deutlich mehr als üblich\. Mögliche Gründe: eine Aktion, ein anderer Tarif, andere Modelle oder weniger Arbeit auf claude\.ai\./);
  assert.match(plain, /Höher heißt: mehr Arbeit fürs gleiche Limit\. Die Linie ist der übliche Wert\. Gezählt wird nur Claude Code, gelesener Cache zu einem Zehntel\. Arbeit auf claude\.ai drückt den Wert, mehr Sonnet hebt ihn\./);
  assert.match(plain, /Verlauf über jeweils 48 Stunden/);
  const en = (await opened("en", { percent_change: change("ended", 0.6) })).replace(/<[^>]*>/g, "");
  assert.match(en, /10\.5 million tokens per percent this week, usually 6\.2/);
  assert.match(en, /From about 21 December to 4 January, one percent went much less far than usual\. Possible reasons: a promotion, a different plan, other models or more work on claude\.ai\./);
  assert.match(en, /Course over 48 hours each/);
});

test("open: without a change there is no sentence and no change line", async () => {
  const out = await opened("de");
  assert.doesNotMatch(out, /Mögliche Gründe|Veränderung/);
});

test("open: the change line stands at the start, in the colour of its direction", async () => {
  for (const [language, ratio, color, word] of [["de", 1.8, "ok", "Veränderung"], ["en", 0.6, "warn", "Change"]]) {
    const out = await opened(language, { percent_change: change("running", ratio) });
    assert.match(out, new RegExp(`<line class="change"[^>]*stroke="var\\(--${color}\\)"[^>]*/><text[^>]*>${word}</text>`));
    const early = await opened(language, { percent_change: { ...change("running", ratio), from: FROM - 60 * 86400 } });
    assert.doesNotMatch(early, /class="change"/, "a start before the course has no line");
  }
});

test("open: one bar per entry, colour and mark for a change, the hint names all figures", async () => {
  const weeks = [week(3, 6), week(2, 6.1), week(1, 6.2), week(1, 9.9, { changed: "more", points: 20, tokens: 198 }), week(0, 3.1, { changed: "less", opus_share: null })];
  const out = await opened("de", { tokens_per_point: values({ weeks }) });
  const bars = out.match(/<rect class="bar"[^>]*>/g);
  assert.equal(bars.length, 5);
  assert.match(bars[0], /fill="var\(--muted\)"/);
  assert.match(bars[3], /fill="var\(--ok\)"/);
  assert.match(bars[4], /fill="var\(--warn\)"/);
  assert.equal(out.match(/<text[^>]*class="mark"[^>]*>▲</g).length, 1);
  assert.equal(out.match(/<text[^>]*class="mark"[^>]*>▼</g).length, 1);
  assert.match(out, /▲ mehr als üblich/);
  assert.match(out, /▼ weniger als üblich/);
  assert.match(out, /<title>9,9 Mio\. Tokens je Prozent\n20 Punkte, 198 Mio\. Tokens\nAnteil Opus 42 %\nmehr als üblich<\/title>/);
  assert.match(out, /<title>3,1 Mio\. Tokens je Prozent\n61 Punkte, 189 Mio\. Tokens\nweniger als üblich<\/title>/);
  assert.equal(out.match(/>\d\d\.\d\d<\/text>/g).filter((label, i, all) => all.indexOf(label) !== i).length, 0, "a split week is labelled once");
  assert.match(out, />diese<\/text>/);
  assert.match(out, /<svg [^>]*role="img" aria-label="Mio\. Tokens je Prozent und Woche"/);
  assert.match(out, /<svg [^>]*role="img" aria-label="Mio\. Tokens je Prozent, gleitend über 48 Stunden"/);
  assert.doesNotMatch(await opened("de", { tokens_per_point: values({ weeks: [week(1, 6), week(0, 7)] }) }), /▲|▼/);
});

test("open: many split weeks keep the date labels apart", async () => {
  const weeks = [7, 6, 5, 4, 3, 2, 1, 0].flatMap(b => [week(b, 6), week(b, 9, { changed: "more" }), week(b, 4, { changed: "less" })]);
  const out = await opened("en", { tokens_per_point: values({ weeks }) });
  assert.equal(out.match(/<rect class="bar"/g).length, 24);
  const xs = [...out.matchAll(/<text class="date" x="([\d.]+)"/g)].map(m => Number(m[1]));
  assert.ok(xs.length >= 4);
  for (let i = 1; i < xs.length; i++) assert.ok(xs[i] - xs[i - 1] >= 32, `${xs[i - 1]} ${xs[i]}`);
  assert.doesNotMatch(out, /class="value"/, "no room for figures on the bars");
  assert.doesNotMatch(out, BAD);
});

test("open: two unsplit weeks side by side between split ones do not print their dates over each other", async () => {
  const split = back => [week(back, 6), week(back, 9, { changed: "more" }), week(back, 4, { changed: "less" })];
  const weeks = [...[7, 6, 5, 4, 3, 2].flatMap(split), week(1, 6), week(0, 7)];
  const xs = [...(await opened("en", { tokens_per_point: values({ weeks }) })).matchAll(/<text class="date" x="([\d.]+)"/g)].map(m => Number(m[1]));
  for (let i = 1; i < xs.length; i++) assert.ok(xs[i] - xs[i - 1] >= 32, `${xs[i - 1]} ${xs[i]}`);
});

test("open: not enough usage this week keeps the charts", async () => {
  for (const [language, sentence] of [["de", "diese Woche noch zu wenig Verbrauch"], ["en", "not enough usage this week yet"]]) {
    const out = await opened(language, { tokens_per_point: values({ now: null }) });
    assert.ok(out.includes(sentence));
    assert.equal(out.match(/<svg viewBox/g).length, 2);
    assert.doesNotMatch(out, BAD);
  }
});

test("open: without a usual value there is no line and no word about it", async () => {
  const out = await opened("de", { tokens_per_point: values({ usual: null }) });
  assert.doesNotMatch(out, /üblich sind|Die Linie ist|class="usual"/);
  assert.match(await opened("de"), /class="usual"/);
});

test("open: without a usual spread there is no band and no key for it", async () => {
  for (const usual_range of [null, undefined, [], [5], ["a", 6]]) {
    const out = await opened("de", { tokens_per_point: values({ usual_range }) });
    assert.doesNotMatch(out, /var\(--band\)|übliche Spanne/);
    assert.doesNotMatch(out, BAD);
  }
  assert.match(await opened("de"), /übliche Spanne/);
});

test("open: a course that starts empty, has gaps and lone points draws only what it has", async () => {
  const t = i => FROM - (20 - i) * 10800;
  const gappy = [[t(0), null], [t(1), null], [t(2), 6], [t(3), 7], [t(4), null], [t(5), 8], [t(6), null], [t(7), 6], [t(8), 6]];
  const out = await opened("de", { tokens_per_point: values({ course: gappy }) });
  assert.equal(out.match(/<polyline/g).length, 2);
  assert.equal(out.match(/<circle/g).length, 1);
  assert.equal(out.match(/<rect class="hit"/g).length, 5);
  assert.doesNotMatch(out, BAD);
});

const chartOf = out => out.match(/<p class="sub">[\s\S]*?<\/svg>/)[0];
const xs = chart => [...chart.matchAll(/<polyline points="([^"]*)"/g)].flatMap(m => m[1].split(" ").map(p => +p.split(",")[0]));
const dates = chart => [...chart.matchAll(/y="130" text-anchor="middle">([^<]*)</g)].map(m => m[1]);

test("open: the course begins at the first value and keeps its later gaps", async () => {
  const measured = course().map(([t, v], i) => [t, i >= 50 && i < 60 ? null : v]);
  const empty = Array.from({ length: 300 }, (_, i) => [measured[0][0] - (300 - i) * 10800, null]);
  const chart = chartOf(await opened("de", { tokens_per_point: values({ course: [...empty, ...measured] }) }));
  assert.equal(xs(chart)[0], 24, "the line begins at the left edge");
  assert.equal(xs(chart).at(-1), 356);
  assert.equal(chart.match(/<polyline/g).length, 2, "the later gap stays");
  assert.equal(chart, chartOf(await opened("de", { tokens_per_point: values({ course: measured }) })));
});

test("open: the dates of the course fit its length", async () => {
  const days = n => Array.from({ length: n * 8 + 1 }, (_, i) => [FROM - (n * 8 - i) * 10800, 6]);
  const chart = async n => chartOf(await opened("de", { tokens_per_point: values({ course: days(n) }) }));
  const shown = async n => dates(await chart(n));
  assert.deepEqual(await shown(56), ["30.10", "06.11", "13.11", "20.11", "27.11", "04.12", "11.12", "18.12"]);
  for (const n of [3, 9, 14, 30, 45]) {
    const labels = await shown(n);
    assert.ok(labels.length >= 3 && labels.length <= 8, `${n} days: ${labels}`);
    assert.equal(new Set(labels).size, labels.length, `${n} days: ${labels}`);
  }
  // A date is up to 36 units wide and the drawing ends at 360.
  for (let n = 1; n <= 56; n += 0.125) {
    const last = [...(await chart(n)).matchAll(/<text x="([^"]*)" y="130"/g)].at(-1);
    assert.ok(+last[1] <= 342, `${n} days: the last date stands at ${last[1]}`);
  }
});

test("open: an empty or unusable course leaves only the bars", async () => {
  for (const c of [[], null, "x", [[FROM, 6]], [[FROM, null], [FROM + 10800, null]], [[null, 6], "x", [FROM]], [[FROM, 6], [FROM, 7]]]) {
    const out = await opened("de", { tokens_per_point: values({ course: c }) });
    assert.equal(out.match(/<svg viewBox/g).length, 1, JSON.stringify(c));
    assert.doesNotMatch(out, /Verlauf über|übliche Spanne/);
    assert.doesNotMatch(out, BAD);
  }
});

test("open: zero and tiny values draw without broken numbers", async () => {
  for (const v of [0, 0.01]) {
    const out = await opened("de", { tokens_per_point: values({ now: v, usual: v, usual_range: [v, v], weeks: [week(1, v), week(0, v)], course: [[FROM, v], [FROM + 10800, v]] }) });
    assert.equal(out.match(/<svg viewBox/g).length, 2);
    assert.doesNotMatch(out, BAD);
  }
});

test("open: broken figures of one entry are left out, markup never gets through", async () => {
  const weeks = [week(2, 6), week(1, 7, { points: "<b>x</b>", tokens: 3, opus_share: "x", changed: "<b>y</b>" }), week(0, 8)];
  const out = await opened("de", { tokens_per_point: values({ weeks, now: "<i>", usual: {} }) });
  assert.doesNotMatch(out, /<b>x|<b>y|<i>/);
  assert.doesNotMatch(out, BAD);
  assert.match(out, /<title>7,0 Mio\. Tokens je Prozent<\/title>/);
});

test("the sample data shows the badge, the sentence and the section in the preview", async () => {
  const d = liveData("de");
  const view = await viewOf(d, { stored: OPEN });
  assert.match(view, /1 % reicht weiter/);
  assert.equal(sectionOf(view).match(/<svg viewBox/g).length, 2);
  assert.match(sectionOf(view), /Veränderung/);
  assert.doesNotMatch(view, BAD);
});

// -------------------------------------------------------------- the switches

const SWITCHES = ["detected_periods", "collect_names"];
const box = (dialog, name) => dialog.match(new RegExp(`<input type="checkbox" name="${name}"( checked)?>`));

async function settingsPage(extra = {}, options = {}) {
  const d = { ...data("de"), detected_periods: true, collect_names: true, ...extra };
  const page = await runPage(() => d, { onConfig: args => { if (args[1] in d && !options.configCode) d[args[1]] = args[2] === "on"; }, ...options });
  await openSettings(page);
  return { page, d, dialog: () => page.el("settingsDlg").innerHTML };
}
const flip = async (page, name, checked) => { await page.form.onchange({ target: { name, checked, value: "" } }); await page.settle(); };

for (const name of SWITCHES) {
  test(`${name}: the switch shows what json says and calls exactly its command`, async () => {
    for (const on of [true, false]) {
      const { dialog } = await settingsPage({ [name]: on });
      assert.equal(!!box(dialog(), name)[1], on);
    }
    const { page, dialog } = await settingsPage();
    for (const on of [false, true]) {
      page.log.calls.length = 0;
      await flip(page, name, on);
      assert.deepEqual(page.log.calls.map(a => a.join(" ")), [`config ${name} ${on ? "on" : "off"}`, "json --no-costs"]);
      assert.equal(!!box(dialog(), name)[1], on);
    }
  });

  test(`${name}: a core without the field gets no switch`, async () => {
    const { dialog } = await settingsPage({ [name]: undefined });
    assert.equal(box(dialog(), name), null);
    assert.ok(box(dialog(), SWITCHES.find(other => other !== name)));
  });

  test(`${name}: a refused call is reported and the switch keeps the state of the core`, async () => {
    const { page, dialog } = await settingsPage({}, { configCode: 1 });
    await flip(page, name, false);
    assert.match(dialog(), /role="alert">Die Einstellung konnte nicht geändert werden: invalid value/);
    assert.ok(box(dialog(), name)[1]);
  });
}

test("api_fallback: a refused call is reported as masked text and the switch keeps the state of the core", async () => {
  for (const before of [false, true]) {
    const { page, dialog } = await settingsPage({ api_fallback: before }, { onConfig: () => { throw new Error("config <b>unreadable</b>"); } });
    await flip(page, "fallback", !before);
    assert.match(dialog(), /role="alert">Die Einstellung konnte nicht geändert werden: config &lt;b&gt;unreadable&lt;\/b&gt;</);
    assert.equal(!!box(dialog(), "fallback")[1], before);
  }
});

test("api_fallback: an accepted call reads again and reports nothing", async () => {
  const { page, d, dialog } = await settingsPage({ api_fallback: false }, {
    onConfig: args => { d.api_fallback = args[2] === "on"; },
  });
  for (const on of [true, false]) {
    page.log.calls.length = 0;
    await flip(page, "fallback", on);
    assert.deepEqual(page.log.calls.map(a => a.join(" ")), [`config api_fallback ${on ? "on" : "off"}`, "json --no-costs"]);
    assert.equal(!!box(dialog(), "fallback")[1], on);
    assert.doesNotMatch(dialog(), /role="alert"/);
  }
});

test("switching off takes badge, sentence and colours back at once", async () => {
  const d = { ...data("de", { percent_change: change("running", 1.8) }), detected_periods: true, collect_names: true };
  const page = await runPage(() => d, {
    stored: OPEN,
    onConfig: args => {
      d.detected_periods = args[2] === "on";
      d.week.percent_change = null;
      d.week.tokens_per_point = values({ weeks: [week(1, 6), week(0, 10.5)] });
    },
  });
  assert.match(page.el("view").innerHTML, /1 % reicht weiter/);
  await openSettings(page);
  await flip(page, "detected_periods", false);
  const view = page.el("view").innerHTML;
  assert.doesNotMatch(view, ANY);
  assert.doesNotMatch(sectionOf(view), /var\(--ok\)|▲/);
});

test("a read that was already running does not stand in for the one after the switch", async () => {
  const { page } = await settingsPage();
  const answer = page.desktop.core;
  let release;
  const held = new Promise(resolve => { release = resolve; });
  let first = true;
  page.desktop.core = async args => {
    const hold = args[0] === "json" && first;
    if (hold) first = false;
    const result = await answer(args);
    if (hold) await held;
    return result;
  };
  page.log.calls.length = 0;
  page.tick();
  await page.settle();
  const done = flip(page, "detected_periods", false);
  await page.settle();
  release();
  await done;
  await page.settle();
  const calls = page.log.calls.map(a => a[0]);
  assert.ok(calls.lastIndexOf("json") > calls.indexOf("config"), calls.join(" "));
});

// -------------------------------------------------------------- the texts of the switches

const TEXTS = {
  de: [
    "Erkennen, wenn ein Prozent mehr oder weniger bringt",
    "Zeigt es an der Woche an. Brachte ein Prozent eine Zeit lang deutlich mehr, rechnet die Prognose diese Zeit nach ihrem Ende um.",
    "Namen von Projekten und Branches speichern",
    "Damit zeigen die Kosten, wie viele Prozentpunkte jedes Projekt verbraucht hat. Gespeichert werden auch Ordner, Agentenrollen, Skills und MCP-Server, bis zu 400 Tage, nur auf diesem Mac. Ausgeschaltet kommen keine neuen Namen dazu, gespeicherte lassen sich hier entfernen.",
  ],
  en: [
    "Detect when a percent brings more or less",
    "Shows it with the week. If a percent brought clearly more for a while, the forecast converts that time once it has ended.",
    "Store names of projects and branches",
    "With them, the costs show how many percentage points each project used. Folders, agent roles, skills and MCP servers are stored too, for up to 400 days, only on this Mac. Switched off, no new names are added, and stored ones can be removed here.",
  ],
};

for (const language of ["de", "en"]) {
  test(`${language}: the two switches say what they do`, async () => {
    const page = await runPage({ ...data(language), detected_periods: true, collect_names: true });
    const dialog = await openSettings(page);
    for (const text of TEXTS[language]) assert.ok(dialog.includes(`>${text}<`), text);
  });
}

// -------------------------------------------------------------- removing the stored names

const FORGET = {
  de: {
    button: "Gespeicherte Namen entfernen",
    question: "Gespeicherte Namen endgültig entfernen? Die Zahlen bleiben. Die Kosten zeigen weiter Namen aus den Protokollen von Claude Code, auch in Backups können noch welche stehen.",
    yes: "Entfernen", no: "Abbrechen",
    done: "Gespeicherte Namen entfernt.",
    failed: "Das Entfernen der Namen ist nicht abgeschlossen: ",
  },
  en: {
    button: "Remove stored names",
    question: "Remove the stored names for good? The numbers stay. The costs still show names from the session logs of Claude Code, and backups may contain some too.",
    yes: "Remove", no: "Cancel",
    done: "Stored names removed.",
    failed: "Removing the names is not finished: ",
  },
};
const FORGET_CALL = "collect --forget-names";
const has = (dialog, id) => dialog.includes(`id="${id}"`);
const buttonOf = (dialog, id) => dialog.match(new RegExp(`<button[^>]*id="${id}"[^>]*>[^<]*</button>`))?.[0] ?? "";

// `answer` is what the core answers to the removal, an Error stands for a call that fails in the shell;
// `hold` keeps the answer back until `release()`.
async function forgetPage({ language = "de", extra = {}, answer = { code: 0, stdout: "ok\n", stderr: "" }, hold = false } = {}) {
  const d = { ...data(language), detected_periods: true, collect_names: false, names_stored: true, ...extra };
  const page = await runPage(() => d, { onConfig: args => { d[args[1]] = args[2] === "on"; } });
  const core = page.desktop.core;
  let release;
  const held = new Promise(resolve => { release = resolve; });
  page.desktop.core = async args => {
    if (args[1] !== "--forget-names") return core(args);
    page.log.calls.push(args);
    if (hold) await held;
    if (answer instanceof Error) throw answer;
    if (answer.code === 0) d.names_stored = false;
    return answer;
  };
  await openSettings(page);
  page.log.calls.length = 0;
  const dialog = () => page.el("settingsDlg").innerHTML;
  const click = async id => { page.el(id).onclick(); await page.settle(); };
  const calls = () => page.log.calls.map(a => a.join(" "));
  return { page, d, dialog, click, calls, release };
}

for (const language of ["de", "en"]) {
  test(`${language}: the button stands under the note of the switch and asks before it removes`, async () => {
    const t = FORGET[language];
    const { page, dialog, click, calls } = await forgetPage({ language });
    assert.match(buttonOf(dialog(), "forgetBtn"), new RegExp(`type="button".*>${t.button}<`));
    assert.ok(dialog().indexOf('id="forgetBtn"') > dialog().indexOf(TEXTS[language][3]), "under the note");
    await click("forgetBtn");
    assert.deepEqual(calls(), [], "the first click only asks");
    assert.ok(dialog().includes(t.question));
    assert.ok(!has(dialog(), "forgetBtn"), "the button gives way to the question");
    assert.match(buttonOf(dialog(), "forgetCancelBtn"), new RegExp(`type="button".*>${t.no}<`));
    assert.match(buttonOf(dialog(), "forgetConfirmBtn"), new RegExp(`type="button".*>${t.yes}<`));
    assert.ok(dialog().indexOf('id="forgetCancelBtn"') < dialog().indexOf('id="forgetConfirmBtn"'));
    assert.equal(page.log.focused, "forgetCancelBtn");
    await click("forgetCancelBtn");
    assert.deepEqual(calls(), []);
    assert.ok(has(dialog(), "forgetBtn") && !dialog().includes(t.question));
    assert.equal(page.log.focused, "forgetBtn");
  });

  test(`${language}: removing calls the core once, reads again and says so`, async () => {
    const t = FORGET[language];
    const { dialog, click, calls } = await forgetPage({ language });
    await click("forgetBtn");
    await click("forgetConfirmBtn");
    assert.deepEqual(calls(), [FORGET_CALL, "json --no-costs"]);
    assert.ok(!has(dialog(), "forgetBtn") && !has(dialog(), "forgetConfirmBtn"));
    assert.ok(dialog().includes(`role="status">${t.done}<`), dialog());
  });

  test(`${language}: a refusal of the core arrives escaped and the button stays`, async () => {
    const t = FORGET[language];
    // The core explains itself on stdout; a warning on stderr must not take its place. The names are
    // already gone from the rows when only the rebuild of the file fails.
    const answer = { code: 1, stdout: "Run it again <now> & \"then\".\n", stderr: "tokentempo: warning: noise\n" };
    const { page, d, dialog, click, calls } = await forgetPage({ language, answer });
    await click("forgetBtn");
    d.names_stored = false;
    await click("forgetConfirmBtn");
    assert.ok(dialog().includes(`role="alert">${t.failed}Run it again &lt;now&gt; &amp; &quot;then&quot;.<`), dialog());
    assert.ok(!dialog().includes(t.done));
    assert.ok(has(dialog(), "forgetBtn"), "only a second run can finish the job");
    assert.doesNotMatch(buttonOf(dialog(), "forgetBtn"), /disabled/);
    page.log.calls.length = 0;
    await click("forgetBtn");
    await click("forgetConfirmBtn");
    assert.equal(calls()[0], FORGET_CALL);
    await openSettings(page);
    assert.ok(!has(dialog(), "forgetBtn"), "gone after the window is opened again");
    assert.doesNotMatch(dialog(), /role="alert"/);
  });
}

test("a call that fails in the shell or in a crash of the core is reported too", async () => {
  for (const [answer, text] of [
    [new Error("core timed out after 100 s"), "core timed out after 100 s"],
    [{ code: 1, stdout: "", stderr: "Traceback\n" }, "Traceback"],
    [{ code: 2, stdout: "", stderr: "" }, "exit 2"],
  ]) {
    const { dialog, click } = await forgetPage({ answer });
    await click("forgetBtn");
    await click("forgetConfirmBtn");
    assert.ok(dialog().includes(`role="alert">${FORGET.de.failed}${text}<`), text);
    assert.ok(has(dialog(), "forgetBtn"));
  }
});

test("no button while names are collected, while none are stored or with an older core", async () => {
  for (const extra of [{ collect_names: true }, { names_stored: false }, { names_stored: null }, { names_stored: undefined }, { collect_names: undefined }]) {
    const { dialog } = await forgetPage({ extra });
    assert.ok(!has(dialog(), "forgetBtn"), JSON.stringify(extra));
  }
});

test("the button is locked while the removal runs and no second call starts", async () => {
  const { page, dialog, click, calls, release } = await forgetPage({ hold: true });
  await click("forgetBtn");
  await click("forgetConfirmBtn");
  assert.match(buttonOf(dialog(), "forgetBtn"), / disabled/);
  await click("forgetConfirmBtn");
  // Closing and opening again must not unlock it.
  await openSettings(page);
  assert.match(buttonOf(dialog(), "forgetBtn"), / disabled/);
  await click("forgetBtn");
  await click("forgetConfirmBtn");
  assert.deepEqual(calls(), [FORGET_CALL]);
  release();
  await page.settle();
  assert.ok(dialog().includes(FORGET.de.done));
});

test("opening the window again or flipping a switch drops the question", async () => {
  const { page, dialog, click, calls } = await forgetPage();
  await click("forgetBtn");
  await openSettings(page);
  assert.ok(!dialog().includes(FORGET.de.question) && has(dialog(), "forgetBtn"));
  for (const target of [{ name: "detected_periods", checked: false }, { name: "showGuard", checked: true }]) {
    await click("forgetBtn");
    await flip(page, target.name, target.checked);
    assert.ok(!dialog().includes(FORGET.de.question), target.name);
    assert.ok(has(dialog(), "forgetBtn"), target.name);
  }
  assert.ok(!calls().includes(FORGET_CALL));
});

test("a read that was already running does not stand in for the one after the removal", async () => {
  const { page, click, calls } = await forgetPage();
  const answer = page.desktop.core;
  let release;
  const held = new Promise(resolve => { release = resolve; });
  let first = true;
  page.desktop.core = async args => {
    const hold = args[0] === "json" && first;
    if (hold) first = false;
    const result = await answer(args);
    if (hold) await held;
    return result;
  };
  page.tick();
  await page.settle();
  await click("forgetBtn");
  await click("forgetConfirmBtn");
  release();
  await page.settle();
  assert.ok(calls().lastIndexOf("json --no-costs") > calls().indexOf(FORGET_CALL), calls().join(" | "));
});

// -------------------------------------------------------------- the changed plan

const PLAN = {
  de: "Abo gewechselt? `tokentempo metering add` rechnet frühere Wochen um.",
  en: "Changed plans? `tokentempo metering add` converts earlier weeks.",
};

test("open: a running change to less names how to convert the earlier weeks, nothing else does", async () => {
  for (const language of ["de", "en"]) {
    assert.ok((await opened(language, { percent_change: change("running", 0.6) })).includes(PLAN[language]));
    for (const percent_change of [change("running", 1.8), change("ended", 0.6), change("ended", 1.8), null]) {
      assert.ok(!(await opened(language, { percent_change })).includes(PLAN[language]), JSON.stringify(percent_change));
    }
    const closed = await viewOf(data(language, { percent_change: change("running", 0.6) }));
    assert.ok(!closed.includes(PLAN[language]), "not in the closed section");
  }
});
