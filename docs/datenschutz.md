# Datenschutz und Datensparsamkeit

## Grundsätze

- **Alles bleibt lokal.** TokenTempo sendet keine Daten irgendwohin, hat keine Analytik und kein Konto.
- **Keine Inhalte.** Aus den Claude-Code-Verläufen werden nur Zeitstempel, Token-Zahlen, Modell-ID, Git-Branch (`gitBranch`), die Kennung für Subagenten (`isSidechain`) und das Arbeitsverzeichnis (`cwd`) gelesen, nie Nachrichtentext. Neben Subagenten-Transkripten wird aus `meta.json` nur `agentType` und `toolUseId` gelesen, nie der Auftragstext (`description`). Aus `guard-log.jsonl` liest `costs` nur `toolUseId`, Typ, angeforderte Familie, Lage und Faktor. `tokentempo costs` gibt nur Summen aus und speichert nichts. `tokentempo doctor` liest nur: aus `settings.json` die Einträge für `hooks.PreToolUse`, `permissions.allow` und `statusLine`, aus `~/.claude.json` nur, ob `mcpServers.tokentempo` (user oder Projekt) existiert (nichts sonst, die Datei enthält fremde Daten), aus `guard-log.jsonl` nur `ts`, dazu Existenz des Skill-Links; es gibt keinen dieser Inhalte aus und schreibt nichts (höchstens legt es, wie jedes Kommando, den leeren Datenordner an). Gespeichert werden stündliche Summen und Anteile je Modellfamilie.
- **MCP-Werkzeuge geben Projektpfade weiter.** `costs` und `reserve` liefern jedem verbundenen Agenten die Projektpfade und Branch-Namen aller Projekte im Fenster samt Token-Summen (kein Nachrichteninhalt). Wurde der Server mit `--scope user` registriert, gilt das für jede Claude-Code-Sitzung, auch in Projekten, die einander nicht sehen sollen.
- **Die Mac-App liest nur, was `tokentempo json` liefert,** und hat keine Netzverbindung: die Content-Security-Policy der App erlaubt keine Netzquellen. Sie startet nur die feste Liste der Kern-Aufrufe (`json`, `collect --force`, `config` für `usage_probe` und `api_fallback`), ohne Shell. Eigene Daten der App: die Marke des ersten Starts, die Darstellungs-Einstellungen und der letzte Zustand für die Mitteilung im Speicher der Oberfläche, das Login-Item (siehe unten).
- **Keine Zugangsdaten gespeichert.** Das Claude-Code-Token wird nur gelesen, wenn der Usage-Endpunkt ausdrücklich eingeschaltet ist, und nie erneuert oder abgelegt.
- **Keine Tokens verbraucht.** Hauptquelle und `/usage` lösen keine Modell-Anfrage aus; `/usage` schaltet sich ab, falls je Kosten gemeldet werden.

## Sparsam

- Verlauf (SQLite) nur bei Änderung (≥ 0,5 Punkte oder neues Fenster), Aufbewahrung 400 Tage.
- Statusline-Datei nur bei Änderung oder alle 5 Minuten.
- Sammler fragt nur, wenn nötig, mit wachsender Pause; nichts bei unbenutztem Mac.
- `/usage` höchstens stündlich, nur bei veralteten Daten.

## Dateien (`~/Library/Application Support/tokentempo/`)

| Datei | Inhalt |
|---|---|
| `state.json` | letzter Stand der Limits |
| `history.sqlite3` | Verlauf (Zeit, Fenster, Prozent, Reset, Quelle) |
| `session_history.json` | stündliche Aktivitätssummen aus den Claude-Code-Verläufen |
| `collector.json` | Zustand des Sammlers (Takt, letzter Lauf, Fehler, Tag und Ausgang des Prüfstand-Laufs) |
| `pruefstand.json` | Fehler der Prognoseregeln je Tag und Woche, Abdeckung, Sprunganteil: nur Zahlen, keine Felder aus den Logs |
| `pending_drop.json` | unbestätigter großer Rückgang (möglicher vorgezogener Reset) |
| `config.json` | Einstellungen des Kerns |
| `budget.json` | Budgetlage für Agenten |
| `guard-log.jsonl` | Starts von Subagenten der letzten 35 Tage: Zeit (`ts`), Sitzung (`session_id`), Kennung (`toolUseId`), Typ (`subagent_type`), Modell (`model`), Familie (`family`), Lage (`lage`) und Faktor (`factor`) und Entscheidung der Bremse (`decision`: `none`, `hint`, `ask`, `ask_unattended`); kein Auftragstext |
| `costs-cache.json` | Kosten der Detailansicht und des Felds `costs` von `json` der letzten 7 Tage, 15 Minuten gültig: dieselben Summen wie `costs --json` (Projektpfad, Branch, Rolle, Modellfamilie, Tokens), kein Nachrichtentext |
| `baseline.json` | Anteile je Modellfamilie (Hauptsitzung, Subagenten) über 14 Tage, einmalig vor der Steuerung |
| `logs/collector.log` | Ausgaben des Sammlers |
| `probe/` | leerer Arbeitsordner für `/usage` |

## Dateien der Mac-App

| Ort | Inhalt |
|---|---|
| `~/Library/Application Support/io.github.tokentempo.app/first-run-done` | leere Marke: erster Start schon erfolgt |
| `~/Library/WebKit/io.github.tokentempo.app`, `~/Library/Caches/io.github.tokentempo.app` | Speicher der Oberfläche (Darstellungs-Einstellungen, letzte Lage für die Mitteilung), Caches von WebKit |
| `~/Library/LaunchAgents/TokenTempo.plist` | Login-Item, nur wenn „Bei Anmeldung starten“ an ist |

Löschen: `./uninstall.sh` entfernt das Login-Item, `./uninstall.sh --purge` zusätzlich die App, ihre eigenen Daten und alle Daten des Kerns.
