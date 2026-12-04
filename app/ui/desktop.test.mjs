// Tests for the adapter desktop.js and for the parts of index.html that talk to it.
// The shell is faked: window.__TAURI__.core.invoke logs every call.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const here = new URL(".", import.meta.url);
const adapterSrc = readFileSync(new URL("desktop.js", here), "utf8");
const html = readFileSync(new URL("index.html", here), "utf8");

// Loads desktop.js into a fresh context; `handler` answers invoke(op, args).
function load(handler = async () => null, { withTauri = true } = {}) {
  const calls = [];
  const win = {};
  win.window = win;
  if (withTauri) {
    win.__TAURI__ = { core: { invoke: (op, args) => { calls.push(JSON.parse(JSON.stringify([op, args ?? null]))); return handler(op, args); } } };
  }
  vm.runInNewContext(adapterSrc, win);
  return { win, calls };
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
  ["tray.set", d => d.tray.set({ title: "x" }), false],
  ["app.dock.setBadge", d => d.app.dock.setBadge("↗"), undefined],
  ["app.dock.setIcon", d => d.app.dock.setIcon("data:image/png;base64,"), undefined],
  ["notification.show", d => d.notification.show({ body: "x" }), undefined],
  ["globalShortcut.register", d => d.globalShortcut.register("Alt+Shift+T", () => {}), undefined],
  ["Menu.setApplicationMenu", d => d.Menu.setApplicationMenu([]), undefined],
  ["permissions.state('menu-bar')", d => d.permissions.state("menu-bar"), "unavailable"],
  ["permissions.request", d => d.permissions.request(["menu-bar"]), null],
  ["permissions.manage", d => d.permissions.manage(), undefined],
  ["window.show", d => d.window.show(), undefined],
  ["window.hide", d => d.window.hide(), undefined],
  ["window.place", d => d.window.place({ anchor: "top_right", margin: 8 }), undefined],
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

test("index.html: loads desktop.js before its own script, timer stays", () => {
  const adapter = html.indexOf('<script src="desktop.js"></script>');
  const own = html.indexOf("(() => {");
  assert.ok(adapter > 0 && adapter < own);
  assert.ok(html.includes("setInterval(() => refresh(false), REFRESH_MS)"));
});

test("index.html: the four calls use argument lists", () => {
  for (const call of ['core(["json"])', 'core(["collect", "--force"])',
    'core(["config", "usage_probe", t.checked ? "on" : "off"])',
    'core(["config", "api_fallback", on ? "on" : "off"])']) {
    assert.ok(html.includes(call), `${call} missing`);
  }
  assert.ok(html.includes("desktop.coreInstalled()"));
  assert.ok(html.includes("!desktop.core"));
});

test("index.html: setup hint is the terminal command without a button", () => {
  assert.ok(html.includes("bash ~/Documents/tokentempo/install.sh --no-swiftbar"));
  assert.ok(!html.includes('id="installBtn"'));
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
