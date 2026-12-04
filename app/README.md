# TokenTempo Mac-App

Tauri-Hülle um `ui/index.html`. Der Kern (`tokentempo`) bleibt getrennt installiert.

## Bauen und starten

    app/build.sh

Baut die App, beendet eine laufende Instanz und kopiert sie nach `~/Applications/TokenTempo.app`.
Bei einem Fehler bricht das Skript ab, die installierte App bleibt unverändert. Danach per Doppelklick
oder `open ~/Applications/TokenTempo.app` starten.

## Aufbau

- `ui/`: Oberfläche ohne Bundler (`index.html`), von der Hülle als `frontendDist` geladen
- `src-tauri/src/core.rs`: feste Liste der Kern-Aufrufe, ohne Shell, mit Zeitlimit und Prozessgruppe (ohne Tauri, testbar)
- `src-tauri/src/commands.rs`: dünne Tauri-Befehle (`core`, `core_installed`), `lib.rs` baut die App
- `src-tauri/tests/core_cli.rs`: Kern-Aufruf gegen ein Test-Programm; Lauf mit `cargo test` in `src-tauri`
- Fenster 480 × 820 ohne Rahmen; `⌘W` verbirgt, Dock-Klick holt es zurück, `⌘Q` beendet

## Hinweise

- Nur eine Oberfläche gleichzeitig: Das Claude-Artefakt und diese App nicht nebeneinander laufen lassen.
- Testen nur mit der App aus `~/Applications`, nie aus `/private/tmp`: Dort lehnt macOS Mitteilungen ohne Nachfrage ab.
- Fehlt das Dock-Abzeichen, in den Mitteilungseinstellungen von macOS für TokenTempo „App-Symbol mit Kennzeichen“ einschalten.
