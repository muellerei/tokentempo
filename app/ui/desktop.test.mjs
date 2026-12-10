// Tests for the adapter desktop.js and for the parts of index.html that talk to it.
// The shell is faked: window.__TAURI__.core.invoke logs every call.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const here = new URL(".", import.meta.url);
const adapterSrc = readFileSync(new URL("desktop.js", here), "utf8");
const html = readFileSync(new URL("index.html", here), "utf8");
const texts = readFileSync(new URL("texts.js", here), "utf8");

// Loads desktop.js into a fresh context; `handler` answers invoke(op, args).
function load(handler = async () => null, { withTauri = true } = {}) {
  const calls = [];
  const win = {};
  win.window = win;
  // Minimal event target: emit(detail) stands for the shell's CustomEvent("desktop").
  const listeners = [];
  win.addEventListener = (type, fn) => { if (type === "desktop") listeners.push(fn); };
  const emit = detail => listeners.forEach(fn => fn({ detail }));
  if (withTauri) {
    win.__TAURI__ = { core: { invoke: (op, args) => { calls.push(JSON.parse(JSON.stringify([op, args ?? null]))); return handler(op, args); } } };
  }
  vm.runInNewContext(adapterSrc, win);
  return { win, calls, emit };
}

async function desktopOf(env) {
  return env.win.claude.use("desktop");
}

test("claude.use('desktop') hands out the adapter, other names get nothing", async () => {
  const env = load();
  const d = await desktopOf(env);
  assert.equal(typeof d.core, "function");
  assert.equal(await env.win.claude.use("other"), null);
});

test("without the shell there is no desktop object", async () => {
  const env = load(undefined, { withTauri: false });
  assert.equal(await desktopOf(env), null);
});

test("core(args) invokes the command 'core' and returns {code, stdout, stderr}", async () => {
  const env = load(async () => ({ code: 0, stdout: "{}", stderr: "" }));
  const d = await desktopOf(env);
  const r = await d.core(["collect", "--force"]);
  assert.deepEqual(r, { code: 0, stdout: "{}", stderr: "" });
  assert.deepEqual(env.calls, [["core", { args: ["collect", "--force"] }]]);
});

test("a rejected core call arrives as an error", async () => {
  const env = load(async () => { throw "call not allowed"; });
  const d = await desktopOf(env);
  await assert.rejects(d.core(["rm", "-rf"]), e => typeof e === "object" && e.message === "call not allowed");
});

test("coreInstalled() maps to the Rust name core_installed", async () => {
  const env = load(async () => true);
  const d = await desktopOf(env);
  assert.equal(await d.coreInstalled(), true);
  assert.deepEqual(env.calls, [["core_installed", null]]);
});

// Every stub resolves and never reaches the shell.
const stubs = [
  ["app.dock.setIcon", d => d.app.dock.setIcon("data:image/png;base64,"), undefined],
  ["permissions.request", d => d.permissions.request(["menu-bar"]), null],
];
for (const [name, call, expected] of stubs) {
  test(`stub ${name} resolves ${JSON.stringify(expected)} without invoke`, async () => {
    const env = load();
    const d = await desktopOf(env);
    const p = call(d);
    assert.ok(p instanceof Promise || typeof p.then === "function", "returns a promise");
    assert.deepEqual(await p, expected);
    assert.deepEqual(env.calls, []);
  });
}

test("app.dock.setBadge maps to dock_set_badge, empty text included", async () => {
  const env = load(async () => null);
  const d = await desktopOf(env);
  await d.app.dock.setBadge("↗ 42 %");
  await d.app.dock.setBadge("");
  assert.deepEqual(env.calls, [["dock_set_badge", { text: "↗ 42 %" }], ["dock_set_badge", { text: "" }]]);
});

test("notification.show sends only the body", async () => {
  const env = load(async () => null);
  const d = await desktopOf(env);
  await d.notification.show({ body: "■ Limit", title: "ignored" });
  assert.deepEqual(env.calls, [["notification_show", { body: "■ Limit" }]]);
});

test("permissions.manage maps to permission_manage", async () => {
  const env = load(async () => null);
  const d = await desktopOf(env);
  await d.permissions.manage();
  assert.deepEqual(env.calls, [["permission_manage", null]]);
});

test("globalShortcut.register invokes the shell and the shortcut event runs the handler", async () => {
  const env = load(async () => null);
  const d = await desktopOf(env);
  let n = 0;
  await d.globalShortcut.register("Alt+Shift+T", () => { n++; });
  assert.deepEqual(env.calls, [["shortcut_register", { accelerator: "Alt+Shift+T" }]]);
  env.emit({ type: "shortcut", accelerator: "Alt+Shift+T" });
  env.emit({ type: "shortcut", accelerator: "Alt+Shift+Y" });
  assert.equal(n, 1);
});

test("a rejected shortcut registration does not keep the handler", async () => {
  const env = load(async () => { throw "shortcut not allowed"; });
  const d = await desktopOf(env);
  let n = 0;
  await assert.rejects(d.globalShortcut.register("Alt+Shift+Y", () => { n++; }), /not allowed/);
  env.emit({ type: "shortcut", accelerator: "Alt+Shift+Y" });
  assert.equal(n, 0);
});

test("Menu.setApplicationMenu sends the menu without click functions; app-menu events call the click at that index", async () => {
  const env = load(async () => null);
  const d = await desktopOf(env);
  const hits = [];
  await d.Menu.setApplicationMenu([
    { label: "TokenTempo", submenu: [
      { label: "Einstellungen …", click: () => hits.push("settings") },
      { type: "separator" },
      { label: "Jetzt aktualisieren", click: () => hits.push("refresh") },
    ] },
    { role: "editMenu" },
  ]);
  assert.deepEqual(env.calls, [["app_menu_set", { items: [
    { label: "TokenTempo", submenu: [
      { label: "Einstellungen …" }, { type: "separator" }, { label: "Jetzt aktualisieren" },
    ] },
    { role: "editMenu" },
  ] }]]);
  env.emit({ type: "app-menu", index: 2 });
  env.emit({ type: "app-menu", index: 0 });
  env.emit({ type: "app-menu", index: 1 });
  env.emit({ type: "menu", index: 0 });
  assert.deepEqual(hits, ["refresh", "settings"]);
});

test("Menu.setApplicationMenu passes the titles of the edit and window menu on", async () => {
  const env = load(async () => null);
  const d = await desktopOf(env);
  await d.Menu.setApplicationMenu([
    { label: "TokenTempo", submenu: [{ label: "A" }] },
    { role: "editMenu", label: "Edit" },
    { role: "windowMenu", label: "Window", closeLabel: "Close window" },
  ]);
  assert.deepEqual(env.calls[0][1].items.slice(1), [
    { role: "editMenu", label: "Edit" },
    { role: "windowMenu", label: "Window", closeLabel: "Close window" },
  ]);
});

test("Menu.setApplicationMenu passes the names of the predefined entries on", async () => {
  const env = load(async () => null);
  const d = await desktopOf(env);
  await d.Menu.setApplicationMenu([
    { label: "TokenTempo", labels: { hide: "H", quit: "Q" }, submenu: [{ label: "A" }] },
    { role: "editMenu", label: "E", labels: { undo: "u" } },
  ]);
  const items = env.calls[0][1].items;
  assert.deepEqual(items[0].labels, { hide: "H", quit: "Q" });
  assert.deepEqual(items[1].labels, { undo: "u" });
});

test("a rejected Menu.setApplicationMenu keeps the old click targets", async () => {
  let fail = false;
  const env = load(async () => { if (fail) throw "bad"; return null; });
  const d = await desktopOf(env);
  const hits = [];
  await d.Menu.setApplicationMenu([{ label: "A", submenu: [{ label: "x", click: () => hits.push("old") }] }]);
  fail = true;
  await assert.rejects(d.Menu.setApplicationMenu([{ label: "A", submenu: [{ label: "x", click: () => hits.push("new") }] }]), /bad/);
  env.emit({ type: "app-menu", index: 0 });
  assert.deepEqual(hits, ["old"]);
});

test("tray.set sends icon, title, toolTip and a menu without click functions; returns the shell's answer", async () => {
  const env = load(async () => true);
  const d = await desktopOf(env);
  const ok = await d.tray.set({
    icon: "data:image/png;base64,AA==", title: "↗ 42 %", toolTip: "tip",
    menu: [
      { label: "Status", enabled: false },
      { type: "separator" },
      { label: "Details öffnen", click: () => {} },
    ],
  });
  assert.equal(ok, true);
  assert.deepEqual(env.calls, [["tray_set", { options: {
    icon: "data:image/png;base64,AA==", title: "↗ 42 %", toolTip: "tip",
    menu: [{ label: "Status", enabled: false }, { type: "separator" }, { label: "Details öffnen" }],
  } }]]);
});

test("tray.set without menu is the click mode: no menu key is sent", async () => {
  const env = load(async () => true);
  const d = await desktopOf(env);
  await d.tray.set({ title: "x", click: () => {} });
  assert.ok(!("menu" in env.calls[0][1].options));
});

test("a menu event calls the click at that index, separators and disabled entries count", async () => {
  const env = load(async () => true);
  const d = await desktopOf(env);
  const hits = [];
  await d.tray.set({ title: "t", menu: [
    { label: "Status", enabled: false },
    { type: "separator" },
    { label: "Details", click: () => hits.push("details") },
    { label: "Refresh", click: async () => hits.push("refresh") },
    { type: "separator" },
    { label: "Settings", click: () => hits.push("settings") },
  ] });
  env.emit({ type: "menu", index: 3 });
  env.emit({ type: "menu", index: 5 });
  env.emit({ type: "menu", index: 0 });
  env.emit({ type: "menu", index: 99 });
  assert.deepEqual(hits, ["refresh", "settings"]);
});

test("a menu event uses the menu of the last tray.set", async () => {
  const env = load(async () => true);
  const d = await desktopOf(env);
  const hits = [];
  await d.tray.set({ menu: [{ label: "A", click: () => hits.push("old") }] });
  await d.tray.set({ menu: [{ label: "B", click: () => hits.push("new") }] });
  env.emit({ type: "menu", index: 0 });
  assert.deepEqual(hits, ["new"]);
});

test("a rejected tray.set keeps the old click targets", async () => {
  let fail = false;
  const env = load(async () => { if (fail) throw "boom"; return true; });
  const d = await desktopOf(env);
  const hits = [];
  await d.tray.set({ menu: [{ label: "A", click: () => hits.push("old") }] });
  fail = true;
  await assert.rejects(d.tray.set({ menu: [{ label: "B", click: () => hits.push("new") }] }), /boom/);
  env.emit({ type: "menu", index: 0 });
  assert.deepEqual(hits, ["old"]);
});

test("a tray click event calls the click of the click mode, and only then", async () => {
  const env = load(async () => true);
  const d = await desktopOf(env);
  let n = 0;
  await d.tray.set({ title: "t", click: () => { n++; } });
  env.emit({ type: "tray-click" });
  env.emit({ type: "tray-click" });
  assert.equal(n, 2);
  await d.tray.set({ title: "t", menu: [{ label: "A", click: () => { n += 10; } }] });
  env.emit({ type: "tray-click" });
  assert.equal(n, 2);
});

test("a throwing or rejecting click does not break later events", async () => {
  const env = load(async () => true);
  const d = await desktopOf(env);
  const hits = [];
  await d.tray.set({ menu: [
    { label: "A", click: () => { throw new Error("x"); } },
    { label: "B", click: async () => { throw new Error("y"); } },
    { label: "C", click: () => hits.push("c") },
  ] });
  env.emit({ type: "menu", index: 0 });
  env.emit({ type: "menu", index: 1 });
  env.emit({ type: "menu", index: 2 });
  await new Promise(r => setImmediate(r));
  assert.deepEqual(hits, ["c"]);
});

test("unknown shell events are ignored", async () => {
  const env = load(async () => true);
  await desktopOf(env);
  env.emit({ type: "something" });
  env.emit(undefined);
});

test("window.show, hide and place map to the commands window_show, window_hide, window_place", async () => {
  const env = load(async () => null);
  const d = await desktopOf(env);
  await d.window.show();
  await d.window.hide();
  await d.window.place({ anchor: "top_right", margin: 8 });
  await d.window.place();
  assert.deepEqual(env.calls, [
    ["window_show", null],
    ["window_hide", null],
    ["window_place", { anchor: "top_right", margin: 8 }],
    ["window_place", { anchor: "top_right", margin: 0 }],
  ]);
});

test("permissions.state asks the shell by name: menu-bar granted", async () => {
  const env = load(async (op, args) => (op === "permission_state" && args.name === "menu-bar" ? "granted" : "unavailable"));
  const d = await desktopOf(env);
  assert.equal(await d.permissions.state("menu-bar"), "granted");
  assert.equal(await d.permissions.state("notifications"), "unavailable");
  assert.deepEqual(env.calls, [["permission_state", { name: "menu-bar" }], ["permission_state", { name: "notifications" }]]);
});

test("only desktop.js knows window.__TAURI__", () => {
  assert.ok(!html.includes("__TAURI__"));
  assert.ok(adapterSrc.includes("__TAURI__"));
});

// ---- index.html

test("index.html: artifact head, installer and access flow are gone", () => {
  for (const gone of ["claude-artifacts-manifest", "claude:viewport-fit-sides", "BIN_SHELL", "INSTALLER",
    "runInstaller", "requestAccess", "grantBtn", "full-access", "setOptions", "childProcess", "desktop.fs",
    "install.state", "install.request"]) {
    assert.ok(!html.includes(gone), `${gone} still in index.html`);
  }
});

test("index.html: loads desktop.js before its own script, the shell keeps the beat", () => {
  const adapter = html.indexOf('<script src="desktop.js"></script>');
  const own = html.indexOf("(() => {");
  assert.ok(adapter > 0 && adapter < own);
  assert.ok(!html.includes("setInterval"), "the JS timer is gone");
  assert.ok(!html.includes("REFRESH_MS"));
});

test("index.html: start() listens for the desktop event and refreshes only on the tick type", () => {
  const fn = html.match(/function onShellEvent\(ev\) \{[\s\S]*?\n  \}\n/);
  assert.ok(fn, "onShellEvent not found in index.html");
  assert.ok(html.includes('window.addEventListener("desktop", onShellEvent)'));
  const calls = [];
  const onShellEvent = vm.runInNewContext(`(() => { ${fn[0]}; return onShellEvent; })()`, { refresh: f => calls.push(f) });
  onShellEvent({ detail: { type: "tick" } });
  onShellEvent({ detail: { type: "menu", index: 0 } });
  onShellEvent({ detail: { type: "shortcut" } });
  onShellEvent({});
  onShellEvent(undefined);
  assert.deepEqual(calls, [false]);
});

test("index.html: the calls use argument lists", () => {
  for (const call of ['core(withCosts ? ["json"] : ["json", "--no-costs"])', 'core(["collect", "--force"])',
    'core(["config", "api_fallback", on ? "on" : "off"])']) {
    assert.ok(html.includes(call), `${call} missing`);
  }
  assert.ok(html.includes("desktop.coreInstalled()"));
  assert.ok(html.includes("!desktop.core"));
});

test("index.html: the removed /usage probe has no call, checkbox or source label", () => {
  assert.ok(!/usage_probe|usage-probe|probeNote/.test(html));
});

test("index.html: setup hint is the terminal command without a button", () => {
  assert.ok(html.includes("./install.sh --no-swiftbar"));
  assert.ok(html.includes("<pre>./install.sh --no-swiftbar</pre>"), "the command runs in the cloned folder, without a path");
  assert.ok(html.includes("docs/installation.md"), "points to the installation doc");
  assert.ok(!html.includes('id="installBtn"'));
});

test("index.html: togglePopover places the window before it shows it", () => {
  const fn = html.match(/async function togglePopover\(\) \{[\s\S]*?\n  \}\n/);
  assert.ok(fn, "togglePopover not found");
  const place = fn[0].indexOf("window.place(");
  const show = fn[0].indexOf("window.show(");
  assert.ok(place > 0 && show > place, "place must come before show");
});

test("index.html: drag strip is a Tauri drag region", () => {
  assert.match(html, /<div class="drag" data-tauri-drag-region/);
});

// Pulls the real core() out of index.html and runs it against a fake desktop.
function indexCore(desktopFake) {
  const m = html.match(/async function core\(args\) \{[\s\S]*?\n  \}\n/);
  assert.ok(m, "core() not found in index.html");
  return vm.runInNewContext(`(() => { const desktop = D; ${m[0]}; return core; })()`, { D: desktopFake });
}

test("index.html core(): returns stdout on code 0", async () => {
  const core = indexCore({ core: async () => ({ code: 0, stdout: "out", stderr: "" }) });
  assert.equal(await core(["json"]), "out");
});

test("index.html core(): throws stderr, else stdout, else exit code on code != 0", async () => {
  await assert.rejects(indexCore({ core: async () => ({ code: 2, stdout: "o", stderr: " boom " }) })(["json"]), /^Error: boom$/);
  await assert.rejects(indexCore({ core: async () => ({ code: 2, stdout: "only out", stderr: "" }) })(["json"]), /only out/);
  await assert.rejects(indexCore({ core: async () => ({ code: 3, stdout: "", stderr: "" }) })(["json"]), /exit 3/);
});

test("index.html core(): a rejection of the shell propagates", async () => {
  const core = indexCore({ core: async () => { throw new Error("call not allowed"); } });
  await assert.rejects(core(["x"]), /call not allowed/);
});

test("autostart.get() and set(on) ask the shell, nothing is kept in the adapter", async () => {
  const env = load(async op => (op === "autostart_get" ? true : false));
  const d = await desktopOf(env);
  assert.equal(await d.autostart.get(), true);
  assert.equal(await d.autostart.set(false), false);
  assert.deepEqual(env.calls, [["autostart_get", null], ["autostart_set", { on: false }]]);
});

test("index.html: the login setting shows the system state and changes it", () => {
  assert.ok(texts.includes('"app.settings.autostart": "Bei Anmeldung starten"'));
  assert.ok(texts.includes('"app.settings.autostart": "Launch at login"'));
  assert.ok(html.includes("app.settings.autostart"));
  assert.ok(html.includes("desktop.autostart.get()"));
  assert.ok(html.includes("desktop.autostart.set("));
  assert.ok(!/localStorage[^\n]*autostart|autostart[^\n]*localStorage/i.test(html), "state must not come from localStorage");
});
