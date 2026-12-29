// Every refresh reads the numbers with `json --no-costs`; the costs are read with `json` after that, only
// while the window is visible and the setting is on. A hidden window keeps the costs it has. Costs and guard
// are off by default and appear at once when their checkbox is ticked.
import { test } from "node:test";
import assert from "node:assert/strict";
import { liveData, openSettings, runPage } from "./pageharness.mjs";

const jsonCalls = page => JSON.parse(JSON.stringify(page.log.calls.filter(a => a[0] === "json")));

const ON = { stored: { "tokentempo.settings": JSON.stringify({ showCosts: true, showGuard: true }) } };

async function page() {
  const p = await runPage(() => liveData("en"), ON);
  p.log.calls.length = 0;
  return p;
}

test("a tick of a visible window reads the numbers, then json with the costs", async () => {
  const p = await page();
  p.tick();
  await p.settle();
  assert.deepEqual(jsonCalls(p), [["json", "--no-costs"], ["json"]]);
});

test("a tick of a hidden window reads json --no-costs only", async () => {
  const p = await page();
  p.ctx.document.visibilityState = "hidden";
  p.tick();
  await p.settle();
  assert.deepEqual(jsonCalls(p), [["json", "--no-costs"]]);
});

test("a window without focus but visible still counts as visible", async () => {
  const p = await page();
  p.ctx.document.hasFocus = () => false;
  p.tick();
  await p.settle();
  assert.deepEqual(jsonCalls(p), [["json", "--no-costs"], ["json"]]);
});

test("showing the window reads the numbers, then the costs once", async () => {
  const p = await page();
  p.ctx.document.visibilityState = "hidden";
  p.setVisibility("hidden");
  await p.settle();
  p.log.calls.length = 0;
  p.setVisibility("visible");
  await p.settle();
  assert.deepEqual(jsonCalls(p), [["json", "--no-costs"], ["json"]]);
});

test("showing twice in a row does not read twice while a read runs", async () => {
  const p = await page();
  p.setVisibility("hidden");
  await p.settle();
  p.log.calls.length = 0;
  p.setVisibility("visible");
  p.setVisibility("visible");
  await p.settle();
  assert.deepEqual(jsonCalls(p), [["json", "--no-costs"], ["json"]]);
});

test("showing while a hidden read runs shares it, then reads the costs once", async () => {
  const p = await page();
  p.setVisibility("hidden");
  await p.settle();
  p.log.calls.length = 0;
  p.tick();
  p.setVisibility("visible");
  p.setVisibility("visible");
  await p.settle();
  assert.deepEqual(jsonCalls(p), [["json", "--no-costs"], ["json"]]);
});

test("menu bar and badge follow the data of a hidden tick", async () => {
  const p = await page();
  p.setVisibility("hidden");
  await p.settle();
  const trays = p.log.trays.length, badges = p.log.badges.length;
  p.tick();
  await p.settle();
  assert.equal(p.log.trays.length, trays + 1);
  assert.ok(p.log.badges.length >= badges);
});

test("the costs stay in the window after a hidden tick, and again after showing", async () => {
  const p = await page();
  assert.ok(p.el("view").innerHTML.includes("admin-area"), "costs drawn from the first read");
  p.setVisibility("hidden");
  p.tick();
  await p.settle();
  assert.ok(p.el("view").innerHTML.includes("admin-area"), "costs kept while hidden");
  p.setVisibility("visible");
  await p.settle();
  assert.ok(p.el("view").innerHTML.includes("admin-area"), "costs back after showing");
});

test("a hidden tick keeps last week of the costs, so the switch still shows it", async () => {
  const p = await page();
  p.el("weekPreviousBtn").onclick();
  await p.settle();
  assert.match(p.el("view").innerHTML, /Last week \([^)]*\): <span class="num">/);
  p.setVisibility("hidden");
  p.tick();
  await p.settle();
  assert.ok(p.log.calls.some(a => a.includes("--no-costs")), "the hidden read went without costs");
  assert.match(p.el("view").innerHTML, /Last week \([^)]*\): <span class="num">/);
  assert.match(p.el("view").innerHTML, /id="weekPreviousBtn" aria-pressed="true"/);
});

// ---- the two checkboxes

const view = p => p.el("view").innerHTML;
const hasCosts = p => view(p).includes("<h2>Costs</h2>");
const hasGuard = p => view(p).includes("<h2>Guard</h2>");
async function toggle(p, name, checked) {
  await openSettings(p);
  await p.form.onchange({ target: { name, checked, value: "" } });
  await p.settle();
}

test("without a stored setting both sections are absent and every read carries --no-costs, also the first", async () => {
  const p = await runPage(() => liveData("en"));
  assert.ok(!hasCosts(p) && !hasGuard(p));
  assert.ok(view(p).includes("<h2>"), "the page is drawn");
  assert.deepEqual(jsonCalls(p), [["json", "--no-costs"]]);
  p.log.calls.length = 0;
  p.tick();
  await p.settle();
  assert.deepEqual(jsonCalls(p), [["json", "--no-costs"]]);
});

test("unusable storage counts as off", async () => {
  const p = await runPage(() => liveData("en"), { stored: { "tokentempo.settings": "{broken" } });
  assert.ok(!hasCosts(p) && !hasGuard(p));
  assert.deepEqual(jsonCalls(p), [["json", "--no-costs"]]);
});

test("the stored settings show both sections and read the costs", async () => {
  const p = await runPage(() => liveData("en"), ON);
  assert.ok(hasCosts(p) && hasGuard(p));
  assert.deepEqual(jsonCalls(p), [["json", "--no-costs"], ["json"]]);
});

test("costs on reads the costs at once and shows the section", async () => {
  const p = await runPage(() => liveData("en"));
  await openSettings(p);
  p.log.calls.length = 0;
  await toggle(p, "showCosts", true);
  assert.deepEqual(jsonCalls(p), [["json", "--no-costs"], ["json"]]);
  assert.ok(hasCosts(p));
  assert.ok(!hasGuard(p));
});

test("costs off removes the section at once", async () => {
  const p = await runPage(() => liveData("en"), ON);
  assert.ok(hasCosts(p));
  await toggle(p, "showCosts", false);
  assert.ok(!hasCosts(p));
  assert.ok(hasGuard(p));
});

test("guard on and off shows and removes the section at once, without a read", async () => {
  const p = await runPage(() => liveData("en"));
  assert.ok(!hasGuard(p));
  p.log.calls.length = 0;
  await toggle(p, "showGuard", true);
  assert.ok(hasGuard(p));
  await toggle(p, "showGuard", false);
  assert.ok(!hasGuard(p));
  assert.deepEqual(jsonCalls(p), []);
});

test("the guard checkbox does not depend on the hook: the section shows its note without data", async () => {
  const p = await runPage(() => liveData("en", { guard_stats: { window_days: 7, starts: 0 } }), ON);
  assert.ok(hasGuard(p));
});

test("the dialog offers both checkboxes, off by default", async () => {
  const p = await runPage(() => liveData("en"));
  const dlg = await openSettings(p);
  assert.match(dlg, /<input type="checkbox" name="showCosts">/);
  assert.match(dlg, /<input type="checkbox" name="showGuard">/);
  const on = await runPage(() => liveData("en"), ON);
  const dlgOn = await openSettings(on);
  assert.match(dlgOn, /name="showCosts" checked/);
  assert.match(dlgOn, /name="showGuard" checked/);
});

test("the checkboxes follow the order of the sections in the window: guard before costs", async () => {
  const dlg = await openSettings(await runPage(() => liveData("en")));
  assert.ok(dlg.indexOf('name="showGuard"') < dlg.indexOf('name="showCosts"'));
});

test("the preview without a core shows both sections whatever the switches say", async () => {
  const p = await runPage(null, { installed: false });
  assert.ok(view(p).includes("Guard") || view(p).includes("Bremse"));
  assert.ok(view(p).includes("Costs") || view(p).includes("Kosten"));
});

test("costs on again after off reads json with the costs and shows that read, not the old sums", async () => {
  let n = 0;
  const p = await runPage(() => {
    n += 1;
    const d = liveData("en");
    d.costs.features[0].feature = `feature-read-${n}`;
    return d;
  }, ON);
  // Every read counts, the fast one too: the first costs come from read 2, the next from read 4.
  assert.ok(view(p).includes("feature-read-2"), "first read drawn");
  await toggle(p, "showCosts", false);
  assert.ok(!hasCosts(p));
  p.log.calls.length = 0;
  await toggle(p, "showCosts", true);
  assert.deepEqual(jsonCalls(p), [["json", "--no-costs"], ["json"]]);
  assert.ok(view(p).includes("feature-read-4"), "the new read is drawn");
  assert.ok(!view(p).includes("feature-read-2"));
});
