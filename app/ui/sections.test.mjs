// Tests for the guard and costs sections of index.html, fed with the JSON contract of the core.
// The functions are cut out of the page script and run in a bare context, without a DOM.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const html = readFileSync(new URL("index.html", import.meta.url), "utf8");
const helpers = ["txt", "TP", "word", "esc", "fmt", "int", "share", "spanText", "finite", "isObj"].map(name => {
  const m = html.match(new RegExp(`^ *const ${name} = .*;$`, "m"));
  assert.ok(m, `helper ${name} not found in index.html`);
  return m[0];
});
const start = html.indexOf("function table(");
const end = html.indexOf("// ---------------------------------------------------------------- view");
assert.ok(start > 0 && end > start, "sections not found in index.html");
const win = { window: null };
win.window = win;
vm.runInNewContext(readFileSync(new URL("texts.js", import.meta.url), "utf8"), win);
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
    { role: "bauer", family: "sonnet", agents: 108, weighted: 70000000 },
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
  assert.match(out, /<td class="wrap">bauer<\/td>/);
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
