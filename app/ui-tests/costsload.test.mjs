// The numbers and the costs are read on two separate paths: `json --no-costs` shows first, `json`
// follows on its own and brings the costs alone. The slow answers here arrive when the test says so.
import { test } from "node:test";
import assert from "node:assert/strict";
import { liveData, openSettings, runPage } from "./pageharness.mjs";

const stored = settings => ({ "tokentempo.settings": JSON.stringify(settings) });
const COSTS = stored({ showCosts: true });
const BOTH = stored({ showCosts: true, showGuard: true });

// A shell whose `json` answers can be held. `plan-N` marks the N-th call, so the view tells which answer
// its numbers come from, and `feature-N` marks the call the costs come from.
function shell(extra = {}) {
  const s = { n: 0, held: [], hold: { full: false, fast: false }, status: null };
  s.data = () => {
    s.n += 1;
    const d = liveData("en", extra);
    d.snapshot.plan = `plan-${s.n}`;
    d.costs.features[0].feature = `feature-${s.n}`;
    d.costs_previous.features[0].feature = `previous-${s.n}`;
    return d;
  };
  s.answer = args => {
    const kind = args.includes("--no-costs") ? "fast" : "full";
    if (!s.hold[kind]) return undefined;
    return new Promise((resolve, reject) => s.held.push({ kind, resolve, reject }));
  };
  s.take = kind => {
    const at = s.held.findIndex(h => h.kind === kind);
    assert.ok(at >= 0, `no ${kind} read is waiting`);
    return s.held.splice(at, 1)[0];
  };
  return s;
}

async function start(s, options = {}) {
  const p = await runPage(s.data, { stored: COSTS, hold: s.answer, ...options });
  p.view = () => p.el("view").innerHTML;
  p.full = () => p.log.calls.filter(a => a[0] === "json" && a.length === 1).length;
  p.release = async (kind, instead) => { s.take(kind).resolve(instead); await p.settle(); };
  p.fail = async (kind, error) => { s.take(kind).reject(error); await p.settle(); };
  p.nextTick = async () => { p.tick(); await p.settle(); };
  return p;
}

// Fails instead of hanging when the page waits for something the test still holds.
async function finishes(p, promise) {
  let done = false;
  Promise.resolve(promise).then(() => { done = true; });
  await p.settle();
  assert.ok(done, "still waiting for the costs");
}

const LOADING = "Reading the costs. This can take a while.";
const section = view => view.match(/<section><h2>Costs<\/h2>[\s\S]*?<\/section>/)?.[0] ?? "";

test("the numbers show while the costs are still being read", async () => {
  const s = shell();
  s.hold.full = true;
  const p = await start(s);
  assert.deepEqual(p.log.calls.map(a => a.join(" ")), ["json --no-costs", "json"]);
  assert.match(p.view(), /plan-1/);
  assert.match(section(p.view()), new RegExp(LOADING));
  assert.doesNotMatch(p.view(), /feature-/);
  assert.equal(p.log.menus.length, 1, "the start is done");
  await p.release("full");
  assert.match(p.view(), /feature-2/);
  assert.doesNotMatch(p.view(), new RegExp(LOADING));
});

test("the late costs answer brings the costs only, the numbers of a tick in between stay", async () => {
  const s = shell();
  s.hold.full = true;
  const p = await start(s);
  await p.nextTick();
  assert.match(p.view(), /plan-3/);
  const trays = p.log.trays.length, badges = p.log.badges.length;
  await p.release("full");
  assert.match(p.view(), /feature-2/, "costs of the slow answer");
  assert.match(p.view(), /plan-3/, "numbers of the newer fast read");
  assert.doesNotMatch(p.view(), /plan-2/);
  assert.equal(p.log.trays.length, trays, "the menu bar item is not drawn from the slow answer");
  assert.equal(p.log.badges.length, badges);
});

test("the costs outlive the following fast reads", async () => {
  const s = shell();
  const p = await start(s);
  s.hold.full = true;
  await p.nextTick();
  assert.match(p.view(), /plan-3/);
  assert.match(p.view(), /feature-2/);
  assert.doesNotMatch(p.view(), new RegExp(LOADING), "older costs stay without a hint");
});

test("no second costs read while one runs, the numbers are still read", async () => {
  const s = shell();
  s.hold.full = true;
  const p = await start(s);
  await p.nextTick();
  p.el("refreshBtn").onclick();
  await p.settle();
  p.setVisibility("visible");
  await p.settle();
  assert.equal(p.full(), 1);
  assert.equal(p.log.calls.filter(a => a.includes("--no-costs")).length, 4);
  await p.release("full");
  await p.nextTick();
  assert.equal(p.full(), 2, "the next one runs after it");
});

test("the refresh button and the switches are done with the numbers", async () => {
  const s = shell();
  s.hold.full = true;
  const p = await start(s, { stored: {} });
  await openSettings(p);
  await finishes(p, p.form.onchange({ target: { name: "showCosts", checked: true, value: "" } }));
  assert.equal(p.full(), 1);
  await finishes(p, p.el("refreshBtn").onclick());
  await finishes(p, p.form.onchange({ target: { name: "detected_periods", checked: false, value: "" } }));
});

test("two fast reads never show an older answer after a newer one: they are one read", async () => {
  const s = shell();
  const p = await start(s, { stored: {} });
  s.hold.fast = true;
  p.tick();
  p.tick();
  await p.settle();
  assert.equal(s.held.length, 1);
  await p.release("fast");
  assert.match(p.view(), /plan-2/);
});

test("one notification per tick, none from the costs answer", async () => {
  let status = "onpace";
  const s = shell();
  const data = s.data;
  s.data = () => { const d = data(); d.week.status = status; return d; };
  s.hold.full = true;
  const p = await start(s);
  status = "ease";
  await p.nextTick();
  assert.equal(p.log.notifications.length, 1);
  // The slow answer claims yet another status: it must not be read.
  const late = liveData("en");
  late.week.status = "limited";
  await p.release("full", { code: 0, stdout: JSON.stringify(late), stderr: "" });
  assert.equal(p.log.notifications.length, 1);
});

test("a failed fast read is followed by no costs read", async () => {
  const s = shell();
  const p = await start(s);
  s.hold.fast = true;
  p.tick();
  await p.settle();
  const before = p.full();
  await p.fail("fast", new Error("boom"));
  assert.equal(p.full(), before);
  const fresh = shell();
  fresh.hold.fast = true;
  const q = await start(fresh);
  await q.fail("fast", new Error("boom"));
  assert.equal(q.full(), 0);
});

test("a hidden window reads no costs, also after its fast read", async () => {
  const s = shell();
  s.hold.fast = true;
  const p = await start(s);
  p.ctx.document.visibilityState = "hidden";
  await p.release("fast");
  assert.equal(p.full(), 0);
});

const FAILURES = [
  ["a time limit", p => p.fail("full", new Error("core timed out after <100> s")), "core timed out after &lt;100&gt; s"],
  ["an exit code", p => p.release("full", { code: 1, stdout: "", stderr: "broken <pipe>" }), "broken &lt;pipe&gt;"],
  ["no JSON", p => p.release("full", { code: 0, stdout: "not json", stderr: "" }), "not"],
];

for (const [name, fail, shown] of FAILURES) {
  test(`${name} with no costs yet: the section says it, the next tick tries again`, async () => {
    const s = shell();
    s.hold.full = true;
    const p = await start(s);
    await fail(p);
    assert.match(section(p.view()), /role="alert">The costs could not be read: /);
    assert.ok(section(p.view()).includes(shown), section(p.view()));
    assert.doesNotMatch(p.view(), new RegExp(LOADING));
    assert.match(p.view(), /plan-1/);
    await p.nextTick();
    assert.equal(p.full(), 2);
    assert.match(section(p.view()), new RegExp(LOADING));
    await p.release("full");
    assert.match(p.view(), /feature-4/);
    assert.doesNotMatch(p.view(), /could not be read/);
  });

  test(`${name} with older costs: they stay, with the time they were read`, async () => {
    const s = shell();
    const p = await start(s);
    s.hold.full = true;
    await p.nextTick();
    await fail(p);
    assert.match(section(p.view()), /role="alert">Costs as of (Mon|Tue|Wed|Thu|Fri|Sat|Sun) \d\d:\d\d, newer ones could not be read: /);
    assert.ok(section(p.view()).includes(shown));
    assert.match(p.view(), /feature-2/);
    await p.nextTick();
    assert.match(section(p.view()), /newer ones could not be read/, "the costs are still the old ones");
    await p.release("full");
    assert.doesNotMatch(p.view(), /could not be read/);
    assert.match(p.view(), /feature-6/);
  });
}

test("the hints of the costs are German too", async () => {
  const s = shell({ language: "de", language_setting: "de" });
  s.data = (inner => () => ({ ...inner(), language: "de", language_setting: "de" }))(s.data);
  s.hold.full = true;
  const p = await start(s);
  assert.match(p.view(), /Die Kosten werden gelesen\. Das kann eine Weile dauern\./);
  await p.fail("full", new Error("x"));
  assert.match(p.view(), /Die Kosten konnten nicht gelesen werden: x/);
  await p.nextTick();
  await p.release("full");
  await p.nextTick();
  await p.fail("full", new Error("y"));
  assert.match(p.view(), /Kosten von (Mo|Di|Mi|Do|Fr|Sa|So) \d\d:\d\d, neuere konnten nicht gelesen werden: y/);
});

test("a core that answers without costs takes the section away, as before", async () => {
  let first = true;
  const s = shell();
  const data = s.data;
  s.data = () => { const d = data(); if (!first) d.costs = null; return d; };
  const p = await start(s);
  assert.match(p.view(), /feature-2/);
  first = false;
  await p.nextTick();
  assert.equal(section(p.view()), "");
});

test("the late costs answer keeps the banner of the failed fast read", async () => {
  const s = shell();
  s.hold.full = true;
  const p = await start(s);
  s.hold.fast = true;
  p.tick();
  await p.settle();
  await p.fail("fast", new Error("no numbers"));
  assert.match(p.view(), /current values could not be read: no numbers/);
  await p.release("full");
  assert.match(p.view(), /feature-2/);
  assert.match(p.view(), /current values could not be read: no numbers/);
});

test("the late costs answer does not replace the hint for a newer schema", async () => {
  const s = shell();
  s.hold.full = true;
  let newer = false;
  const data = s.data;
  s.data = () => { const d = data(); if (newer) d.version = 99; return d; };
  const p = await start(s);
  newer = true;
  await p.nextTick();
  const hint = p.view();
  await p.release("full");
  assert.equal(p.view(), hint);
});

test("the late costs answer keeps the chosen week and the open lists", async () => {
  const s = shell();
  const p = await start(s, { stored: BOTH });
  s.hold.full = true;
  await p.nextTick();
  p.el("weekPreviousBtn").onclick();
  p.el("featuresMoreBtn").onclick();
  await p.release("full");
  assert.match(p.view(), /previous-4/);
  assert.match(p.view(), /id="weekPreviousBtn" aria-pressed="true"/);
  assert.match(p.view(), /id="featuresMoreBtn" aria-expanded="true"/);
});

test("the footer keeps the time of the fast read when the costs arrive later", async () => {
  const s = shell();
  s.hold.full = true;
  let now = new Date(2026, 0, 5, 10, 0).getTime();
  class Clock extends Date {
    constructor(...args) { super(...(args.length ? args : [now])); }
    static now() { return now; }
  }
  const p = await start(s);
  p.ctx.Date = Clock;
  await p.nextTick();
  const queried = p.view().match(/queried[^<]*/i)[0];
  assert.match(queried, /10:00/);
  now += 3600e3;
  await p.release("full");
  assert.equal(p.view().match(/queried[^<]*/i)[0], queried);
});

test("guard keeps its switch while the costs are read for the first time", async () => {
  const s = shell();
  s.hold.full = true;
  const p = await start(s, { stored: BOTH });
  assert.match(p.view(), /weekPreviousBtn/);
});

test("no switch when the guard has no last week, whatever the costs have", async () => {
  const s = shell({ guard_stats_previous: null });
  const p = await start(s, { stored: BOTH });
  assert.match(p.view(), /feature-2/);
  assert.doesNotMatch(p.view(), /weekPreviousBtn/);
});

test("costs that arrive while the switch is off are not shown when it goes on again", async () => {
  const s = shell();
  s.hold.full = true;
  const p = await start(s);
  await openSettings(p);
  await p.form.onchange({ target: { name: "showCosts", checked: false, value: "" } });
  await p.release("full");
  await p.form.onchange({ target: { name: "showCosts", checked: true, value: "" } });
  await p.settle();
  assert.doesNotMatch(p.view(), /feature-/);
  assert.match(section(p.view()), new RegExp(LOADING));
});

test("costs switched on again show no sums held from before, only the fresh read", async () => {
  const s = shell();
  const p = await start(s);
  assert.match(p.view(), /feature-2/);
  s.hold.full = true;
  await openSettings(p);
  await p.form.onchange({ target: { name: "showCosts", checked: false, value: "" } });
  await p.form.onchange({ target: { name: "showCosts", checked: true, value: "" } });
  await p.settle();
  assert.doesNotMatch(p.view(), /feature-/);
  assert.match(section(p.view()), new RegExp(LOADING));
});

test("costs switched off while they are read: the answer shows nothing", async () => {
  const s = shell();
  s.hold.full = true;
  const p = await start(s);
  await openSettings(p);
  await p.form.onchange({ target: { name: "showCosts", checked: false, value: "" } });
  await p.release("full");
  assert.doesNotMatch(p.view(), /<h2>Costs<\/h2>|feature-/);
  await p.nextTick();
  assert.equal(p.full(), 1);
});

test("costs off and on again while they are read: no second read, the running one shows", async () => {
  const s = shell();
  s.hold.full = true;
  const p = await start(s);
  await openSettings(p);
  await p.form.onchange({ target: { name: "showCosts", checked: false, value: "" } });
  await p.form.onchange({ target: { name: "showCosts", checked: true, value: "" } });
  await p.settle();
  assert.equal(p.full(), 1);
  assert.match(section(p.view()), new RegExp(LOADING));
  await p.release("full");
  assert.match(p.view(), /feature-2/);
});

test("a costs read that was already running does not stand in for the one after a switch", async () => {
  const s = shell({ detected_periods: true });
  s.hold.full = true;
  const p = await start(s);
  await openSettings(p);
  await p.form.onchange({ target: { name: "detected_periods", checked: false, value: "" } });
  await p.settle();
  assert.equal(p.full(), 1, "never two at once");
  await p.release("full");
  assert.doesNotMatch(p.view(), /feature-2/, "the answer from before the switch is dropped");
  assert.equal(p.full(), 2);
  await p.release("full");
  assert.match(p.view(), /feature-4/);
});

// ---------------------------------------------------------------- the hint in the settings dialog

const HINT = "settingsCostsHint";
const hint = p => p.el(HINT).innerHTML;
const toggle = (p, checked) => p.form.onchange({ target: { name: "showCosts", checked, value: "" } });

// Settings open, costs off; reads can be held from here on.
async function dialog() {
  const s = shell();
  const p = await start(s, { stored: {} });
  await openSettings(p);
  return { s, p };
}

test("the settings dialog has a place for the hint right under the costs switch", async () => {
  const { p } = await dialog();
  assert.match(p.el("settingsDlg").innerHTML, new RegExp(`name="showCosts">[^<]*</label>\\s*<div id="${HINT}">`));
  assert.equal(hint(p), "");
});

test("switching on says at once that the costs are read, in the dialog and in the window", async () => {
  const { s, p } = await dialog();
  s.hold.fast = true;
  s.hold.full = true;
  const built = p.el("settingsDlg").innerHTML;
  const switched = toggle(p, true);
  await p.settle();
  assert.equal(p.full(), 0, "the fast read is still running");
  assert.match(hint(p), new RegExp(`role="status">${LOADING}`));
  assert.match(section(p.view()), new RegExp(LOADING));
  await p.release("fast");
  await switched;
  assert.match(hint(p), new RegExp(LOADING));
  await p.release("full");
  assert.equal(hint(p), "");
  assert.equal(p.el("settingsDlg").innerHTML, built, "the dialog is not built again");
});

test("a failed costs read shows its error in the dialog, the next read says it reads again", async () => {
  const { s, p } = await dialog();
  s.hold.full = true;
  await toggle(p, true);
  await p.fail("full", new Error("broken <pipe>"));
  assert.match(hint(p), /role="alert">The costs could not be read: broken &lt;pipe&gt;/);
  await p.nextTick();
  assert.match(hint(p), new RegExp(LOADING));
});

test("switching off takes the hint of the dialog away", async () => {
  const { s, p } = await dialog();
  s.hold.full = true;
  await toggle(p, true);
  assert.match(hint(p), new RegExp(LOADING));
  await toggle(p, false);
  assert.equal(hint(p), "");
  await p.release("full");
  assert.equal(hint(p), "");
});

test("switching off before the fast read ends leaves no hint", async () => {
  const { s, p } = await dialog();
  s.hold.fast = true;
  const on = toggle(p, true);
  await p.settle();
  const off = toggle(p, false);
  await p.settle();
  assert.equal(hint(p), "");
  await p.release("fast");
  await Promise.all([on, off]);
  assert.equal(hint(p), "");
  assert.equal(p.full(), 0);
});

test("the dialog opened while the costs are read says so", async () => {
  const s = shell();
  s.hold.full = true;
  const p = await start(s);
  // A rebuilt dialog starts with an empty element.
  p.el(HINT).innerHTML = "";
  await openSettings(p);
  assert.match(hint(p), new RegExp(LOADING));
});

test("a failed fast read leaves no loading hint behind", async () => {
  const { s, p } = await dialog();
  s.hold.fast = true;
  const switched = toggle(p, true);
  await p.settle();
  assert.match(hint(p), new RegExp(LOADING));
  await p.fail("fast", new Error("no numbers"));
  await switched;
  assert.equal(hint(p), "");
  assert.doesNotMatch(p.view(), new RegExp(LOADING));
  assert.match(p.view(), /current values could not be read/);
});

test("a fast read with a newer schema leaves no loading hint behind", async () => {
  const { s, p } = await dialog();
  s.hold.fast = true;
  const switched = toggle(p, true);
  await p.settle();
  assert.match(hint(p), new RegExp(LOADING));
  await p.release("fast", { code: 0, stdout: JSON.stringify({ ...s.data(), version: 99 }), stderr: "" });
  await switched;
  assert.equal(hint(p), "");
});

test("a window hidden before the fast read ends reads no costs and leaves no loading hint", async () => {
  const { s, p } = await dialog();
  s.hold.fast = true;
  const switched = toggle(p, true);
  await p.settle();
  p.ctx.document.visibilityState = "hidden";
  await p.release("fast");
  await switched;
  assert.equal(p.full(), 0);
  assert.equal(hint(p), "");
});

// ---------------------------------------------------------------- removing the stored names

// Costs on and shown, the settings open. `answer` is what the core says to the removal.
async function removal({ answer = { code: 0, stdout: "ok\n", stderr: "" }, stored: settings = COSTS } = {}) {
  const s = shell({ collect_names: false, names_stored: true });
  const p = await start(s, { stored: settings });
  const inner = p.desktop.core;
  p.desktop.core = async args => (args[1] === "--forget-names" ? answer : inner(args));
  await openSettings(p);
  p.remove = async () => {
    p.el("forgetBtn").onclick();
    p.el("forgetConfirmBtn").onclick();
    await p.settle();
  };
  return { s, p };
}

const REMOVALS = [
  ["a removal", undefined],
  ["a failed removal", { code: 1, stdout: "the database is locked", stderr: "" }],
];

for (const [name, answer] of REMOVALS) {
  test(`${name} drops the held costs: they may carry the names`, async () => {
    const { s, p } = await removal({ answer });
    assert.match(p.view(), /feature-2/);
    s.hold.fast = true;
    s.hold.full = true;
    await p.remove();
    for (const step of ["before the numbers", "before the costs"]) {
      assert.doesNotMatch(p.view(), /feature-/, step);
      assert.match(section(p.view()), new RegExp(LOADING), step);
      assert.match(hint(p), new RegExp(LOADING), step);
      if (step === "before the numbers") await p.release("fast");
    }
    await p.release("full");
    assert.match(p.view(), /feature-4/);
    assert.equal(hint(p), "");
  });
}

test("a costs read that was already running does not bring the names back after the removal", async () => {
  const { s, p } = await removal();
  s.hold.full = true;
  await p.nextTick();
  await p.remove();
  assert.doesNotMatch(p.view(), /feature-/);
  await p.release("full");
  assert.doesNotMatch(p.view(), /feature-/, "the answer from before the removal is dropped");
  assert.match(section(p.view()), new RegExp(LOADING));
  assert.match(hint(p), new RegExp(LOADING));
  assert.equal(p.full(), 3, "and read again");
  await p.release("full");
  assert.match(p.view(), /feature-6/);
});

test("a failed costs read after the removal does not fall back to the old names", async () => {
  const { s, p } = await removal();
  s.hold.full = true;
  await p.remove();
  await p.fail("full", new Error("broken"));
  assert.doesNotMatch(p.view(), /feature-/);
  assert.match(section(p.view()), /The costs could not be read: broken/);
  assert.match(hint(p), /The costs could not be read: broken/);
});

test("a failed fast read after the removal leaves neither old names nor a loading hint", async () => {
  const { s, p } = await removal();
  s.hold.fast = true;
  await p.remove();
  await p.fail("fast", new Error("no numbers"));
  assert.match(p.view(), /current values could not be read/);
  assert.doesNotMatch(p.view(), /feature-/);
  assert.doesNotMatch(p.view(), new RegExp(LOADING));
  assert.equal(hint(p), "");
});

test("with the costs off the removal shows nothing of them", async () => {
  const { s, p } = await removal({ stored: {} });
  s.hold.fast = true;
  await p.remove();
  assert.doesNotMatch(p.view(), /<h2>Costs<\/h2>/);
  assert.equal(hint(p), "");
  await p.release("fast");
  assert.doesNotMatch(p.view(), /<h2>Costs<\/h2>/);
  assert.equal(p.full(), 0);
});
