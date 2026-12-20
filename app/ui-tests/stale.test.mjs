// A read error never shows invented numbers: the window keeps the last real values with a banner,
// and the menu bar item and the Dock badge are set again from them, with an age mark once they are old.
import { test } from "node:test";
import assert from "node:assert/strict";
import { liveData, runPage } from "./pageharness.mjs";

const strip = text => text.replace(/<[^>]*>/g, " ");

// Data with values that cannot be mistaken for the sample (55.1 % used), observed `ageSeconds` ago.
function data(language, ageSeconds, limit = 3600) {
  const now = Math.floor(Date.now() / 1000);
  const d = liveData(language, { now });
  d.snapshot = { ...d.snapshot, observed_at: now - ageSeconds, age_seconds: ageSeconds, age_shown_after: limit };
  d.week = { ...d.week, used: 41.3, point: 63.2 };
  return d;
}

// The page asks `Date` at the moment it needs it, so a test can move the clock the page sees.
function moveClockBy(page, seconds) {
  const Real = Date;
  const shifted = () => Real.now() + seconds * 1000;
  page.ctx.Date = class extends Real {
    constructor(...args) { if (args.length) super(...args); else super(shifted()); }
    static now() { return shifted(); }
  };
}

// Runs a page whose `json` call can be switched to fail; returns the page and the switch.
async function pageThatCanFail(language, ageSeconds, limit) {
  const state = { fail: false };
  const good = data(language, ageSeconds, limit);
  const page = await runPage(() => {
    if (state.fail) throw new Error("boom");
    return good;
  });
  const refresh = async () => { await page.log.menus.at(-1)[0].submenu[1].click(); await page.settle(); };
  return { page, state, refresh, good };
}

for (const [language, banner, tooltip] of [
  ["de", /Stand von \d\d:\d\d, aktuelle Werte nicht lesbar: boom/, /^Stand \d\d:\d\d$/],
  ["en", /As of \d\d:\d\d, current values could not be read: boom/, /^As of \d\d:\d\d$/],
]) {
  test(`${language}: after a read error the window keeps the last real values with a banner`, async () => {
    const { page, state, refresh } = await pageThatCanFail(language, 120);
    assert.match(page.el("view").innerHTML, /41[.,]3/);
    state.fail = true;
    await refresh();
    const view = page.el("view").innerHTML;
    assert.match(strip(view), banner);
    assert.match(view, /41[.,]3/, "the last real value stays");
    assert.doesNotMatch(view, /55[.,]1/, "no number of the sample");
  });

  test(`${language}: the tooltip names the time of the values once they are older than the limit`, async () => {
    const { page, state, refresh } = await pageThatCanFail(language, 120);
    state.fail = true;
    await refresh();
    assert.doesNotMatch(page.log.trays.at(-1).title, /^~/);
    moveClockBy(page, 3600);
    await refresh();
    assert.match(page.log.trays.at(-1).toolTip, tooltip);
  });
}

test("the first call fails: the window shows the error and no number at all", async () => {
  const page = await runPage(() => { throw new Error("boom"); });
  const view = strip(page.el("view").innerHTML);
  assert.match(view, /boom/);
  assert.doesNotMatch(view, /\d\s*%/, "no percentage");
  assert.doesNotMatch(page.el("view").innerHTML, /55[.,]1/);
});

test("a read error sets the menu bar item and the badge again; the age mark `~` comes only past the limit", async () => {
  const { page, state, refresh } = await pageThatCanFail("en", 120);
  assert.doesNotMatch(page.log.trays.at(-1).title, /^~/);
  state.fail = true;
  const [trays, badges] = [page.log.trays.length, page.log.badges.length];
  await refresh();
  assert.equal(page.log.trays.length, trays + 1, "tray set again after the error");
  assert.equal(page.log.badges.length, badges + 1, "badge set again after the error");
  assert.doesNotMatch(page.log.trays.at(-1).title, /^~/, "still under the limit");
  moveClockBy(page, 3600);
  await refresh();
  assert.match(page.log.trays.at(-1).title, /^~ ?\S/, "past the limit");
  assert.equal(page.log.trays.length, trays + 2);
});

test("values that are old from the start carry the mark too, the limit comes from the core", async () => {
  const old = await runPage(data("en", 7200, 3600));
  assert.match(old.log.trays.at(-1).title, /^~/);
  const patient = await runPage(data("en", 7200, 10800));
  assert.doesNotMatch(patient.log.trays.at(-1).title, /^~/);
  const without = data("en", 7200);
  delete without.snapshot.age_shown_after;
  assert.doesNotMatch((await runPage(without)).log.trays.at(-1).title, /^~/, "an older core names no limit: no mark");
});

test("the source line of the footer counts the age on, also after an error", async () => {
  const { page, state, refresh } = await pageThatCanFail("en", 120);
  state.fail = true;
  moveClockBy(page, 3 * 3600);
  await refresh();
  assert.match(strip(page.el("view").innerHTML), /3 h 02 min/);
});
