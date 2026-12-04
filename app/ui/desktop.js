// Adapter: builds the `desktop` object that index.html uses from the abilities of the shell.
// This is the only file that knows window.__TAURI__. Events of the shell arrive as
// CustomEvent("desktop") on window and need no code here.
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

  function build() {
    return {
      core: args => call("core", { args }),
      // Tauri commands go by their Rust name.
      coreInstalled: () => call("core_installed"),
      tray: { set: stub(false) },
      window: { show: stub(), hide: stub(), place: stub() },
      app: { dock: { setBadge: stub(), setIcon: stub() } },
      notification: { show: stub() },
      globalShortcut: { register: stub() },
      Menu: { setApplicationMenu: stub() },
      permissions: { state: stub("unavailable"), request: stub(null), manage: stub() },
    };
  }

  window.claude = {
    // Without the shell (plain browser) there is no desktop object; the UI stays on sample data.
    use: async name => (name === "desktop" && window.__TAURI__ ? build() : null),
  };
})();
