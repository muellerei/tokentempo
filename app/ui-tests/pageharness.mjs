// Runs the real page (texts.js, weektext.js and the script of index.html) in a bare vm context with a
// small fake of the document and of the shell's `desktop` object. Tests read what the page wrote
// (`innerHTML` of the elements) and what it asked of the shell. Not a test file itself.
import { readFileSync } from "node:fs";
import vm from "node:vm";

const here = new URL("../ui/", import.meta.url);
const read = name => readFileSync(new URL(name, here), "utf8");
export const html = read("index.html");
const sampleText = html.match(/id="sample-data">(.*?)<\/script>/s)[1];
export const sample = JSON.parse(sampleText);
const pageScript = html.match(/<script>\s*\n(\(\(\) => \{[\s\S]*?)<\/script>/)[1];

const settle = async () => { for (let i = 0; i < 30; i++) await new Promise(r => setImmediate(r)); };

function element(id, log) {
  const el = {
    id, innerHTML: "", textContent: "", hidden: false, open: false, title: "", className: "", children: [],
    onclick: null, onchange: null, style: {},
    replaceChildren(...nodes) { el.children = nodes; }, querySelector: () => null, querySelectorAll: () => [], setAttribute() {}, appendChild() {}, addEventListener() {},
    showModal() { el.open = true; }, close() { el.open = false; },
    focus() { if (log) log.focused = id; },
  };
  return el;
}

// The page's clock stands still, so that two pages a test compares never differ by a minute that passed in
// between. A test that needs time to pass replaces `page.ctx.Date`.
const STARTED = Date.now();
class StillClock extends Date {
  constructor(...args) { super(...(args.length ? args : [STARTED])); }
  static now() { return STARTED; }
}

const noop = () => {};
const canvas = () => ({
  width: 0, height: 0, toDataURL: () => "data:image/png;base64,",
  getContext: () => new Proxy(noop, { get: () => noop, set: () => true }),
});

// `data` is what `tokentempo json` prints (or a function returning it); `options.installed`
// false plays a Mac without the core; `options.trayAccepts` is what tray.set answers (default true); `options.stored` is the localStorage content;
// The writes of the page are in `log.stored`, so a second run with it plays a restart;
// `options.appVersion` and `options.appVersionFails` play the version the app reports about itself;
// `options.hold` (args => promise) delays the answer of a `json` call for as long as the test likes;
// `options.notifyState` (value or function) is what macOS says about notifications (default "allowed"),
// `options.notifyStateFails` and `options.notifyFails` play a shell that cannot read it or cannot send.
export async function runPage(data, options = {}) {
  const log = { calls: [], order: [], windowCalls: [], trays: [], notifications: [], menus: [], badges: [], reloads: 0, warnings: [], stored: { ...(options.stored ?? {}) } };
  const elements = {};
  const form = element("form");
  const get = id => (elements[id] ??= element(id, log));
  get("sample-data").textContent = sampleText;
  get("settingsDlg").querySelector = sel => (sel === "form" ? form : null);
  const documentElement = { lang: "" };
  const listeners = { window: {}, document: {} };
  const listen = target => (type, fn) => { (listeners[target][type] ??= []).push(fn); };
  const desktop = {
    core: async args => {
      log.calls.push(args);
      log.order.push("core");
      if (options.coreFails) throw new Error("call not allowed");
      if (args[0] === "config" && options.onConfig) options.onConfig(args);
      if (args[0] === "json") {
        const d = structuredClone(typeof data === "function" ? data() : data);
        if (args.includes("--no-costs")) { d.costs = null; d.costs_previous = null; } // what the core prints with the option
        // The answer holds the data as of the call; `options.hold` decides when it arrives. A result object
        // it resolves to replaces the answer, a rejection plays a failing shell.
        const instead = await options.hold?.(args);
        return instead ?? { code: 0, stdout: JSON.stringify(d), stderr: "" };
      }
      return { code: options.configCode ?? 0, stdout: "", stderr: options.configCode ? "invalid value" : "" };
    },
    coreInstalled: async () => { log.order.push("coreInstalled"); return options.installed !== false; },
    tray: { set: async o => { log.order.push("tray"); log.trays.push(o); return options.trayAccepts ? options.trayAccepts() : true; } },
    // `options.restoreFails` and `options.showFailsOnce` play a shell that refuses the first restore or show.
    window: {
      show: async () => {
        log.order.push("show");
        if (options.showFailsOnce && log.order.filter(x => x === "show").length === 1) throw new Error("no window");
      },
      hide: async () => {},
      // The arguments are logged: restore takes none, the shell knows nothing of the settings.
      restore: async (...args) => {
        log.order.push("restore");
        log.windowCalls.push(args);
        if (options.restoreFails) throw new Error("no size");
      },
    },
    app: {
      dock: { setBadge: async t => { log.badges.push(t); } },
      // `options.appVersion` is what the app says about itself (default 0.2.0); `appVersionFails` plays a shell that cannot tell.
      version: async () => { if (options.appVersionFails) throw new Error("no version"); return options.appVersion ?? "0.2.0"; },
    },
    autostart: { get: async () => true, set: async on => on },
    notification: {
      show: async n => {
        log.notifications.push(n);
        if (options.notifyFails) throw new Error("no answer from macOS");
      },
      state: async () => {
        if (options.notifyStateFails) throw new Error("no state");
        const s = options.notifyState ?? "allowed";
        return typeof s === "function" ? s() : s;
      },
    },
    globalShortcut: { register: async () => {} },
    Menu: { setApplicationMenu: async m => { log.menus.push(m); } },
  };
  const ctx = {
    document: {
      getElementById: get, createElement: tag => (tag === "canvas" ? canvas() : element(tag)),
      addEventListener: listen("document"), visibilityState: "visible", hasFocus: () => true, documentElement,
    },
    localStorage: { getItem: key => log.stored[key] ?? null, setItem: (key, value) => { log.stored[key] = String(value); } },
    location: { reload: () => { log.reloads += 1; } },
    console: { warn: (...a) => log.warnings.push(a), log: noop },
    setTimeout, Date: StillClock, Math, JSON, Promise, Number, String, Object, Array, Error, isFinite,
    window: null,
  };
  ctx.window = ctx;
  ctx.addEventListener = listen("window");
  ctx.claude = { use: async name => (name === "desktop" && !options.browser ? desktop : null) };
  vm.createContext(ctx);
  vm.runInContext(read("texts.js"), ctx);
  vm.runInContext(read("weektext.js"), ctx);
  vm.runInContext(pageScript, ctx);
  await settle();
  // Plays what the shell does: the window becomes visible or hidden, or a tick arrives.
  const fire = (target, type, event = {}) => (listeners[target][type] || []).forEach(fn => fn(event));
  const setVisibility = state => { ctx.document.visibilityState = state; fire("document", "visibilitychange"); };
  const tick = () => fire("window", "desktop", { detail: { type: "tick" } });
  return { ctx, log, form, documentElement, el: get, settle, desktop, setVisibility, tick };
}

// Opens the settings the way the app menu does.
export async function openSettings(page) {
  const entries = page.log.menus.at(-1)[0].submenu;
  await entries[0].click();
  await page.settle();
  return page.el("settingsDlg").innerHTML;
}

export function liveData(language, extra = {}) {
  return { ...structuredClone(sample), language, language_setting: language, ...extra };
}
