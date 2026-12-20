// The app speaks the language the core names: dictionary, page and language switch.
import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import vm from "node:vm";
import { html, liveData, openSettings, runPage, sample } from "./pageharness.mjs";

const here = new URL("../ui/", import.meta.url);
const win = {};
win.window = win;
vm.runInNewContext(readFileSync(new URL("texts.js", here), "utf8"), win);
const { STRINGS, create } = win.texts;

// Function words that only one of the two languages has. A hit in the other language is a text left untranslated.
const GERMAN = /\b(und|der|die|das|nicht|ist|ein|eine|mit|für|wird|sonst|noch|beim|dein|deine|deinem|deines|dir|du|auf|nach|bis|zum|zur|vor|gewichtet|verbraucht|Einstellungen|Menüleiste|Verbrauch|Prognose|Woche|Wochen|Tage|Tagen|Stunden|Fenster|Quelle|Daten|Rolle|Läufe|Kosten|Bremse|Hinweis|Rückfrage|unbekannt|Sprache|Fertig|Aus|Nur)\b|[äöüÄÖÜß„]/;
const ENGLISH = /\b(the|and|you|your|is|are|not|with|for|will|until|before|once|forecast|window|settings|refresh|source|weekly|costs|last|days|hours|used|weighted|uncertainty|only|off|done|language|guard|queried)\b/i;
// Same text in both languages on purpose.
const SAME = new Set(["reset", "app.settings.symbol", "app.settings.start", "gs.starts"]);

test("every key exists in both languages", () => {
  assert.deepEqual(Object.keys(STRINGS.de).sort(), Object.keys(STRINGS.en).sort());
  for (const lang of ["de", "en"]) for (const [k, v] of Object.entries(STRINGS[lang])) assert.ok(v.length > 0, `${lang} ${k}`);
});

test("English has no German text, German no English text", () => {
  for (const [k, v] of Object.entries(STRINGS.en)) assert.doesNotMatch(v.replace(/\{\w+\}/g, " "), GERMAN, `en ${k}: ${v}`);
  for (const [k, v] of Object.entries(STRINGS.de)) assert.doesNotMatch(v.replace(/\{\w+\}/g, " "), ENGLISH, `de ${k}: ${v}`);
  for (const k of Object.keys(STRINGS.de)) {
    if (!SAME.has(k)) assert.notEqual(STRINGS.de[k], STRINGS.en[k], `${k} is the same in both languages`);
  }
});

test("a key shared with the core carries the text of the core", () => {
  const core = JSON.parse(execFileSync("python3", ["-I", "-c",
    "import sys, json; sys.path.insert(0, 'src'); from tokentempo.i18n import STRINGS; print(json.dumps(STRINGS))"],
  { cwd: new URL("../..", import.meta.url), encoding: "utf8" }));
  const own = new Set(["cd.title.one", "cd.empty.one"]);
  for (const lang of ["de", "en"]) {
    for (const [k, v] of Object.entries(STRINGS[lang])) {
      if (k.startsWith("app.") || own.has(k)) continue;
      assert.equal(v, core[lang][k], `${lang} ${k} differs from i18n.py`);
    }
  }
});

test("plural: the singular is used for 1 only, and the translator falls back to English and to the key", () => {
  const de = create("de"), en = create("en");
  assert.equal(de.plural("gs.title", 1, { starts: 1, period: "x" }), "Bremse: 1 Subagent-Start x");
  assert.equal(de.plural("gs.title", 2, { starts: 2, period: "x" }), "Bremse: 2 Subagent-Starts x");
  assert.equal(en.plural("gs.title", 1, { starts: 1, period: "x" }), "Guard: 1 subagent start x");
  assert.equal(en.plural("gs.title", 0, { starts: 0, period: "x" }), "Guard: 0 subagent starts x");
  assert.equal(create("fr").language, "en");
  assert.equal(en.t("no.such.key"), "no.such.key");
  assert.equal(de.number(1.25, 1), "1,3");
  assert.equal(en.number(1.25, 1), "1.3");
  assert.equal(de.integer(1234567), "1.234.567");
  assert.equal(en.integer(1234567), "1,234,567");
});

const RAW_KEY = /\b(?:app|gs|cd|status|bar|note|explain|source|history|rhythm|costs|compare|pace|stage)\.[a-z_]+/;

for (const lang of ["de", "en"]) {
  const other = lang === "de" ? ENGLISH : GERMAN;
  const strip = text => text.replace(/<[^>]*>/g, " ");

  test(`${lang}: the page, the settings, the tray menu and the app menu use only that language`, async () => {
    const page = await runPage(liveData(lang));
    assert.equal(page.documentElement.lang, lang);
    const view = strip(page.el("view").innerHTML);
    assert.match(view, lang === "de" ? /Wochenlimit/ : /Weekly limit/);
    const settings = strip(await openSettings(page));
    const tray = JSON.stringify(page.log.trays.at(-1));
    const menus = JSON.stringify(page.log.menus);
    // Data words of the sample (families, roles, project names) are not texts of the app.
    const scrub = t => t.replace(/beispiel-app|admin-area|tokentempo|builder|unknown|sonnet|opus|haiku|Max 20x|Claude Code|claude\.ai/g, " ");
    for (const [name, text] of [["view", view], ["settings", settings], ["tray", tray], ["menus", menus]]) {
      assert.doesNotMatch(scrub(text), other, `${lang} ${name}`);
      assert.doesNotMatch(text, RAW_KEY, `${lang} ${name}: a key shows instead of a text`);
    }
    assert.doesNotMatch(page.el("view").innerHTML, /undefined|NaN|null/);
    // The titles of the Edit and Window menu and the close entry come from the page, not from the shell.
    const [, edit, window] = page.log.menus.at(-1);
    assert.deepEqual([edit.role, edit.label, window.role, window.label, window.closeLabel],
      lang === "de" ? ["editMenu", "Bearbeiten", "windowMenu", "Fenster", "Fenster schließen"]
        : ["editMenu", "Edit", "windowMenu", "Window", "Close window"]);
    // The entries the system would name by its own language are named by the page.
    const [app] = page.log.menus.at(-1);
    const expected = lang === "de"
      ? { app: ["TokenTempo ausblenden", "Andere ausblenden", "TokenTempo beenden"],
          edit: ["Widerrufen", "Wiederholen", "Ausschneiden", "Kopieren", "Einsetzen", "Alles auswählen"] }
      : { app: ["Hide TokenTempo", "Hide Others", "Quit TokenTempo"],
          edit: ["Undo", "Redo", "Cut", "Copy", "Paste", "Select All"] };
    assert.deepEqual([app.labels.hide, app.labels.hideOthers, app.labels.quit], expected.app);
    assert.deepEqual(["undo", "redo", "cut", "copy", "paste", "selectAll"].map(k => edit.labels[k]), expected.edit);
  });

  test(`${lang}: the notification and the setup hint are in that language`, async () => {
    for (const status of ["ease", "limited"]) {
      const data = { ...liveData(lang), week: { ...sample.week, status, factor: 0.8 } };
      const page = await runPage(data, { stored: { "tokentempo.lastStatus": "room" } });
      assert.equal(page.log.notifications.length, 1, status);
      const body = page.log.notifications[0].body;
      assert.doesNotMatch(body, other, body);
      assert.match(body, lang === "de" ? /Reduziere auf etwa 80 %|Claude-Limit ist erreicht/ : /slow down to about 80 %|Claude limit is reached/);
    }
    const none = await runPage(liveData(lang), { installed: false });
    assert.match(none.el("setup").innerHTML, /<pre>\.\/install\.sh<\/pre>/);
    assert.match(none.el("setup").innerHTML, /docs\/installation\.md/);
  });
}

test("without a core the page uses the fallback of the core, English", async () => {
  const page = await runPage(liveData("de"), { installed: false });
  assert.equal(page.documentElement.lang, "en");
  assert.match(page.el("view").innerHTML, /Sample data/);
});

test("in a plain browser the sample is shown in English with its banner", async () => {
  const page = await runPage(liveData("de"), { browser: true });
  assert.equal(page.documentElement.lang, "en");
  assert.match(page.el("view").innerHTML, /The TokenTempo app shows real values/);
});

test("the language never comes from the browser", () => {
  assert.doesNotMatch(html, /navigator\.language|navigator\.languages|Intl\.DateTimeFormat\(\)\.resolvedOptions/);
  assert.doesNotMatch(html, /localStorage[^\n]*language|language[^\n]*localStorage/);
});

test("the switch shows the stored choice, labelled in the active language", async () => {
  for (const [active, labels] of [["de", ["Automatisch", "Deutsch", "Englisch"]], ["en", ["Automatic", "German", "English"]]]) {
    for (const choice of ["auto", "de", "en"]) {
      const page = await runPage(liveData(active, { language_setting: choice }));
      const dlg = await openSettings(page);
      for (const label of labels) assert.ok(dlg.includes(label), `${active}: ${label}`);
      const checked = [...dlg.matchAll(/<input type="radio" name="language" value="(\w+)" checked>/g)].map(m => m[1]);
      assert.deepEqual(checked, [choice]);
    }
  }
});

test("an unknown stored choice shows as automatic", async () => {
  const page = await runPage(liveData("en", { language_setting: "fr" }));
  assert.match(await openSettings(page), /name="language" value="auto" checked/);
});

test("the switch sets the language through the named call and swaps every text in place", async () => {
  for (const value of ["de", "en"]) {
    let stored = value === "de" ? "en" : "de";
    const data = () => liveData(stored, { language_setting: stored });
    const page = await runPage(data, { onConfig: args => { stored = args[2]; } });
    await openSettings(page);
    const before = page.log.calls.length;
    await page.form.onchange({ target: { name: "language", value } });
    assert.equal(JSON.stringify(page.log.calls[before]), JSON.stringify(["config", "language", value]));
    assert.equal(page.log.reloads, 0);
    assert.equal(page.documentElement.lang, value);
    assert.equal(page.el("settingsDlg").open, true, "the dialog stays open");
    assert.match(page.el("settingsDlg").innerHTML, new RegExp(`name="language" value="${value}" checked`));
    assert.match(page.el("settingsDlg").innerHTML, value === "de" ? /Sprache/ : /Language/);
    assert.match(page.el("view").innerHTML, value === "de" ? /Wochenlimit/ : /Weekly limit/);
    const [, edit] = page.log.menus.at(-1);
    assert.equal(edit.label, value === "de" ? "Bearbeiten" : "Edit");
    assert.match(JSON.stringify(page.log.trays.at(-1)), value === "de" ? /Klick: .* ein- und ausblenden/ : /Click: show or hide/);
  }
});

test("a refused value keeps the dialog open, shows the error and the stored choice", async () => {
  const page = await runPage(liveData("en"), { configCode: 1 });
  await openSettings(page);
  await page.form.onchange({ target: { name: "language", value: "de" } });
  assert.equal(page.log.reloads, 0);
  assert.equal(page.el("settingsDlg").open, true);
  const dlg = page.el("settingsDlg").innerHTML;
  assert.match(dlg, /role="alert"[^>]*>[^<]*invalid value/);
  assert.match(dlg, /name="language" value="en" checked/);
});

test("a core that names no language gets a visible notice and a disabled switch", async () => {
  // Such a core names no language, so the page speaks the fallback of the core, English.
  for (const lang of ["de", "en"]) {
    const old = liveData(lang);
    delete old.language;
    delete old.language_setting;
    const page = await runPage(old);
    const dlg = await openSettings(page);
    assert.match(dlg, /core is too old/);
    assert.equal([...dlg.matchAll(/<input type="radio" name="language"[^>]*disabled/g)].length, 3);
    // The notice names what to run.
    assert.match(dlg, /install\.sh/);
  }
});

test("a core that names a language shows no notice and an enabled switch", async () => {
  const dlg = await openSettings(await runPage(liveData("en")));
  assert.doesNotMatch(dlg, /too old/);
  assert.doesNotMatch(dlg, /name="language"[^>]*disabled/);
});

test("a value outside the three choices starts no call", async () => {
  const page = await runPage(liveData("en"));
  await openSettings(page);
  const before = page.log.calls.length;
  await page.form.onchange({ target: { name: "language", value: "fr; rm" } });
  assert.equal(page.log.calls.length, before);
});

test("a failed read keeps the language of the last good answer", async () => {
  let fail = false;
  const data = liveData("de");
  const page = await runPage(() => { if (fail) throw new Error("boom"); return data; });
  fail = true;
  const btn = page.el("refreshBtn");
  await btn.onclick();
  await page.settle();
  assert.equal(page.documentElement.lang, "de");
  assert.match(page.el("view").innerHTML, /Stand von \d\d:\d\d, aktuelle Werte nicht lesbar: boom/);
});

test("guard and costs words follow the language, singular and plural", async () => {
  const one = { ...liveData("en"), guard_stats: { ...sample.guard_stats, window_days: 1, starts: 1, basis: "last_7_days" },
    costs: { ...sample.costs, window_days: 1, basis: "last_7_days" } };
  const shown = { stored: { "tokentempo.settings": JSON.stringify({ showCosts: true, showGuard: true }) } };
  const en = await runPage(one, shown);
  assert.match(en.el("view").innerHTML, /Guard: 1 subagent start in the last 24 hours/);
  assert.match(en.el("view").innerHTML, /Last 24 hours: <span class="num">312,000,000<\/span> weighted tokens/);
  const seven = { ...liveData("de"), guard_stats: { ...sample.guard_stats, window_days: 7, basis: "last_7_days" },
    costs: { ...sample.costs, window_days: 7, basis: "last_7_days" } };
  const de = await runPage(seven, shown);
  assert.match(de.el("view").innerHTML, /Bremse: 11 Subagent-Starts in den letzten 7 Tagen/);
  assert.match(de.el("view").innerHTML, /Letzte 7 Tage: <span class="num">312\.000\.000<\/span> gewichtete Tokens/);
  const week = await runPage(liveData("de"), shown);
  assert.match(week.el("view").innerHTML, /Bremse: 11 Subagent-Starts seit (Mo|Di|Mi|Do|Fr|Sa|So) \d\d:\d\d/);
  assert.match(week.el("view").innerHTML, /Seit (Mo|Di|Mi|Do|Fr|Sa|So) \d\d:\d\d: <span class="num">312\.000\.000<\/span> gewichtete Tokens/);
});

// Every key the page asks for with txt(...) is read from the source: a literal must exist in both languages, a
// template string (`status.${x}`) must match at least one key in both.
test("every key the page uses exists in German and English", () => {
  const source = readFileSync(new URL("index.html", here), "utf8");
  const used = [];
  for (let at = source.indexOf("txt("); at >= 0; at = source.indexOf("txt(", at + 4)) {
    let depth = 0, first = "", i = at + 3;
    for (; i < source.length; i++) {
      const c = source[i];
      if (c === "(") depth++;
      else if (c === ")" && --depth === 0) break;
      else if (c === "," && depth === 1) break;
    }
    first = source.slice(at + 4, i).replace(/[!=]==?\s*(["'`])[^"'`]*\1/g, "");
    for (const m of first.matchAll(/(["'`])((?:(?!\1).)*)\1/g)) if (/^[\w.${}]+$/.test(m[2])) used.push(m[2]);
  }
  assert.ok(used.length > 20, `found only ${used.length} keys`);
  for (const lang of ["de", "en"]) {
    for (const key of used) {
      const pattern = new RegExp("^" + key.replace(/\$\{[^}]*\}/g, "[\\w.]+").replace(/\./g, "\\.").replace(/\[\\w\\\.\]\+/g, "[\\w.]+") + "$");
      assert.ok(Object.keys(STRINGS[lang]).some(k => pattern.test(k)), `${lang} lacks ${key}`);
    }
  }
});

test("the checkboxes for costs and guard have texts in both languages", async () => {
  assert.equal(STRINGS.de["app.settings.show_costs"], "Kosten zeigen");
  assert.equal(STRINGS.de["app.settings.show_guard"], "Bremse zeigen");
  assert.equal(STRINGS.en["app.settings.show_costs"], "Show costs");
  assert.equal(STRINGS.en["app.settings.show_guard"], "Show guard");
  for (const [language, labels] of [["de", ["Kosten zeigen", "Bremse zeigen"]], ["en", ["Show costs", "Show guard"]]]) {
    const dlg = await openSettings(await runPage(liveData(language)));
    for (const label of labels) assert.ok(dlg.includes(label), `${language}: ${label}`);
  }
});

test("the period and cost notes have texts in both languages", () => {
  assert.equal(STRINGS.de["app.gs.period.since"], "seit {when}");
  assert.equal(STRINGS.en["app.gs.period.since"], "since {when}");
  assert.equal(STRINGS.de["app.cd.title.since"], "Seit {when}: {total} gewichtete Tokens");
  assert.equal(STRINGS.en["app.cd.title.since"], "Since {when}: {total} weighted tokens");
  assert.equal(STRINGS.de["app.cd.empty.since"], "Keine Kosten seit {when}.");
  assert.equal(STRINGS.en["app.cd.empty.since"], "No costs since {when}.");
  assert.equal(STRINGS.de["app.cd.note.weighted"], "Gewichtet: Cache-Lesen zählt 0,1, alles andere wie Tokens.");
  assert.equal(STRINGS.en["app.cd.note.weighted"], "Weighted: cache reads count 0.1, everything else counts as tokens.");
  assert.equal(STRINGS.de["app.cd.note.scope"], "Die Kosten zählen nur Claude Code, die Wochenprozente auch claude.ai und die Desktop-App. Die beiden Zahlen lassen sich deshalb nicht ineinander umrechnen.");
  assert.equal(STRINGS.en["app.cd.note.scope"], "The costs count only Claude Code, the weekly percentage also claude.ai and the desktop app. So the two numbers do not convert into each other.");
});

test("the week switch texts exist in both languages, with their placeholders", () => {
  const expected = {
    "app.week.group": ["Zeitraum", "Period"],
    "app.week.current": ["Diese Woche", "This week"],
    "app.week.previous": ["Vorwoche", "Last week"],
    "app.gs.period.previous": ["in der Vorwoche ({from} bis {until})", "last week ({from} to {until})"],
    "app.cd.title.previous": ["Vorwoche ({from} bis {until}): {total} gewichtete Tokens", "Last week ({from} to {until}): {total} weighted tokens"],
    "app.cd.empty.previous": ["Keine Kosten in der Vorwoche ({from} bis {until}).", "No costs last week ({from} to {until})."],
  };
  for (const [key, [de, en]] of Object.entries(expected)) {
    assert.equal(STRINGS.de[key], de, key);
    assert.equal(STRINGS.en[key], en, key);
  }
});

test("last week in both languages shows no placeholder or key left over", async () => {
  const shown = { stored: { "tokentempo.settings": JSON.stringify({ showCosts: true, showGuard: true }) } };
  for (const language of ["de", "en"]) {
    const p = await runPage(() => liveData(language), shown);
    p.el("weekPreviousBtn").onclick();
    await p.settle();
    const text = p.el("view").innerHTML.replace(/<[^>]*>/g, " ");
    assert.doesNotMatch(text, /\{[a-z]+\}/, language);
    assert.doesNotMatch(text, RAW_KEY, language);
    assert.doesNotMatch(text, /undefined|NaN|null/, language);
  }
});

test("the texts of the fold button and the rest row exist in both languages", () => {
  assert.equal(STRINGS.de["app.cd.show_more"], "Mehr zeigen ({n})");
  assert.equal(STRINGS.en["app.cd.show_more"], "Show more ({n})");
  assert.equal(STRINGS.de["app.cd.show_less"], "Weniger zeigen");
  assert.equal(STRINGS.en["app.cd.show_less"], "Show less");
  assert.equal(STRINGS.de["app.cd.rest"], "{n} weitere, zusammen {sum}");
  assert.equal(STRINGS.en["app.cd.rest"], "{n} more, together {sum}");
  assert.equal(STRINGS.de["app.cd.rest_count"], "{n} weitere");
  assert.equal(STRINGS.en["app.cd.rest_count"], "{n} more");
});
