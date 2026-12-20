// The app and the core must come from the same release: a different core version, or a schema
// newer than the app knows, shows the hint to run `tokentempo setup` instead of wrong values.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";
import { html, liveData, openSettings, runPage } from "./pageharness.mjs";

const HINT = { de: /`tokentempo setup` ausführen, um die App zu aktualisieren/, en: /run `tokentempo setup` to update the app/ };
const strip = text => text.replace(/<[^>]*>/g, " ");
const known = Number(html.match(/KNOWN_SCHEMA = (\d+)/)[1]);

async function settingsOf(language, { core_version, appVersion, appVersionFails } = {}) {
  const d = liveData(language);
  if (core_version !== undefined) d.core_version = core_version;
  const page = await runPage(d, { appVersion, appVersionFails });
  return strip(await openSettings(page));
}

for (const language of ["de", "en"]) {
  test(`${language}: a different core version shows the hint in the settings`, async () => {
    assert.match(await settingsOf(language, { core_version: "0.3.0", appVersion: "0.2.0" }), HINT[language]);
  });

  test(`${language}: a pre-release against the release counts as different`, async () => {
    assert.match(await settingsOf(language, { core_version: "0.2.0", appVersion: "0.2.0-beta.1" }), HINT[language]);
  });

  test(`${language}: the same version shows no hint`, async () => {
    assert.doesNotMatch(await settingsOf(language, { core_version: "0.2.0", appVersion: "0.2.0" }), /tokentempo setup/);
  });
}

test("an old core without core_version gives no hint", async () => {
  assert.doesNotMatch(await settingsOf("en", { appVersion: "0.2.0" }), /tokentempo setup/);
});

test("core_version that is not text gives no hint", async () => {
  for (const bad of [null, 2, {}, ""]) {
    assert.doesNotMatch(await settingsOf("en", { core_version: bad, appVersion: "0.2.0" }), /tokentempo setup/, JSON.stringify(bad));
  }
});

test("an app that cannot tell its version gives no hint and no error", async () => {
  const text = await settingsOf("en", { core_version: "0.3.0", appVersionFails: true });
  assert.doesNotMatch(text, /tokentempo setup/);
  const page = await runPage(liveData("en", { core_version: "0.3.0" }), { appVersionFails: true });
  assert.match(page.el("view").innerHTML, /55 %/, "the values still show");
});

test("the hint does not replace the values when only the version differs", async () => {
  const page = await runPage(liveData("en", { core_version: "0.3.0" }), { appVersion: "0.2.0" });
  assert.match(page.el("view").innerHTML, /55 %/);
});

for (const language of ["de", "en"]) {
  test(`${language}: a newer schema shows the hint instead of the values`, async () => {
    const page = await runPage(liveData(language, { version: known + 1 }));
    const view = page.el("view").innerHTML;
    assert.match(strip(view), HINT[language]);
    assert.doesNotMatch(view, /55 %/, "no value of a schema the app does not know");
    assert.equal(page.log.trays.length, 1, "only the item made before any data, none from unknown values");
  });
}

test("the known schema, an older one, a missing one and a non-integer show the values", async () => {
  for (const version of [known, known - 1, undefined, "9", 99.5, null]) {
    const d = liveData("en", { version });
    if (version === undefined) delete d.version;
    const page = await runPage(d);
    const view = page.el("view").innerHTML;
    assert.match(view, /55 %/, `version ${JSON.stringify(version)}`);
    assert.doesNotMatch(strip(view), /tokentempo setup/);
  }
});

test("the schema the app knows is the one the sample data carries", () => {
  assert.equal(JSON.parse(html.match(/id="sample-data">(.*?)<\/script>/s)[1]).version, known);
});

// The adapter asks the shell through window.__TAURI__.app, the only file that knows it.
test("the adapter hands out the version of the app", async () => {
  const win = {};
  win.window = win;
  win.addEventListener = () => {};
  win.__TAURI__ = { core: { invoke: async () => null }, app: { getVersion: async () => "0.2.0" } };
  vm.runInNewContext(readFileSync(new URL("../ui/desktop.js", import.meta.url), "utf8"), win);
  const d = await win.claude.use("desktop");
  assert.equal(await d.app.version(), "0.2.0");
});

test("the adapter turns a failing getVersion into an Error", async () => {
  const win = {};
  win.window = win;
  win.addEventListener = () => {};
  win.__TAURI__ = { core: { invoke: async () => null }, app: { getVersion: async () => { throw "denied"; } } };
  vm.runInNewContext(readFileSync(new URL("../ui/desktop.js", import.meta.url), "utf8"), win);
  const d = await win.claude.use("desktop");
  await assert.rejects(() => d.app.version(), e => e.message === "denied");
});
