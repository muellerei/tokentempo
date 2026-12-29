// Reads that must have started after a change, and redraws that read nothing: they keep what the last
// fast read left in the window. The slow answers arrive when the test says so.
import { test } from "node:test";
import assert from "node:assert/strict";
import { liveData, openSettings, runPage } from "./pageharness.mjs";

// `state` is what the core would answer now; `held` are the answers the test has not released yet.
async function page(settings = {}, options = {}) {
  const state = { language: "en", plan: "before", version: 2, hold: {}, fail: false };
  const held = [];
  const data = () => {
    const d = liveData(state.language);
    d.snapshot.plan = state.plan;
    d.version = state.version;
    d.costs.features[0].feature = `costs-${state.plan}`;
    return d;
  };
  const p = await runPage(data, {
    stored: { "tokentempo.settings": JSON.stringify(settings) },
    onConfig: args => { if (args[1] === "language") state.language = args[2]; },
    hold: args => {
      if (state.fail) return Promise.reject(new Error("no numbers"));
      if (!state.hold[args.includes("--no-costs") ? "fast" : "full"]) return undefined;
      return new Promise(resolve => held.push(resolve));
    },
    ...options,
  });
  p.state = state;
  p.view = () => p.el("view").innerHTML;
  p.releaseAll = async () => { held.splice(0).forEach(resolve => resolve()); await p.settle(); };
  // A tick whose fast read stays unanswered; later reads are answered at once.
  p.holdOneRead = async () => {
    state.hold.fast = true;
    p.tick();
    await p.settle();
    state.hold.fast = false;
  };
  p.flip = async (name, checked, value = "") => {
    const done = p.form.onchange({ target: { name, checked, value } });
    await p.settle();
    return done;
  };
  return p;
}

// -------------------------------------------------------------- after a change

test("a language change does not share a read that started before it", async () => {
  const p = await page();
  await openSettings(p);
  await p.holdOneRead();
  const done = p.flip("language", true, "de");
  await p.settle();
  await p.releaseAll();
  await done;
  await p.settle();
  assert.match(p.view(), /Wochenlimit/);
  assert.equal(p.log.menus.at(-1)[0].submenu[1].label, "Jetzt aktualisieren");
});

test("a language change keeps the running costs read: the costs hold no translated text", async () => {
  const p = await page({ showCosts: true });
  await openSettings(p);
  p.state.plan = "running";
  p.state.hold.full = true;
  p.tick();
  await p.settle();
  p.state.plan = "later";
  p.log.calls.length = 0;
  await p.flip("language", true, "de");
  await p.releaseAll();
  assert.equal(p.log.calls.filter(a => a.join(" ") === "json").length, 0, "the running read is not thrown away");
  assert.match(p.view(), /costs-running/);
});

test("the refresh button shows a read that started after the collecting ended", async () => {
  const p = await page();
  await p.holdOneRead();
  p.state.plan = "after";
  p.log.calls.length = 0;
  p.el("refreshBtn").onclick();
  await p.settle();
  await p.releaseAll();
  assert.deepEqual(p.log.calls.map(a => a.join(" ")), ["collect --force", "json --no-costs"]);
  assert.match(p.view(), /after/);
});

// -------------------------------------------------------------- redraws without a read

// The tray retry button stands in the dialog; the fake document has to offer it.
const retry = { onclick: null };
async function trayRetry(p) {
  p.el("settingsDlg").querySelectorAll = () => [retry];
  await openSettings(p);
  await retry.onclick();
  await p.settle();
}

const REDRAWS = [
  ["the guard switch", async p => { await openSettings(p); await p.flip("showGuard", true); }],
  ["the costs switch going off", async p => { await openSettings(p); await p.flip("showCosts", false); }],
  ["the tray retry button", trayRetry],
];

for (const [name, redraw] of REDRAWS) {
  test(`${name} keeps the banner of the failed read`, async () => {
    const p = await page({ showCosts: true });
    p.state.fail = true;
    p.tick();
    await p.settle();
    assert.match(p.view(), /could not be read: no numbers/);
    await redraw(p);
    assert.match(p.view(), /could not be read: no numbers/);
  });

  test(`${name} leaves the hint for a newer schema alone`, async () => {
    const p = await page({ showCosts: true });
    p.state.version = 99;
    p.tick();
    await p.settle();
    const hint = p.view();
    assert.doesNotMatch(hint, /<section/);
    await redraw(p);
    assert.equal(p.view(), hint);
  });
}

test("the week switch and the folds keep the banner of the failed read", async () => {
  const p = await page({ showCosts: true, showGuard: true });
  p.state.fail = true;
  p.tick();
  await p.settle();
  for (const id of ["weekPreviousBtn", "featuresMoreBtn"]) {
    p.el(id).onclick();
    assert.match(p.view(), /could not be read: no numbers/, id);
  }
});
