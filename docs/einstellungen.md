# Einstellungen

## In der App (Zahnrad ⚙︎ rechts neben „Wochenlimit“, `⌘,`, Menü „TokenTempo“ oder Menüleisten-Menü)

| Einstellung | Werte | Standard |
|---|---|---|
| Menüleiste: Symbol | an/aus | an |
| Menüleiste: Richtungspfeil, Verbrauch, Prognose, 5-Stunden-Wert | je an/aus | an |
| Werte in der Menüleiste | immer / nur bei Handlungsbedarf | immer |
| Klick auf den Menüleisten-Eintrag | Fenster ein- und ausblenden / Menü öffnen | Fenster |
| Fenster ausblenden bei Klick daneben oder Esc | an/aus | an |
| Abzeichen am Dock-Symbol | aus / nur bei Handlungsbedarf / nur Pfeil / Pfeil und Prozent | nur Pfeil |
| Bei Anmeldung starten | an/aus | an (beim ersten Start) |
| Claude Code `/usage` abfragen | an/aus | an |
| Inoffizieller Usage-Endpunkt | an/aus | aus |

Darstellungsoptionen speichert die App im eigenen Speicher der Oberfläche (WebKit-`localStorage` der App, nicht im Datenordner des Kerns; ein früheres Claude-Artefakt hatte einen anderen Speicher, seine Einstellungen gelten nicht). „Bei Anmeldung starten“ zeigt und ändert das Login-Item des Systems und steht nicht im Speicher der App. Die Datenquellen-Schalter gehen an den Kern (`config.json`).

Außerdem zeigt der Dialog: Zustand des Menüleisten-Eintrags, eine Vorschau des Titels (sie ändert sich mit jedem Häkchen sofort), letzten `/usage`-Lauf oder -Fehler, App-Version.

## Im Kern (`tokentempo config KEY VALUE`)

Datei: `~/Library/Application Support/tokentempo/config.json`

| Schlüssel | Bedeutung | Standard |
|---|---|---|
| `usage_probe` | Ausweichweg `/usage` | `true` |
| `probe_min_minutes` | Mindestabstand zwischen `/usage`-Läufen | `60` |
| `api_fallback` | inoffizieller Usage-Endpunkt | `false` |
| `api_crosscheck` | mit `api_fallback`: alle 15 min abgleichen, auch bei frischer Statusline (entfällt bei frischem Cache) | `true` |
| `shared_caches` | Cache-Dateien anderer Statusline-Skripte, die nur gelesen werden | `["/tmp/claude-usage-cache.json"]` |
| `stale_after_minutes` | ab wann Statusline-Daten als veraltet gelten | `30` |
| `idle_pause_minutes` | keine Abfragen, wenn der Mac so lange unbenutzt ist | `30` |
| `poll_base_minutes` / `poll_max_minutes` | Takt und maximale Pause des Sammlers | `15` / `240` |
| `bar_mode` | SwiftBar: `compact`, `full`, `quiet` | `compact` |
| `language` | `auto`, `de`, `en` | `auto` |
| `chain_statusline_command` | vorherige Statusline, die weiter angezeigt wird | vom Installer gesetzt |
| `agent_guard_enabled` | Bremse für Subagenten an/aus, ohne `settings.json` anzufassen | `true` |
| `agent_parallel_threshold` | ab so vielen laufenden Subagenten fragt die Bremse bei knappem Budget nach | `2` |
| `agent_min_confidence` | unter dieser Prognose-Konfidenz (0 bis 1) beeinflusst das Budget die Modellwahl nicht | `0.5` |
| `agent_max_accuracy_error` | Hochstufen nur, wenn der Backtest-Fehler (`accuracy`, der Fehler der Mischung zur Wochenmitte) höchstens so viele Prozentpunkte beträgt (0 bis 100) | `10.0` |
| `statusline_warning` | Warnsegment in der Statusline von Claude Code, wenn es knapp wird | `true` |

Zahlen außerhalb des Bereichs lehnt `tokentempo config` ab; in `config.json` gilt dann der Standard. Listen gibt
man kommagetrennt an, `none` leert sie.

`statusline_warning` steuert die Statusline-Warnung (siehe [funktionen.md](funktionen.md)), die `agent_*`-Schalter
die Bremse (siehe [cli.md](cli.md), Abschnitt `guard`). `agent_guard_enabled` ist der Not-Aus der Bremse, ohne
`settings.json` anzufassen; er entscheidet auch, ob die Warnung „Bremse aktiv“ oder nur „knapp“ sagt.

Beispiel:

```bash
"$HOME/Library/Application Support/tokentempo/bin/tokentempo" config usage_probe off
```
