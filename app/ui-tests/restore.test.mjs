// The window starts hidden; the page has the shell restore it (size, place) and shows it first thing, before any
// question to the core, and again when that did not work.
import { test } from "node:test";
import assert from "node:assert/strict";
import { liveData, runPage } from "./pageharness.mjs";

const count = (log, what) => log.order.filter(x => x === what).length;
const calls = page => JSON.parse(JSON.stringify(page.log.windowCalls));
const hideOnBlurOff = { "tokentempo.settings": JSON.stringify({ hideOnBlur: false }) };

test("the menu bar item comes first, then restore and show, before the page asks the core anything", async () => {
  const { log } = await runPage(liveData("en"));
  assert.deepEqual(log.order.slice(0, 4), ["tray", "restore", "show", "coreInstalled"]);
  assert.equal(count(log, "show"), 1, "shown once when the first attempt worked");
});

test("restore takes no argument: the shell does not know the hide on blur setting", async () => {
  assert.deepEqual(calls(await runPage(liveData("en"))), [[]]);
  assert.deepEqual(calls(await runPage(liveData("en"), { stored: hideOnBlurOff })), [[]]);
});

test("without the core the window is restored and shown too", async () => {
  const { log } = await runPage(liveData("en"), { installed: false });
  assert.deepEqual(log.order, ["tray", "restore", "show", "coreInstalled"]);
});

test("a failing restore does not keep the window hidden", async () => {
  const { log } = await runPage(liveData("en"), { restoreFails: true });
  assert.ok(count(log, "show") >= 1);
  assert.ok(log.order.indexOf("show") < log.order.indexOf("coreInstalled"));
});

test("a refused first show is tried again at the end, with the core", async () => {
  const { log } = await runPage(liveData("en"), { showFailsOnce: true });
  assert.equal(count(log, "show"), 2);
  assert.equal(count(log, "restore"), 2);
  assert.equal(log.order.at(-1), "show", "the second try comes after the startup work");
});

test("a refused first show is tried again at the end, without the core", async () => {
  const { log } = await runPage(liveData("en"), { showFailsOnce: true, installed: false });
  assert.deepEqual(log.order, ["tray", "restore", "show", "coreInstalled", "restore", "show"]);
});

test("a failing startup does not leave the window hidden", async () => {
  const { log } = await runPage(liveData("en"), { showFailsOnce: true, coreFails: true });
  assert.equal(count(log, "show"), 2);
});

test("the page does not place the window at start: restore does", async () => {
  const { log } = await runPage(liveData("en"));
  assert.deepEqual(log.order.slice(0, 3), ["tray", "restore", "show"]);
});

test("with hide on blur off the window is not placed either", async () => {
  const { log } = await runPage(liveData("en"), { stored: hideOnBlurOff });
  assert.deepEqual(log.order.slice(0, 3), ["tray", "restore", "show"]);
});

test("the item before the first show is built the way the click mode and the menu mode will keep it", async () => {
  const click = (await runPage(liveData("en"))).log.trays[0];
  assert.equal(typeof click.click, "function");
  assert.equal(click.menu, undefined);
  const menu = (await runPage(liveData("en"), { stored: { "tokentempo.settings": JSON.stringify({ trayClick: "menu" }) } })).log.trays[0];
  assert.ok(Array.isArray(menu.menu) && menu.menu.length > 0);
  assert.ok(click.icon, "an item needs an icon or a title");
});

test("a refused first item does not keep the window hidden, and the data sets the item again", async () => {
  let n = 0;
  const page = await runPage(liveData("en"), { trayAccepts: () => { if (++n === 1) throw new Error("no item"); return true; } });
  assert.deepEqual(page.log.order.slice(0, 3), ["tray", "restore", "show"]);
  assert.ok(page.log.trays.length >= 2, "the first real update still runs");
  assert.doesNotMatch(page.el("view").innerHTML, /error/i);
});
