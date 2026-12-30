// Tests for the guard and costs sections of index.html, fed with the JSON contract of the core.
// The functions are cut out of the page script and run in a bare context, without a DOM.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const html = readFileSync(new URL("../ui/index.html", import.meta.url), "utf8");
const helpers = ["txt", "TP", "word", "esc", "fmt", "int", "share", "spanText", "sinceWeek", "when", "finite", "isObj"].map(name => {
  const m = html.match(new RegExp(`^ *const ${name} = .*;$`, "m"));
  assert.ok(m, `helper ${name} not found in index.html`);
  return m[0];
});
const start = html.indexOf("function table(");
const end = html.indexOf("// ---------------------------------------------------------------- view");
assert.ok(start > 0 && end > start, "sections not found in index.html");
const win = { window: null };
win.window = win;
vm.runInNewContext(readFileSync(new URL("../ui/texts.js", import.meta.url), "utf8"), win);
const load = lang => vm.runInNewContext(`${helpers.join("\n")}\n${html.slice(start, end)}\n({ guardSection, costsSection });`, { I18N: win.texts.create(lang) });
const { guardSection, costsSection } = load("de");
const english = load("en");

const guard = extra => ({
  window_days: 7, starts: 11,
  decisions: { none: 0, hint: 9, ask: 0, ask_unattended: 0, missing: 2 },
  families: { sonnet: 10, haiku: 1 },
  levels: { onpace: 9, missing: 2 },
  ...extra,
});

test("guard: levels from the new contract are shown per level at the start", () => {
  const out = guardSection(guard({ levels: { onpace: 9, ease: 2 } }));
  assert.match(out, /Je Lage beim Start/);
  assert.match(out, /im Plan 9/);
  assert.match(out, /bremsen 2/);
});

test("guard: a missing level or decision reads as missing, unknown level as budget unknown", () => {
  const out = guardSection(guard({ levels: { missing: 1, unknown: 3 } }));
  assert.match(out, /fehlt 1/);
  assert.match(out, /Budget unbekannt 3/);
  assert.match(guardSection(guard()), /<td class="wrap">fehlt<\/td><td class="r">2<\/td>/);
});

test("guard: the old field name is not read", () => {
  assert.doesNotMatch(guardSection(guard({ levels: undefined, lagen: { onpace: 5 } })), /Je Stufe/);
});

const costs = extra => ({
  window_days: 7, total_weighted: 312000000,
  main: { weighted: 180000000, families: { opus: { weighted: 180000000 } } },
  subagent: { weighted: 132000000, families: { sonnet: { weighted: 132000000 } } },
  features: [
    { project: "/x/app", feature: "admin-area", kind: "feature", weighted: 45000000 },
    { project: "/x/app", feature: null, kind: "no_feature", weighted: 30000000 },
    { project: "/x/tool", feature: null, kind: "no_branch", weighted: 21000000 },
  ],
  roles: [
    { role: "builder", family: "sonnet", agents: 108, weighted: 70000000 },
    { role: "unknown", family: "haiku", agents: 12, weighted: 9000000 },
  ],
  ...extra,
});

test("costs: items without a branch are named by kind, not by the feature text", () => {
  const out = costsSection(costs());
  assert.match(out, /app \/ admin-area/);
  assert.match(out, /app \/ ohne Feature/);
  assert.match(out, /tool \/ ohne Branch/);
});

test("costs: a null feature of an unknown kind does not print null", () => {
  const out = costsSection(costs({ features: [{ project: "/x/app", feature: null, kind: "other", weighted: 5 }] }));
  assert.doesNotMatch(out, /null/);
  assert.match(out, /app \/ \?/);
});

test("costs: the role unknown reads as unknown", () => {
  const out = costsSection(costs());
  assert.match(out, /<td class="wrap">unbekannt<\/td>/);
  assert.match(out, /<td class="wrap">builder<\/td>/);
});

test("costs: whole weighted tokens print with thousands separators", () => {
  assert.match(costsSection(costs()), /312\.000\.000/);
});

test("sample data follows the contract: new names, whole weighted tokens, no feature text for items without a branch", () => {
  const sample = JSON.parse(html.match(/id="sample-data">(.*?)<\/script>/s)[1]);
  assert.equal(sample.version, 2);
  assert.ok(sample.guard_stats.levels && sample.guard_stats.decisions.missing !== undefined);
  assert.ok(!("unbekannt" in sample.guard_stats.decisions));
  const items = [sample.costs, sample.costs.main, sample.costs.subagent, ...sample.costs.features, ...sample.costs.roles];
  items.forEach(o => assert.ok(Number.isInteger(o.weighted ?? o.total_weighted), JSON.stringify(o)));
  sample.costs.features.filter(f => f.kind !== "feature").forEach(f => assert.equal(f.feature, null));
  assert.ok(sample.costs.roles.every(r => r.role !== "unbekannt"));
  assert.doesNotThrow(() => { guardSection(sample.guard_stats); costsSection(sample.costs); });
});

// The sample rhythm matrix is synthetic: hour profile times weekday factor, two decimals.
// Night is quiet, the day busy, Saturday and Sunday lighter. Rows are Monday to Sunday.
const HOUR_PROFILE = [0.1, 0.05, 0, 0, 0, 0, 0.1, 0.3, 0.7, 1.0, 1.2, 1.1, 0.8, 1.0, 1.3, 1.4, 1.2, 1.0, 0.7, 0.5, 0.4, 0.3, 0.2, 0.1];
const WEEKDAY_FACTOR = [1.0, 1.0, 1.0, 1.0, 0.9, 0.4, 0.3];

test("sample-data: rhythm matrix is the synthetic formula, not real usage", () => {
  const m = html.match(/<script type="application\/json" id="sample-data">(.*?)<\/script>/s);
  assert.ok(m, "sample-data not found in index.html");
  const rhythm = JSON.parse(m[1]).rhythm;
  const expected = WEEKDAY_FACTOR.map(f => HOUR_PROFILE.map(h => Math.round(h * f * 100) / 100));
  assert.deepEqual(rhythm.matrix, expected);
  assert.ok(rhythm.days >= 14, "the chart needs at least 14 days to draw");
});

test("guard and costs in English", () => {
  const out = english.guardSection(guard({ levels: { onpace: 9, missing: 1, unknown: 3 } }));
  assert.match(out, /Guard: 11 subagent starts in the last 7 days/);
  assert.match(out, /By level at start: on pace 9, Budget unknown 3, missing 1/);
  assert.match(out, /<th scope="col">Decision<\/th>/);
  assert.match(english.costsSection(costs()), /app \/ no feature/);
  assert.match(english.costsSection(costs()), /<td class="wrap">unknown<\/td>/);
  assert.match(english.costsSection(costs()), /Last 7 days: <span class="num">312,000,000<\/span> weighted tokens/);
});

// Period in the headings: the core names it (since/until/basis), the page only formats it.
const SINCE = 1795617680;
const local = lang => {
  const d = new Date(SINCE * 1000);
  const day = (lang === "de" ? ["So", "Mo", "Di", "Mi", "Do", "Fr", "Sa"] : ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"])[d.getDay()];
  return `${day} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
};
const weekForm = { since: SINCE, until: SINCE + 295000, basis: "week", window_days: 3.414 };
const sevenForm = { since: 1795000000, until: 1795604800, basis: "last_7_days", window_days: 7 };

test("heading for basis week names the start in words, German and English", () => {
  assert.match(guardSection(guard(weekForm)), new RegExp(`Bremse: 11 Subagent-Starts seit ${local("de")}`));
  assert.match(costsSection(costs(weekForm)), new RegExp(`Seit ${local("de")}: <span class="num">312\\.000\\.000</span> gewichtete Tokens`));
  assert.match(english.guardSection(guard(weekForm)), new RegExp(`Guard: 11 subagent starts since ${local("en")}`));
  assert.match(english.costsSection(costs(weekForm)), new RegExp(`Since ${local("en")}: <span class="num">312,000,000</span> weighted tokens`));
  assert.doesNotMatch(costsSection(costs(weekForm)), /Letzte/);
});

test("heading for basis week also names the start in the empty notes", () => {
  assert.match(guardSection(guard({ ...weekForm, starts: 0 })), new RegExp(`Keine Starts seit ${local("de")} protokolliert`));
  assert.match(costsSection(costs({ ...weekForm, total_weighted: 0 })), new RegExp(`Keine Kosten seit ${local("de")}`));
});

test("heading for basis last_7_days reads last 7 days", () => {
  assert.match(guardSection(guard(sevenForm)), /Bremse: 11 Subagent-Starts in den letzten 7 Tagen/);
  assert.match(costsSection(costs(sevenForm)), /Letzte 7 Tage: /);
  assert.match(english.costsSection(costs(sevenForm)), /Last 7 days: /);
});

test("without since and basis (older core) the heading comes from window_days as before", () => {
  assert.match(guardSection(guard()), /Bremse: 11 Subagent-Starts in den letzten 7 Tagen/);
  assert.match(costsSection(costs()), /Letzte 7 Tage: /);
  assert.match(guardSection(guard({ basis: "week" })), /in den letzten 7 Tagen/);
  assert.match(costsSection(costs({ basis: "week" })), /Letzte 7 Tage: /);
});

test("costs: two notes say what weighted means and that only Claude Code is seen", () => {
  const de = costsSection(costs());
  assert.match(de, /<p class="note">Gewichtet: Cache-Lesen zählt 0,1, alles andere wie Tokens\./);
  assert.match(de, /Die Kosten zählen nur Claude Code, die Wochenprozente auch claude\.ai und die Desktop-App\. Die beiden Zahlen lassen sich deshalb nicht ineinander umrechnen\./);
  const en = english.costsSection(costs());
  assert.match(en, /Weighted: cache reads count 0\.1, everything else counts as tokens\./);
  assert.match(en, /The costs count only Claude Code, the weekly percentage also claude\.ai and the desktop app\. So the two numbers do not convert into each other\./);
});

test("costs: the notes also stand under the empty note", () => {
  assert.match(costsSection(costs({ total_weighted: 0 })), /Gewichtet: Cache-Lesen/);
});

// The week switch: one control above the first visible section, both sections change at once from the data
// already read, nothing is stored.
import { liveData, runPage } from "./pageharness.mjs";

const stored = settings => ({ stored: { "tokentempo.settings": JSON.stringify(settings) } });
const BOTH = stored({ showCosts: true, showGuard: true });
const ONLY_GUARD = stored({ showCosts: false, showGuard: true });
const ONLY_COSTS = stored({ showCosts: true, showGuard: false });
const jsonReads = p => p.log.calls.filter(a => a[0] === "json").length;
const hourOf = ts => {
  const d = new Date(ts * 1000);
  const day = ["So", "Mo", "Di", "Mi", "Do", "Fr", "Sa"][d.getDay()];
  return `${day} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
};
const WEEK = 7 * 86400;

test("switch: stands once above the first visible section, for both, only guard and only costs", async () => {
  for (const [options, first, other] of [[BOTH, "Bremse", "Kosten"], [ONLY_GUARD, "Bremse", null], [ONLY_COSTS, "Kosten", null]]) {
    const p = await runPage(() => liveData("de"), options);
    const html = p.el("view").innerHTML;
    assert.equal(html.split('id="weekCurrentBtn"').length, 2, "exactly one switch");
    const at = html.indexOf('id="weekCurrentBtn"');
    assert.ok(at < html.indexOf(`<h2>${first}</h2>`), `${first} comes after the switch`);
    // nothing of a section stands between the switch and the first heading
    assert.ok(!html.slice(at, html.indexOf(`<h2>${first}</h2>`)).includes("<h2>"), "switch sits directly above the first section");
    assert.match(html, /Diese Woche/);
    assert.match(html, /Vorwoche/);
    if (other) assert.ok(html.indexOf(`<h2>${other}</h2>`) > html.indexOf(`<h2>${first}</h2>`));
  }
});

test("switch: it is a group of two buttons, the current one pressed, reachable by keyboard", async () => {
  const p = await runPage(() => liveData("de"), BOTH);
  const html = p.el("view").innerHTML;
  assert.match(html, /role="group" aria-label="Zeitraum"/);
  assert.match(html, /<button type="button" id="weekCurrentBtn" aria-pressed="true">Diese Woche<\/button>/);
  assert.match(html, /<button type="button" id="weekPreviousBtn" aria-pressed="false">Vorwoche<\/button>/);
});

test("switch: picking last week shows both sections of last week, with the real times in the headings", async () => {
  const p = await runPage(() => liveData("de"), BOTH);
  const d = liveData("de");
  const from = hourOf(d.guard_stats_previous.since), until = hourOf(d.guard_stats_previous.until);
  assert.equal(d.guard_stats_previous.until, d.week.starts_at);
  assert.equal(d.guard_stats_previous.since, d.week.starts_at - WEEK);
  p.log.calls.length = 0;
  p.el("weekPreviousBtn").onclick();
  await p.settle();
  const html = p.el("view").innerHTML;
  assert.match(html, new RegExp(`Bremse: ${d.guard_stats_previous.starts} Subagent-Starts in der Vorwoche \\(${from} bis ${until}\\)`));
  assert.match(html, new RegExp(`Vorwoche \\(${from} bis ${until}\\): <span class="num">${d.costs_previous.total_weighted.toLocaleString("de-DE")}</span> gewichtete Tokens`));
  assert.match(html, /<button type="button" id="weekPreviousBtn" aria-pressed="true">Vorwoche<\/button>/);
  assert.doesNotMatch(html, /Seit [A-Z][a-z] \d/); // the heading of this week, with weekday and time
  assert.equal(p.log.calls.length, 0, "no call to the core");
  p.el("weekCurrentBtn").onclick();
  await p.settle();
  assert.match(p.el("view").innerHTML, /Subagent-Starts seit /);
  assert.equal(p.log.calls.length, 0);
});

test("switch: the empty notes of last week name the period too", async () => {
  const p = await runPage(() => {
    const d = liveData("de");
    d.guard_stats_previous = { ...d.guard_stats_previous, starts: 0 };
    d.costs_previous = { ...d.costs_previous, total_weighted: 0 };
    return d;
  }, BOTH);
  p.el("weekPreviousBtn").onclick();
  await p.settle();
  const html = p.el("view").innerHTML;
  assert.match(html, /Keine Starts in der Vorwoche \(\S+ \d\d:\d\d bis \S+ \d\d:\d\d\) protokolliert\./);
  assert.match(html, /Keine Kosten in der Vorwoche \(\S+ \d\d:\d\d bis \S+ \d\d:\d\d\)\./);
});

test("switch: English texts", async () => {
  const p = await runPage(() => liveData("en"), BOTH);
  assert.match(p.el("view").innerHTML, /This week/);
  p.el("weekPreviousBtn").onclick();
  await p.settle();
  const html = p.el("view").innerHTML;
  assert.match(html, />Last week<\/button>/);
  assert.match(html, /Guard: \d+ subagent starts last week \([A-Za-z]{3} \d\d:\d\d to [A-Za-z]{3} \d\d:\d\d\)/);
  assert.match(html, /Last week \([A-Za-z]{3} \d\d:\d\d to [A-Za-z]{3} \d\d:\d\d\): <span class="num">[\d,]+<\/span> weighted tokens/);
});

test("switch: last week survives the redraw of a tick, a new page starts on this week", async () => {
  const p = await runPage(() => liveData("de"), BOTH);
  p.el("weekPreviousBtn").onclick();
  await p.settle();
  p.tick();
  await p.settle();
  assert.match(p.el("view").innerHTML, /in der Vorwoche \(/);
  assert.match(p.el("view").innerHTML, /aria-pressed="true">Vorwoche/);
  const fresh = await runPage(() => liveData("de"), BOTH);
  assert.match(fresh.el("view").innerHTML, /aria-pressed="true">Diese Woche/);
  assert.doesNotMatch(fresh.el("view").innerHTML, /in der Vorwoche \(/);
});

test("switch: absent when no section is visible", async () => {
  const p = await runPage(() => liveData("de"), stored({ showCosts: false, showGuard: false }));
  assert.doesNotMatch(p.el("view").innerHTML, /weekCurrentBtn/);
});

test("switch: absent for last_7_days, for a missing or null previous week, and then this week shows", async () => {
  const cases = {
    "basis last_7_days": d => { d.guard_stats_previous = null; d.costs_previous = null; d.guard_stats.basis = d.costs.basis = "last_7_days"; },
    "fields missing (older core)": d => { delete d.guard_stats_previous; delete d.costs_previous; },
    "costs failed": d => { d.costs_previous = null; },
    "guard missing": d => { delete d.guard_stats_previous; },
  };
  for (const [name, change] of Object.entries(cases)) {
    const p = await runPage(() => { const d = liveData("de"); change(d); return d; }, BOTH);
    const html = p.el("view").innerHTML;
    assert.doesNotMatch(html, /weekCurrentBtn/, name);
    assert.match(html, /<h2>Bremse<\/h2>/, name);
    assert.doesNotMatch(html, /Vorwoche/, name);
  }
});

test("switch: with only one section visible, the other section's missing previous week does not matter", async () => {
  const p = await runPage(() => { const d = liveData("de"); d.costs_previous = null; return d; }, ONLY_GUARD);
  assert.match(p.el("view").innerHTML, /weekCurrentBtn/);
});

test("switch: when the previous week disappears with a later read, this week shows again", async () => {
  let n = 0;
  const p = await runPage(() => { const d = liveData("de"); if (n++ > 1) { d.guard_stats_previous = null; d.costs_previous = null; } return d; }, BOTH);
  p.el("weekPreviousBtn").onclick();
  await p.settle();
  assert.match(p.el("view").innerHTML, /in der Vorwoche \(/);
  p.tick();
  await p.settle();
  assert.doesNotMatch(p.el("view").innerHTML, /Vorwoche/);
  assert.match(p.el("view").innerHTML, /Subagent-Starts seit /);
});

test("switch: data of the older form (window_days only) still draws without error", async () => {
  const p = await runPage(() => {
    const d = liveData("de");
    for (const k of ["guard_stats", "costs"]) { delete d[k].since; delete d[k].until; delete d[k].basis; d[k].window_days = 7; }
    delete d.guard_stats_previous; delete d.costs_previous;
    return d;
  }, BOTH);
  const html = p.el("view").innerHTML;
  assert.match(html, /in den letzten 7 Tagen/);
  assert.match(html, /Letzte 7 Tage: /);
  assert.equal(p.log.warnings.length, 0);
});

test("switch: sample data carries both previous weeks of the contract", () => {
  const sample = JSON.parse(html.match(/id="sample-data">(.*?)<\/script>/s)[1]);
  for (const k of ["guard_stats", "costs"]) {
    const now = sample[k], before = sample[`${k}_previous`];
    assert.equal(now.basis, "week");
    assert.equal(now.until, sample.now);
    assert.equal(before.basis, "week");
    assert.equal(before.window_days, 7);
    assert.equal(before.until, sample.week.starts_at);
    assert.equal(before.since, sample.week.starts_at - WEEK);
  }
  assert.ok(sample.costs_previous.total_weighted > sample.costs.total_weighted);
  assert.ok(sample.guard_stats_previous.starts > sample.guard_stats.starts);
});

// Show more: five rows per list, the rest on a button, the state in the page only.
const FOLD = Number(html.match(/const LIST_FOLD = (\d+);/)[1]);
const TOTAL = FOLD + 7, OMITTED = 40, OMITTED_SUM = 9000000;
const manyFeatures = n => Array.from({ length: n }, (_, i) => ({ project: "/x/app", feature: `feat-${i + 1}`, kind: "feature", weighted: (n - i) * 1000000 }));
const manyRoles = n => Array.from({ length: n }, (_, i) => ({ role: `role-${i + 1}`, family: "sonnet", agents: 3, weighted: (n - i) * 1000000 }));
const many = (n = TOTAL, extra = {}) => costs({
  features: manyFeatures(n), features_omitted: OMITTED, features_omitted_weighted: OMITTED_SUM,
  roles: manyRoles(n), roles_omitted: OMITTED, roles_omitted_weighted: OMITTED_SUM,
  ...extra,
});
const shownOf = (out, prefix) => (out.match(new RegExp(`${prefix}-\\d+`, "g")) || []).length;
const dataWith = c => liveData("de", { costs: c, costs_previous: many(TOTAL, { total_weighted: 500000000 }) });

test("more: a list longer than the fold shows the fold and a button with the rest count", () => {
  const out = costsSection(many());
  assert.equal(shownOf(out, "feat"), FOLD);
  assert.equal(shownOf(out, "role"), FOLD);
  assert.equal(out.split(`Mehr zeigen (${TOTAL - FOLD})`).length, 3, "one button per list");
  assert.match(out, /<button type="button" id="featuresMoreBtn" aria-expanded="false">Mehr zeigen/);
  assert.match(out, /<button type="button" id="rolesMoreBtn" aria-expanded="false">Mehr zeigen/);
  assert.doesNotMatch(out, /weitere/, "no rest row while folded");
});

test("more: open shows every row, a rest row with both numbers and the button to fold", () => {
  const out = costsSection(many(), false, { features: true });
  assert.equal(shownOf(out, "feat"), TOTAL);
  assert.equal(shownOf(out, "role"), FOLD, "roles stay folded");
  assert.match(out, new RegExp(`${OMITTED} weitere, zusammen ${OMITTED_SUM.toLocaleString("de-DE")}`));
  assert.match(out, /<button type="button" id="featuresMoreBtn" aria-expanded="true">Weniger zeigen<\/button>/);
  assert.match(out, /id="rolesMoreBtn" aria-expanded="false">Mehr zeigen/);
  const both = costsSection(many(), false, { features: true, roles: true });
  assert.equal(shownOf(both, "role"), TOTAL);
  assert.equal(both.split("weitere, zusammen").length, 3);
});

test("more: without the omitted sum the rest row has only the count", () => {
  const out = costsSection(many(TOTAL, { features_omitted_weighted: undefined }), false, { features: true });
  assert.match(out, new RegExp(`${OMITTED} weitere<`));
  assert.doesNotMatch(out.slice(0, out.indexOf('<p class="sub">Größte Posten je Rolle')), /zusammen/);
});

test("more: with nothing omitted there is no rest row", () => {
  const out = costsSection(many(TOTAL, { features_omitted: 0, features_omitted_weighted: 0 }), false, { features: true });
  assert.equal(shownOf(out, "feat"), TOTAL);
  assert.doesNotMatch(out.slice(0, out.indexOf('<p class="sub">Größte Posten je Rolle')), /weitere/);
});

test("more: a list within the fold keeps the old hint and has no button (older core)", () => {
  const out = costsSection(many(FOLD));
  assert.equal(shownOf(out, "feat"), FOLD);
  assert.doesNotMatch(out, /MoreBtn/);
  assert.equal(out.split(`+${OMITTED} weitere`).length, 3, "hint under both lists");
  assert.doesNotThrow(() => costsSection(many(FOLD), false, { features: true, roles: true }));
});

test("more: English texts", () => {
  const out = english.costsSection(many(), false, { features: true });
  assert.match(out, new RegExp(`${OMITTED} more, together ${OMITTED_SUM.toLocaleString("en-US")}`));
  assert.match(out, />Show less</);
  assert.match(out, new RegExp(`Show more \\(${TOTAL - FOLD}\\)`));
});

test("more: names from the data stay escaped", () => {
  const c = many();
  c.features[TOTAL - 1].feature = "<b>x</b>";
  const out = costsSection(c, false, { features: true });
  assert.doesNotMatch(out, /<b>x/);
  assert.match(out, /&lt;b&gt;x&lt;\/b&gt;/);
});

test("more: the click opens and folds one list from the data in hand, without the core", async () => {
  const p = await runPage(() => dataWith(many()), ONLY_COSTS);
  assert.equal(shownOf(p.el("view").innerHTML, "feat"), FOLD);
  p.log.calls.length = 0;
  p.el("featuresMoreBtn").onclick();
  await p.settle();
  let html = p.el("view").innerHTML;
  assert.equal(shownOf(html, "feat"), TOTAL);
  assert.equal(shownOf(html, "role"), FOLD, "roles are separate");
  assert.match(html, /weitere, zusammen/);
  assert.equal(p.log.calls.length, 0, "no call to the core");
  p.el("rolesMoreBtn").onclick();
  await p.settle();
  assert.equal(shownOf(p.el("view").innerHTML, "role"), TOTAL);
  p.el("featuresMoreBtn").onclick();
  await p.settle();
  html = p.el("view").innerHTML;
  assert.equal(shownOf(html, "feat"), FOLD);
  assert.equal(shownOf(html, "role"), TOTAL, "folding one list leaves the other");
  assert.equal(p.log.calls.length, 0);
});

test("more: open survives the redraw of a tick and the switch to last week, a new page starts folded", async () => {
  const p = await runPage(() => dataWith(many()), BOTH);
  p.el("featuresMoreBtn").onclick();
  await p.settle();
  p.tick();
  await p.settle();
  assert.equal(shownOf(p.el("view").innerHTML, "feat"), TOTAL);
  p.el("weekPreviousBtn").onclick();
  await p.settle();
  assert.match(p.el("view").innerHTML, /in der Vorwoche \(/);
  assert.equal(shownOf(p.el("view").innerHTML, "feat"), TOTAL);
  assert.match(p.el("view").innerHTML, /id="featuresMoreBtn" aria-expanded="true"/);
  const fresh = await runPage(() => dataWith(many()), BOTH);
  assert.equal(shownOf(fresh.el("view").innerHTML, "feat"), FOLD);
});

test("more: the sample data shows the button in the preview", async () => {
  const sample = JSON.parse(html.match(/id="sample-data">(.*?)<\/script>/s)[1]);
  for (const k of ["costs", "costs_previous"]) {
    const c = sample[k];
    assert.ok(c.features.length > FOLD, `${k} features`);
    assert.ok(c.features_omitted > 0 && c.features_omitted_weighted > 0);
    assert.ok(c.features.reduce((a, f) => a + f.weighted, 0) + c.features_omitted_weighted <= c.total_weighted, `${k} sums`);
    assert.ok(c.roles.reduce((a, r) => a + r.weighted, 0) + (c.roles_omitted_weighted || 0) <= c.total_weighted);
    assert.match(costsSection(c), /id="featuresMoreBtn"/);
  }
});

// Estimated points per project: its own list before the branch list, and another second sentence.
const proj = (name, weighted, points) => ({ project: name, weighted, points, estimate: true });
const withProjects = (extra = {}) => costs({
  projects: [proj("/Users/x/dev/alpha", 90000000, 12.4), proj(null, 20000000, 2.5), proj("/Users/x/dev/beta", 10000000, 0.3)],
  projects_omitted_weighted: 0, ...extra,
});
const SCOPE_DE = /nicht ineinander umrechnen/, SCOPE_EN = /do not convert into each other/;
const NOTE_DE = "Prozentpunkte je Projekt sind geschätzt: Verbrauch auf claude.ai und in der Desktop-App ist auf alle Projekte verteilt, und Projekte mit viel Opus kommen eher zu niedrig heraus.";
const NOTE_EN = "Points per project are estimated: usage on claude.ai and in the desktop app is spread over all projects, and projects with much Opus tend to come out too low.";
const listOfProjects = out => out.slice(out.indexOf('<p class="sub">Je Projekt'), out.indexOf('<p class="sub">Größte Posten je Feature'));
const cells = out => [...listOfProjects(out).matchAll(/<tr><td class="wrap">([^<]*)<\/td><td class="r">([^<]*)<\/td><td class="r">([^<]*)<\/td><\/tr>/g)].map(m => m.slice(1));

test("projects: list with tokens and points before the branch list, and the new sentence in both languages", () => {
  const out = costsSection(withProjects());
  assert.ok(out.indexOf('<p class="sub">Je Projekt') > 0);
  assert.ok(out.indexOf('<p class="sub">Je Projekt') < out.indexOf('<p class="sub">Größte Posten je Feature'));
  assert.deepEqual(cells(out), [["alpha", "90.000.000", "~12"], ["ohne Namen", "20.000.000", "~3"], ["beta", "10.000.000", "&lt;1"]]);
  assert.ok(out.includes(NOTE_DE));
  assert.doesNotMatch(out, SCOPE_DE);
  assert.match(out, /Gewichtet: Cache-Lesen/);
  const en = english.costsSection(withProjects());
  assert.ok(en.includes(NOTE_EN));
  assert.doesNotMatch(en, SCOPE_EN);
  assert.match(en, /<td class="wrap">unnamed<\/td>/);
  assert.match(en, />Per project</);
  assert.match(en, />Points</);
});

test("projects: points below a half are not shown as zero or one, without a value a dash", () => {
  const points = [0, 0.499, 0.5, 1.49, null, "7"];
  const out = costsSection(withProjects({ projects: points.map((p, i) => proj(`/x/p${i}`, 100 - i, p)) }), false, { projects: true });
  assert.deepEqual(cells(out).map(r => r[2]), ["&lt;1", "&lt;1", "~1", "~1", "–", "–"]);
});

test("projects: without the field, with null, empty or broken entries everything stays as before", () => {
  const before = costsSection(costs());
  assert.match(before, SCOPE_DE);
  for (const projects of [undefined, null, [], "x", [null, { project: "/x/a" }]]) {
    assert.equal(costsSection(costs({ projects, projects_omitted_weighted: 0 })), before, JSON.stringify(projects));
  }
});

test("projects: a name from the data appears as text", () => {
  const out = costsSection(withProjects({ projects: [proj("/x/<img src=x onerror=alert(1)>", 5, 1)] }));
  assert.doesNotMatch(out, /<img/);
  assert.match(out, /&lt;img src=x onerror=alert\(1\)&gt;/);
});

const manyProjects = (n = TOTAL, omitted = 0) => withProjects({
  projects: Array.from({ length: n }, (_, i) => proj(`/x/proj-${i + 1}`, (n - i) * 1000000, 1)), projects_omitted_weighted: omitted,
});

test("projects: five rows and show more; the rest row has the sum of what the core left out", () => {
  const folded = costsSection(manyProjects(TOTAL, OMITTED_SUM));
  assert.equal(shownOf(folded, "proj"), FOLD);
  assert.match(folded, new RegExp(`id="projectsMoreBtn" aria-expanded="false">Mehr zeigen \\(${TOTAL - FOLD}\\)`));
  assert.doesNotMatch(folded, /Weitere/);
  const open = costsSection(manyProjects(TOTAL, OMITTED_SUM), false, { projects: true });
  assert.equal(shownOf(open, "proj"), TOTAL);
  assert.match(open, new RegExp(`Weitere, zusammen ${OMITTED_SUM.toLocaleString("de-DE")}<`));
  assert.match(open, /id="projectsMoreBtn" aria-expanded="true">Weniger zeigen/);
  assert.match(english.costsSection(manyProjects(TOTAL, OMITTED_SUM), false, { projects: true }), /More, together 9,000,000</);
  assert.doesNotMatch(costsSection(manyProjects(), false, { projects: true }), /Weitere/);
});

test("projects: show more works on the page for both weeks without the core", async () => {
  const data = () => liveData("de", { costs: manyProjects(), costs_previous: manyProjects(TOTAL + 1) });
  const p = await runPage(data, BOTH);
  p.log.calls.length = 0;
  assert.equal(shownOf(p.el("view").innerHTML, "proj"), FOLD);
  p.el("projectsMoreBtn").onclick();
  await p.settle();
  assert.equal(shownOf(p.el("view").innerHTML, "proj"), TOTAL);
  p.el("weekPreviousBtn").onclick();
  await p.settle();
  assert.match(p.el("view").innerHTML, /Vorwoche \(/);
  assert.equal(shownOf(p.el("view").innerHTML, "proj"), TOTAL + 1);
  assert.ok(p.el("view").innerHTML.includes(NOTE_DE));
  p.el("projectsMoreBtn").onclick();
  await p.settle();
  assert.equal(shownOf(p.el("view").innerHTML, "proj"), FOLD);
  assert.equal(p.log.calls.length, 0);
});

test("projects: the sample data shows both weeks in the preview", () => {
  const data = JSON.parse(html.match(/id="sample-data">(.*?)<\/script>/s)[1]);
  for (const k of ["costs", "costs_previous"]) {
    const c = data[k];
    assert.ok(c.projects.length > FOLD, k);
    assert.ok(c.projects.reduce((a, r) => a + r.weighted, 0) + c.projects_omitted_weighted <= c.total_weighted, `${k} sums`);
    assert.match(costsSection(c), /id="projectsMoreBtn"/);
  }
});

test("the model mix lists the families in a fixed order, whatever they weigh", async () => {
  const d = liveData("en");
  const fam = o => Object.fromEntries(Object.entries(o).map(([k, weighted]) => [k, { weighted }]));
  d.costs.main = { weighted: 100, families: fam({ unknown: 40, haiku: 20, zeta: 15, other: 10, sonnet: 9, alpha: 1, opus: 5 }) };
  d.costs.subagent = { weighted: 100, families: fam({ sonnet: 90, fable: 10 }) };
  const p = await runPage(d, { stored: { "tokentempo.settings": JSON.stringify({ showCosts: true }) } });
  const head = p.el("view").innerHTML.match(/Model mix[^<]*<\/p>[\s\S]*?<\/thead>/)?.[0] ?? "";
  const names = [...head.matchAll(/<th[^>]*>([^<]*)<\/th>/g)].map(m => m[1]).slice(1, -1);
  assert.deepEqual(names, ["fable", "opus", "sonnet", "haiku", "alpha", "zeta", "other", "unknown"]);
});
