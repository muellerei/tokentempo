// "Hide on blur" only decides whether the window hides: the page never tells the shell about it, and a click on
// the symbol shows or hides the window and calls nothing else of the shell, whatever the setting.
import { test } from "node:test";
import assert from "node:assert/strict";
import { liveData, openSettings, runPage } from "./pageharness.mjs";

const hideOnBlurOff = { "tokentempo.settings": JSON.stringify({ hideOnBlur: false }) };

async function change(page, name, checked, value = "") {
  await openSettings(page);
  await page.form.onchange({ target: { name, checked, value } });
  await page.settle();
}

// A click on the menu bar symbol while the window is not in front.
async function click(page) {
  page.ctx.document.hasFocus = () => false;
  await page.log.trays.at(-1).click();
  await page.settle();
}

test("switching hide on blur off or on does not call the shell", async () => {
  const p = await runPage(liveData("en"));
  p.log.order.length = 0;
  await change(p, "hideOnBlur", false);
  await change(p, "hideOnBlur", true);
  assert.deepEqual(p.log.order.filter(x => x !== "tray"), [], "the item is set again, the window is not touched");
});

test("a click on the symbol only shows the window, with hide on blur on", async () => {
  const p = await runPage(liveData("en"));
  p.log.order.length = 0;
  await click(p);
  assert.deepEqual(p.log.order, ["show"]);
});

test("a click on the symbol only shows the window, with hide on blur off", async () => {
  const p = await runPage(liveData("en"), { stored: hideOnBlurOff });
  p.log.order.length = 0;
  await click(p);
  assert.deepEqual(p.log.order, ["show"]);
});

test("a click after switching the setting still only shows the window", async () => {
  const p = await runPage(liveData("en"), { stored: hideOnBlurOff });
  await change(p, "hideOnBlur", true);
  p.log.order.length = 0;
  await click(p);
  assert.deepEqual(p.log.order, ["show"]);
});
