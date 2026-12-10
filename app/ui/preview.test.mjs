// The preview line of the settings dialog shows what the menu bar item shows: the icon in front of the
// title, only when the item has an icon, and it follows every checkbox at once.
import { test } from "node:test";
import assert from "node:assert/strict";
import { liveData, openSettings, runPage } from "./pageharness.mjs";

async function opened(stored) {
  const page = await runPage(liveData("de"), stored ? { stored: { "tokentempo.settings": JSON.stringify(stored) } } : {});
  await openSettings(page);
  return page;
}
const change = async (page, name, checked) => { await page.form.onchange({ target: { name, checked, value: "" } }); await page.settle(); };
const icons = page => page.el("trayPreviewIcon").children;
const shown = page => !page.el("trayPreviewIcon").hidden;
const line = page => page.el("trayPreviewPre").textContent + page.el("trayPreviewTitle").textContent;

test("preview shows the icon in front of the title when the symbol is on", async () => {
  const page = await opened();
  assert.ok(shown(page));
  assert.equal(icons(page).length, 1);
  assert.equal(icons(page)[0].width, 36, "the canvas of the tray drawing");
  assert.match(line(page), /^Vorschau: \S/);
  assert.equal(page.el("trayPreviewPre").textContent, "Vorschau: ");
});

test("preview shows no icon when the symbol is off and a title is left", async () => {
  const page = await opened({ trayIcon: false });
  assert.ok(!shown(page));
  assert.equal(icons(page).length, 0);
  assert.notEqual(page.el("trayPreviewTitle").textContent, "(nur Symbol)");
});

test("preview follows the checkbox at once, both ways", async () => {
  const page = await opened();
  await change(page, "trayIcon", false);
  assert.ok(!shown(page));
  assert.equal(icons(page).length, 0);
  await change(page, "trayIcon", true);
  assert.ok(shown(page));
  assert.equal(icons(page).length, 1);
});

test("preview shows the icon when the title is empty, like the menu bar", async () => {
  const page = await opened({ trayIcon: false, trayParts: { arrow: false, used: false, forecast: false, five: false } });
  assert.equal(page.log.trays.at(-1).icon !== undefined, true, "the menu bar item has an icon");
  assert.ok(shown(page));
  assert.equal(page.el("trayPreviewTitle").textContent, "(nur Symbol)");
});

test("the title text is unchanged", async () => {
  const page = await opened();
  assert.equal(page.el("trayPreviewTitle").textContent, page.log.trays.at(-1).title);
});

test("the icon is tinted by the colour scheme through one variable", async () => {
  const { html } = await import("./pageharness.mjs");
  assert.match(html, /\.previewicon canvas \{[^}]*filter: var\(--icon-filter, none\)/);
  const dark = html.match(/--icon-filter: invert\(1\)/g) || [];
  assert.equal(dark.length, 2, "the media query block and the explicit dark theme");
});
