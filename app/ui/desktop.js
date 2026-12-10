// Adapter: builds the `desktop` object that index.html uses from the abilities of the shell.
// This is the only file that knows window.__TAURI__. Events of the shell arrive as
// CustomEvent("desktop") on window: a menu click carries the index, a plain tray click
// has no payload; the adapter maps them to the `click` functions the UI handed over. The
// refresh clock ("tick") is handled by the UI itself.
(() => {
  "use strict";

  // Tauri rejects with a plain string; the UI expects Error objects with a message.
  async function call(op, args) {
    try {
      return await window.__TAURI__.core.invoke(op, args);
    } catch (e) {
      throw e instanceof Error ? e : new Error(String(e));
    }
  }

  // Stubs for what the shell cannot do yet: a resolved promise, no call to the shell.
  const stub = value => async () => value;

  // What the UI last gave to tray.set. Functions cannot cross to the shell, so the shell
  // gets the menu without them and answers with the position of the clicked entry.
  const tray = { clicks: [], click: null };
  // Same for the application menu (clicks by position in the submenu) and the shortcuts.
  const appMenu = { clicks: [] };
  const shortcuts = new Map();

  function run(fn) {
    try { Promise.resolve(fn && fn()).catch(() => {}); } catch (_) { /* a failing click must not break the adapter */ }
  }

  window.addEventListener("desktop", ev => {
    const d = ev && ev.detail;
    if (!d) return;
    if (d.type === "menu") run(tray.clicks[d.index]);
    else if (d.type === "tray-click") run(tray.click);
    else if (d.type === "app-menu") run(appMenu.clicks[d.index]);
    else if (d.type === "shortcut") run(shortcuts.get(d.accelerator));
  });

  async function traySet({ icon, title, toolTip, menu, click } = {}) {
    const options = { icon, title, toolTip };
    if (Array.isArray(menu)) {
      options.menu = menu.map(({ label, enabled, type }) => ({ label, enabled, type }));
    }
    const ok = await call("tray_set", { options });
    // Replace the old targets only after the shell took the new item.
    tray.clicks = Array.isArray(menu) ? menu.map(m => m.click) : [];
    tray.click = Array.isArray(menu) ? null : click || null;
    return ok;
  }

  async function setApplicationMenu(menu) {
    const entry = ({ label, enabled, type }) => ({ label, enabled, type });
    const items = (Array.isArray(menu) ? menu : []).map(m =>
      Array.isArray(m.submenu) ? { label: m.label, labels: m.labels, submenu: m.submenu.map(entry) }
        : { role: m.role, label: m.label, labels: m.labels, closeLabel: m.closeLabel });
    const ok = await call("app_menu_set", { items });
    const sub = (Array.isArray(menu) ? menu : []).find(m => Array.isArray(m.submenu));
    appMenu.clicks = sub ? sub.submenu.map(m => m.click) : [];
    return ok;
  }

  async function registerShortcut(accelerator, fn) {
    await call("shortcut_register", { accelerator });
    shortcuts.set(accelerator, fn);
  }

  function build() {
    return {
      core: args => call("core", { args }),
      // Tauri commands go by their Rust name.
      coreInstalled: () => call("core_installed"),
      tray: { set: traySet },
      window: {
        show: () => call("window_show"),
        hide: () => call("window_hide"),
        place: ({ anchor = "top_right", margin = 0 } = {}) => call("window_place", { anchor, margin }),
      },
      // setIcon is ignored: the Dock icon comes from the bundle.
      app: { dock: { setBadge: text => call("dock_set_badge", { text }), setIcon: stub() } },
      autostart: { get: () => call("autostart_get"), set: on => call("autostart_set", { on }) },
      notification: { show: ({ body }) => call("notification_show", { body }) },
      globalShortcut: { register: registerShortcut },
      Menu: { setApplicationMenu },
      permissions: {
        state: name => call("permission_state", { name }),
        request: stub(null),
        manage: () => call("permission_manage"),
      },
    };
  }

  window.claude = {
    // Without the shell (plain browser) there is no desktop object; the UI stays on sample data.
    use: async name => (name === "desktop" && window.__TAURI__ ? build() : null),
  };
})();
