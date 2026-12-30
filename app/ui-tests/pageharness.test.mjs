// The harness itself: what every test that compares two pages relies on.
import { test } from "node:test";
import assert from "node:assert/strict";
import { liveData, runPage } from "./pageharness.mjs";

// The footer names the minute of the last read. Two pages drawn on either side of a full minute would differ.
test("two pages of one test file show the same time, however long the first one took", async t => {
  t.mock.timers.enable({ apis: ["Date"], now: new Date(2026, 11, 30, 13, 59, 59) });
  const view = async () => (await runPage(liveData("en"))).el("view").innerHTML;
  const before = await view();
  t.mock.timers.tick(2000);
  assert.match(before, /Queried \d\d:\d\d/);
  assert.equal(await view(), before);
});
