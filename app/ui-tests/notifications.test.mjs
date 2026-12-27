// macOS shows nothing when notifications are off or the question was missed: the settings are the
// one place that can say so.
import { test } from "node:test";
import assert from "node:assert/strict";
import { liveData, openSettings, runPage, sample } from "./pageharness.mjs";

const OFF = {
  de: "macOS zeigt keine Mitteilungen und kein Dock-Abzeichen von TokenTempo. Einschalten unter Systemeinstellungen > Mitteilungen > TokenTempo.",
  en: "macOS shows no notifications and no Dock badge from TokenTempo. Switch them on under System Settings > Notifications > TokenTempo.",
};
const UNKNOWN = { de: "Mitteilungen: Zustand nicht lesbar.", en: "Notifications: state not readable." };
const HEADING = { de: "<legend>Mitteilungen</legend>", en: "<legend>Notifications</legend>" };
const BADGE = { de: "<legend>Abzeichen am Dock-Symbol</legend>", en: "<legend>Badge on the Dock icon</legend>" };

const settingsOf = async (language, options) => openSettings(await runPage(liveData(language), options));

for (const language of ["de", "en"]) {
  for (const [state, text] of [["denied", OFF], ["undecided", OFF], ["unknown", UNKNOWN]]) {
    test(`${language}: ${state} shows the hint right after the Dock badge`, async () => {
      const html = await settingsOf(language, { notifyState: state });
      const after = html.slice(html.indexOf(BADGE[language]));
      const next = after.slice(after.indexOf("</fieldset>"));
      assert.match(next, new RegExp(`^</fieldset>\\s*<fieldset>${HEADING[language]}`));
      assert.ok(next.includes(`>${text[language]}<`), next.slice(0, 300));
      assert.equal(html.split(HEADING[language]).length, 2, "one section");
    });
  }

  test(`${language}: allowed shows no section`, async () => {
    const html = await settingsOf(language, { notifyState: "allowed" });
    assert.ok(html.includes(BADGE[language]));
    assert.ok(!html.includes(HEADING[language]));
    assert.ok(!html.includes(OFF[language]) && !html.includes(UNKNOWN[language]));
  });

  test(`${language}: a state that cannot be read shows the text for unknown`, async () => {
    const html = await settingsOf(language, { notifyStateFails: true });
    assert.ok(html.includes(UNKNOWN[language]));
  });
}

test("each opening reads the state again", async () => {
  let state = "denied";
  const page = await runPage(liveData("en"), { notifyState: () => state });
  assert.ok((await openSettings(page)).includes(OFF.en));
  state = "allowed";
  page.el("settingsDlg").close();
  assert.ok(!(await openSettings(page)).includes(HEADING.en));
});

test("a language change in the open dialog keeps the hint, in the new language", async () => {
  let language = "de";
  const page = await runPage(() => liveData(language), {
    notifyState: "denied",
    onConfig: args => { language = args[2]; },
  });
  assert.ok((await openSettings(page)).includes(OFF.de));
  await page.form.onchange({ target: { name: "language", value: "en" } });
  await page.settle();
  const html = page.el("settingsDlg").innerHTML;
  assert.ok(html.includes(OFF.en));
  assert.ok(!html.includes(OFF.de));
});

test("a notification that cannot be sent is warned about and the page goes on", async () => {
  const data = { ...liveData("en"), week: { ...sample.week, status: "limited" } };
  const page = await runPage(data, { stored: { "tokentempo.lastStatus": "room" }, notifyFails: true });
  assert.equal(page.log.notifications.length, 1);
  assert.ok(page.log.warnings.some(w => w.some(x => x?.message === "no answer from macOS")), "warning in the console");
  const before = page.log.order.filter(x => x === "core").length;
  page.tick();
  await page.settle();
  assert.ok(page.log.order.filter(x => x === "core").length > before, "the next beat still reads");
});
