// When the shell does not accept the menu bar item, the window says so and offers "Try again".
import { test } from "node:test";
import assert from "node:assert/strict";
import { liveData, runPage } from "./pageharness.mjs";

for (const [language, label] of [["de", "Erneut versuchen"], ["en", "Try again"]]) {
  test(`${language}: a rejected menu bar item shows "${label}", a click sets the item again`, async () => {
    const state = { ok: false };
    const page = await runPage(() => liveData(language), { trayAccepts: () => state.ok });
    const view = page.el("view");
    assert.match(view.innerHTML, /data-tray="retry"/);
    assert.ok(view.innerHTML.includes(`>${label}</button>`));
    // The harness elements find no children, so hand the page the button it would find.
    const button = { onclick: null };
    view.querySelectorAll = sel => (sel === '[data-tray="retry"]' ? [button] : []);
    await page.tick();
    await page.settle();
    assert.equal(typeof button.onclick, "function");
    const before = page.log.trays.length;
    state.ok = true;
    await button.onclick();
    await page.settle();
    assert.ok(page.log.trays.length > before, "tray.set ran again");
    assert.doesNotMatch(view.innerHTML, /data-tray="retry"/, "the notice is gone once the item is accepted");
  });
}
