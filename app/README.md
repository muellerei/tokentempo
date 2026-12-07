# TokenTempo Mac-App

Tauri-Hülle (Tauri 2.13.0) um `ui/index.html`. Der Kern (`tokentempo`) bleibt getrennt installiert; die App ruft ihn nur
über die Kommandozeile auf (Vertrag: `docs/cli.md`). Sie ist die Oberfläche von TokenTempo und löst das frühere
Claude-Artefakt ab.

## Voraussetzungen

- macOS 13 oder neuer (das Login-Item braucht `SMAppService`).
- Der Kern ist installiert (`install.sh`, siehe `docs/installation.md`). Ohne ihn zeigt die App Beispieldaten und den Befehl dafür.
- Rust (`cargo`, `rustc`) und die Tauri-Kommandozeile: `cargo install tauri-cli`. Versionen: `cargo tauri --version`,
  Bibliotheken in `src-tauri/Cargo.lock`.

## Bauen und starten

    app/build.sh

Baut die App, beendet eine laufende Instanz und kopiert sie nach `~/Applications/TokenTempo.app`.
Bei einem Fehler bricht das Skript ab, die installierte App bleibt unverändert. Danach per Doppelklick
oder `open ~/Applications/TokenTempo.app` starten. Eine Änderung an `ui/index.html` wirkt nach erneutem `app/build.sh`.

Der Bau signiert die App ad hoc mit der Bundle-ID als Kennung (`signingIdentity: "-"` in `tauri.conf.json`).
Ohne das trägt jede Binärdatei eine neue Kennung aus ihrem Hash, und das Login-Item hinge nach dem nächsten Bau an
einer veralteten Kennung.

Tests:

    cd app/src-tauri && cargo test      # Liste der Kern-Aufrufe, Zeitlimit, Prozessgruppe, Rechte
    cd app/ui && node --test            # Adapter desktop.js gegen eine nachgebaute Hülle, Satz aus wochentext.js

## Aufbau

- `ui/index.html`: Oberfläche ohne Bundler, von der Hülle als `frontendDist` geladen
- `ui/desktop.js`: Adapter, baut das Objekt `desktop` aus den Fähigkeiten der Hülle (einzige Datei, die `window.__TAURI__` kennt); Test: `ui/desktop.test.mjs`
- `ui/wochentext.js`: Satz unter dem Wochenbalken als reine Funktion, wortgleich mit dem Kern; Test: `ui/wochentext.test.mjs`
- `src-tauri/src/core.rs`: feste Liste der Kern-Aufrufe, ohne Shell, mit Zeitlimit und Prozessgruppe (ohne Tauri, testbar)
- `src-tauri/src/commands.rs`: dünne Tauri-Befehle; `lib.rs` baut die App (Plugins, Menü, Takt, erster Start)
- `src-tauri/src/tray.rs`, `window.rs`, `layout.rs`: Menüleisten-Eintrag und Fenster unter dem Symbol; `system.rs`: Dock-Abzeichen, Mitteilung, Kürzel `⌥⇧T`; `appmenu.rs`: App-Menü
- `src-tauri/src/ticker.rs`: Aktualisierung alle 3 Minuten, auch bei verborgenem Fenster; `autostart.rs`: Login-Item über `SMAppService` (Regel für den ersten Start, Umzug der alten Plist, Schalter `--unregister-login-item`)
- `src-tauri/tests/`: Kern-Aufruf gegen ein Test-Programm (`core_cli.rs`) und Rechte der App (`capabilities.rs`)
- Plugins: `notification`, `global-shortcut`, `single-instance` (Login-Item direkt über `objc2-service-management`); Rechte in `src-tauri/capabilities/default.json`
- Fenster 480 × 820 ohne Rahmen; `⌘W` verbirgt, Dock-Klick holt es zurück, `⌘Q` beendet; ein zweiter Start holt das Fenster der laufenden App nach vorn
- Login-Item: beim ersten Start an (System-Login-Item „TokenTempo“); `uninstall.sh` meldet es über die App ab, mit `--purge` auch die App

## Hinweise

- Nur eine Oberfläche gleichzeitig: Das frühere Claude-Artefakt und diese App nicht nebeneinander laufen lassen
  (doppelte Menüleisten-Einträge, Mitteilungen und Abfragen). Wer es noch installiert hat, deinstalliert es.
- Testen nur mit der App aus `~/Applications`, nie aus `/private/tmp`: Dort lehnt macOS Mitteilungen ohne Nachfrage ab.
- Fehlt das Dock-Abzeichen, in den Mitteilungseinstellungen von macOS für TokenTempo „App-Symbol mit Kennzeichen“ einschalten.
- Eine andere Datenkopie probeweise: App mit `⌘Q` beenden, dann `open --env TOKENTEMPO_HOME=<Ordner> ~/Applications/TokenTempo.app`.
