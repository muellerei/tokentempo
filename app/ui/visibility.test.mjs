// The costs are only read while the window is visible: a hidden window ticks with `json --no-costs`,
// keeps the costs it has, and showing the window reads `json` once.
import { test } from "node:test";
import assert from "node:assert/strict";
import { liveData, runPage } from "./pageharness.mjs";

const jsonCalls = page => JSON.parse(JSON.stringify(page.log.calls.filter(a => a[0] === "json")));

async function page() {
  const p = await runPage(() => liveData("en"));
  p.log.calls.length = 0;
  return p;
}

test("a tick of a visible window reads json with the costs", async () => {
  const p = await page();
  p.tick();
  await p.settle();
  assert.deepEqual(jsonCalls(p), [["json"]]);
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
  assert.deepEqual(jsonCalls(p), [["json"]]);
});

test("showing the window reads json once", async () => {
  const p = await page();
  p.ctx.document.visibilityState = "hidden";
  p.setVisibility("hidden");
  await p.settle();
  p.log.calls.length = 0;
  p.setVisibility("visible");
  await p.settle();
  assert.deepEqual(jsonCalls(p), [["json"]]);
});

test("showing twice in a row does not read twice while a read runs", async () => {
  const p = await page();
  p.setVisibility("hidden");
  await p.settle();
  p.log.calls.length = 0;
  p.setVisibility("visible");
  p.setVisibility("visible");
  await p.settle();
  assert.deepEqual(jsonCalls(p), [["json"]]);
});

test("showing while a hidden read runs waits for it, then reads the costs once", async () => {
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
