# Datenquellen

## Reihenfolge

Grundsatz: **Lokales zuerst, Netzwerk nur als seltener letzter Ausweg, keine doppelten Abfragen.**

| Rang | Quelle | Wann | Netz | Genauigkeit |
|---|---|---|---|---|
| 1 | **Statusline von Claude Code** (`rate_limits` im Statusline-JSON) | nach jeder Antwort einer Claude-Code-Sitzung | nein (Claude Code liefert die Werte ohnehin mit) | ganze Prozent, läuft etwa 1 Punkt hinterher |
| 2 | **Cache anderer Statusline-Skripte** (z. B. `/tmp/claude-usage-cache.json`) | bei jedem Sammler-Lauf (alle 15 min), nur wenn die Datei jünger als 30 min ist | nein, nur Datei lesen | Nachkommastellen, so aktuell wie das fremde Skript |
| 3 | **`claude -p "/usage"`** | nur wenn 1 und 2 seit 30 min nichts Frisches liefern, höchstens stündlich, nicht bei Leerlauf | ja, eine Anfrage von Claude Code selbst (keine Tokens) | ganze Prozent |
| 4 | **Usage-Endpunkt** (opt-in, `api_fallback`) | wenn 1–3 nichts lieferten; als 15-Minuten-Abgleich nur, wenn kein frischer Cache (2) da ist | ja | Nachkommastellen |
| 5 | **Letzter Stand** | immer | nein | mit Alter angezeigt |

### Wer gewinnt bei Widerspruch?

- **Gleiches Fenster** (Reset-Zeit ±15 min): der **höhere** Wert. Verbrauch steigt innerhalb eines Fensters nur; niedrigere Werte kommen von untätigen Sitzungen oder Rundung.
- **Neues Fenster** (spätere Reset-Zeit): der **neuere** Wert, auch wenn er niedriger ist.
- **Großer Sprung nach unten** (≥ 10 Punkte, gleiche Reset-Zeit, z. B. vorgezogener Reset): gilt erst, wenn eine zweite Meldung ihn ≥ 60 s später bestätigt.
- Als Quelle angezeigt wird die zuletzt eingetroffene Meldung.

### Warum 44 statt 45?

Am 29.11. zeigte die Statusline 44 %, `/usage` und der Endpunkt 45 % (Endpunkt mit Nachkommastellen, z. B. 45,2). Die Statusline-Werte sind ganzzahlig und hinken etwas hinterher. Mit Rang 2 übernimmt TokenTempo den genaueren Wert aus dem Cache, ohne selbst abzufragen.

Die Prozente gelten für das **ganze Konto**, also auch für Nutzung in claude.ai und der Desktop-App. Nur die Aktualität hängt davon ab, ob Claude Code benutzt wird.

## Statusline

- Claude Code übergibt nach jeder Antwort ein JSON an den eingestellten Statusline-Befehl. Darin: `rate_limits.five_hour` und `rate_limits.seven_day` mit `used_percentage` und `resets_at` (Unix-Sekunden).
- Nur für Pro/Max/Ultra-Abos und erst nach der ersten Antwort einer Sitzung.
- Eine bestehende Statusline bleibt erhalten: TokenTempo verarbeitet das JSON und reicht es an den alten Befehl weiter (Verkettung, `chain_statusline_command`).
- Geschrieben wird nur bei Änderung oder spätestens alle 5 Minuten.

### Mehrere Sitzungen

Jede Claude-Code-Sitzung meldet die Werte aus ihrer eigenen letzten Antwort. Eine länger untätige Sitzung schickt daher ältere, niedrigere Werte. Regel (übernommen als Idee von Pace): **Innerhalb eines Fensters steigt der Verbrauch nur.** Ein niedrigerer Wert mit derselben Reset-Zeit (±15 min) wird ignoriert. Ein Sprung um 10 Punkte oder mehr nach unten (vorgezogener Reset) gilt erst, wenn eine zweite Meldung mindestens 60 Sekunden später ihn bestätigt.

## Rang 2: Cache anderer Skripte

- Liste in `shared_caches`, Vorgabe `["/tmp/claude-usage-cache.json"]`. TokenTempo liest nur, schreibt nie.
- Erwartet wird die rohe Antwort des Usage-Endpunkts (`seven_day.utilization`, `resets_at`, ebenso `five_hour`).
- Als Messzeit gilt die Änderungszeit der Datei. Ältere Dateien als `stale_after_minutes` (30 min), unbekannter Inhalt oder schon abgelaufene Fenster werden ignoriert. Bei mehreren Dateien gewinnt die frischeste.
- Hinweis: Manche Skripte setzen die Änderungszeit auch bei fehlgeschlagener Abfrage neu (`touch`). Dann wirkt der Cache frischer, als er ist; durch die Regel „höherer Wert gewinnt“ schadet das nicht.

## Rang 3: `/usage`

- Aufruf: `claude -p "/usage" --output-format json --no-session-persistence --safe-mode` (ohne `--safe-mode`, falls die CLI die Option nicht kennt).
- Läuft in einem leeren Arbeitsordner unter Application Support, mit minimaler Umgebung (`HOME`, `USER`, `TMPDIR`, `PATH`, `LANG`, `NO_COLOR`), damit keine Projekt-Einstellungen oder Sitzungsvariablen hineinwirken.
- Ausgewertet werden „Current session“ und „Current week (all models)“ samt Reset-Zeit und Zeitzone, sowohl einzeilig („…: 45% used · resets …“) als auch in der Blockform der interaktiven Ansicht (Überschrift, Balkenzeile mit „45% used“, Zeile „Resets …“).
- `/usage` fragt die Werte selbst bei Anthropic ab (sichtbar an „Couldn't refresh usage data“, wenn das scheitert). Deshalb nur selten.
- **Kostenschutz:** Meldet das JSON `num_turns > 0` oder `total_cost_usd > 0`, schaltet TokenTempo den Ausweichweg dauerhaft ab und zeigt den Grund in den Einstellungen.
- Wird die Ausgabe nicht erkannt (z. B. nach einem Claude-Code-Update), wird nichts erfunden; der Fehler steht in den Einstellungen.

## Rang 4: Usage-Endpunkt (aus)

- Header `anthropic-beta: oauth-2025-04-20`, Token aus dem Schlüsselbund-Eintrag `Claude Code-credentials`.
- Das Token wird nie erneuert; ist es abgelaufen, wartet TokenTempo, bis Claude Code es erneuert.
- Bei HTTP 429 mindestens 60 Minuten Pause.
- Abgleich (`api_crosscheck`, an, wenn `api_fallback` an ist): auch bei frischer Statusline alle 15 min abfragen, damit der genauere Wert gilt. Entfällt, solange ein frischer Cache (Rang 2) da ist.

## Sammler (launchd)

- `io.github.tokentempo.collector`, alle 15 Minuten, mit eigener Pause bei Fehlern (verdoppelt bis 240 min).
- Liest zuerst die Caches (Rang 2). Fragt nichts im Netz ab, wenn Statusline oder Cache frisch sind (< 30 min) oder der Mac länger als 30 Minuten unbenutzt ist.
- Startet einmal täglich den Kaltstart aus den Session-Logs, solange weniger als 5 voll beobachtete Wochen vorliegen.
- Rechnet einmal täglich den Prüfstand (`pruefstand.json`, [cli.md](cli.md)), nach jedem Lauf außer „waiting“. Ein Fehler oder ein Lauf über 5 Sekunden hält den Sammler nicht auf.

## Kosten je Feature und Rolle (`costs`)

Dieselbe Quelle wie der Kaltstart: die Session-Logs, über `sessionlogs.unique_usage` (Zeitraum, Gewichtung mit
Cache-Lesen 0,1, ohne `<synthetic>`, Dedupe über `message.id` und `requestId`). `costs.report` summiert je `cwd` und
`gitBranch`, getrennt nach Modellfamilie und Hauptsitzung gegen Subagent (`isSidechain` oder Pfad `subagents/`).
Für die Rolle eines Subagenten kommen zwei weitere Quellen dazu: `agent-<id>.meta.json` neben seinem Transkript
(`agentType`, `toolUseId`) und `guard-log.jsonl` (`subagent_type`, `family`, `lage`, `factor`, Verbindung über `toolUseId`; das Log hält 35 Tage). Nachrichten-
und Auftragstext bleiben ungelesen. Felder und Ausgabe: [cli.md](cli.md).

`budget --reserve-like` nutzt denselben Bericht und zusätzlich `session_history.json` (stündliche Aktivität der
letzten 12 Wochen, gleiche Gewichtung) für die Kalibrierung der typischen Woche. Das Verhältnis Prozent je Aktivität (`k`)
kommt aus den gemessenen Stunden fertiger Wochen, nur ohne solche Wochen aus der laufenden Woche.

## Verbrauch außerhalb von Claude Code

Die Session-Logs sehen nur Claude Code, das Limit zählt auch claude.ai und die Desktop-App. Der Prüfstand meldet
deshalb `jump_share`: den Anteil des Wochenverbrauchs, der in Sprüngen von mindestens 2 Punkten zwischen zwei
Messungen desselben Fensters kam. Es ist eine obere Schätzung: Ein langer Zug mit vielen Subagenten oder ein Wechsel
zwischen Cache und Statusline kann auch als Sprung zählen. Eine Tabelle der Beobachtungszeiträume gibt es nicht, weil
jede Pause mit einem kleinen Zuwachs endet. Der letzte Wert einer Woche gilt als ihr Wochenende, auch wenn er lange vor
dem Reset kam (gespeichert wird nur bei Änderung, eine Lücke heißt „keine Änderung gesehen“).

## Grenzen

- Wer nie Claude Code benutzt, bekommt keine frischen Werte und keinen Kaltstart. Bei einer Veröffentlichung wird Claude Code als Voraussetzung genannt.
- Ob der Code-Bereich der Claude-Desktop-App die Statusline auslöst, ist nicht geprüft.
- Der claude.ai-Endpunkt mit Sitzungs-Cookie wurde bewusst verworfen (Datenschutz, Konfiguration).
- Das Abrechnungsdatum gibt es nur unter claude.ai → Einstellungen → Abrechnung, nicht per Schnittstelle.
