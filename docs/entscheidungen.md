# Entscheidungen und offene Punkte

## Entscheidungshistorie

| Datum | Entscheidung | Grund |
|---|---|---|
| 28.11.2026 | Limits sind 7-Tage-Fenster (plus 5 h, wo vorhanden), kein Monatskontingent | Recherche; Abrechnungsdatum nicht abfragbar |
| 28.11. | 5-Stunden-Fenster nur anzeigen, wenn die Daten es liefern | Ultra (200 €) hat in der Regel keins |
| 28.11. | Abfrage alle 15–30 min reicht, keine Tokens, deterministische Skripte | Anforderung |
| 28.11. | Hauptquelle Statusline, Usage-Endpunkt nur opt-in, letzter Stand als Rückfall | offiziell und kostenlos vor inoffiziell |
| 28.11. | Zustände immer mit Symbol und Wort, nie nur Farbe | Rot-Grün-Schwäche |
| 28.11. | Möglichst null Konfiguration, Abo aus den Zugangsdaten | mögliche Veröffentlichung |
| 28.11. | Datensparsam: nur bei Änderung speichern, Pausen, nichts bei Leerlauf | Anforderung |
| 28.11. | Ampel ersetzt durch Richtung (Pfeile) und Pace-Balken mit drei Werten | gefiel in den Entwürfen am besten |
| 29.11. | Keine To-do-Vorschläge, keine Projektanalyse | ausdrücklicher Wunsch |
| 29.11. | „Fairer Pace“: Plan folgt dem gelernten Wochenrhythmus | Alleinstellungsmerkmal gegenüber der Konkurrenz |
| 29.11. | Name **TokenTempo** | Namensrecherche (siehe `recherche/namen-und-konkurrenz.md`) |
| 29.11. | Erst als Claude-Artefakt-App testen, später über eigenständige Technik entscheiden | schnell ausprobierbar |
| 29.11. | Kontinuierliches Lernen statt Stufen, Kaltstart aus Session-Logs | „Version, die mit der Zeit besser wird“ |
| 29.11. | Schätzungen nur als Startbefüllung, gekennzeichnet, durch echte Werte ersetzt | Ehrlichkeit |
| 29.11. | Installer im Terminal statt aus der App | macOS-Schutz des Dokumente-Ordners |
| 29.11. | „Soll“ umbenannt in „Plan bis 100 %“, Kachel „Üblich um diese Zeit“ | Begriff war missverständlich |
| 29.11. | Dock-Abzeichen standardmäßig nur Pfeil, einstellbar | „→ 44 %“ war zu auffällig |
| 29.11. | Eigener Einstellungsdialog statt immer längerer Hauptansicht | Übersicht |
| 29.11. | Menüleisten-Symbol als dynamischer Mini-Balken | Symbol soll den Stand zeigen |
| 29.11. | Werte pro Fenster nur steigend (mehrere Sitzungen) | Idee aus Pace, behebt 44/45 |
| 29.11. | Neuer Ausweichweg `claude -p "/usage"`, höchstens stündlich, mit Kostenschutz | offizielle Quelle ohne Token aus dem Schlüsselbund |
| 29.11. | claude.ai-Endpunkt mit Sitzungs-Cookie verworfen | Datenschutz, Konfiguration |
| 29.11. | Reine App-Nutzer (ohne Claude Code) werden nicht unterstützt | keine offizielle Quelle |
| 29.11. | Endpunkt-Abgleich alle 15 min, wenn `api_fallback` an (Patrick, Karte) | Statusline hinkt ~1 Punkt hinterher |
| 29.11. | Feste Quellen-Reihenfolge, lokal zuerst; Cache fremder Skripte vor jeder Netzabfrage | Patrick: keine unnötigen Abfragen bei Anthropic, keine doppelten |
| 30.11. | Bremse fragt (`ask`), verbietet nie (`deny`), auch am Limit | Zusatznutzung oder ein falsch erkanntes Fenster sollen nicht sperren |
| 30.11. | Bremse endet bei jedem Fehler still mit Exit 0 (fail-open), auch bei kaputter Installation | ein Hook darf Claude Code nie blockieren |
| 30.11. | Hochstufen auf ein stärkeres Modell nur mit belegter Prognosegenauigkeit (`upgrade_allowed`) | sonst würde eine unsichere Prognose teure Läufe auslösen |
| 30.11. | Ohne Dialog (`claude -p`) wird aus der Rückfrage ein Hinweis mit der Aufforderung nachzufragen | gemessen: `ask` lehnt dort den Start ab, statt zu fragen |

## Schätzung des Anteils am Limit trotz fehlender Modelltrennung

Ein Anteil am Wochenlimit wird bewusst nicht als Messwert ausgegeben: Die Kalibrierung (Session-Logs gegen
beobachtete Prozent) gewichtet nicht nach Modell, obwohl Opus, Sonnet und Haiku das Limit unterschiedlich stark
belasten, und sie sieht nur Claude Code, nicht claude.ai oder die Desktop-App. Für `budget --reserve-like` ist eine
Schätzung dennoch vertretbar, aus drei Gründen:

- Zähler (Tokens des Branches) und Nenner (Tokens der typischen Woche) werden gleich gewichtet (Cache-Lesen 0,1) und
  stammen aus denselben Logs. Fehlt die Modelltrennung, trifft das beide Seiten ähnlich; der Fehler hebt sich
  weitgehend auf, solange der Branch eine ähnliche Modellmischung hat wie die Woche. Er bleibt eine Unschärfe, vor
  allem bei Branches mit viel Opus oder viel Subagenten-Arbeit.
- Das Ergebnis ist kein Anteil in Tokens, sondern ein Faktor für eine Entscheidung (passt die Arbeit in die Woche?).
  Dafür genügt die Größenordnung.
- Die Ausgabe ist immer als grobe Schätzung gekennzeichnet (`estimate: true`, Satz „grobe Schätzung“), unter 5
  gemessenen Features gibt es keine Zahl, und ohne Kalibrierung, ohne Budget oder ohne gefundenen Branch auch
  nicht. Der Skill verlangt, die Zahl als Schätzung zu nennen.

Umsetzung: Anteil = Branch-Tokens ÷ Tokens einer typischen Woche × Limit-Prozent dieser Woche. Der Faktor „Prozent
des Limits je Woche“ kommt aus der Kalibrierung der Prognose; ohne ihn wäre das Ergebnis nur ein Anteil an einer
Durchschnittswoche, nicht am Limit. Als „typisch“ gilt der Median der rekonstruierten Vorwochen (bis zu 8).

## Gemessen für die Bremse

Claude Code 2.1.333, 30.11.2026, je Zeile ein Lauf mit einem Test-Hook in einem Wegwerf-Verzeichnis.

| Frage | Ergebnis |
|---|---|
| `ask` bei `bypassPermissions`, interaktiv | Dialog erscheint mit der Begründung („Hook PreToolUse:Agent requires confirmation …“), Optionen Ja / Ja und nicht mehr fragen / Nein |
| `ask` in `claude -p` (auch mit `bypassPermissions`) | kein Dialog, der Start wird abgelehnt; das Modell sieht die Begründung |
| Erkennbar ohne Dialog? | Hook-Umgebung: `CLAUDE_CODE_SESSION_ATTENDED=0` und `CLAUDE_CODE_ENTRYPOINT=sdk-cli` in `claude -p`, interaktiv `1` und `cli`. Die Bremse prüft `CLAUDE_CODE_SESSION_ATTENDED` |
| `additionalContext` aus PreToolUse | kommt beim Modell an, der Agent startet normal |
| Projekt- vor Nutzer-Rollendatei | Projektdatei gewinnt: `.claude/agents/locate.md` im Projekt überdeckte `~/.claude/agents/locate.md` (Antwort und Modell aus der Projektdatei) |
| OMP über die Bridge | die Bridge reicht nur Bash, eval, Write und Edit an feste Hooks weiter, kein Agent-Ereignis: unter OMP läuft die Bremse nicht. Bekommt die Bridge eine Zuordnung, zählt das Modell als unbekannt: Dann wirken nur das Limit und die Zahl paralleler Läufe |

## Offene Punkte

- [ ] `claude -p "/usage"`-Ausgabe auf Patricks Mac prüfen (Format, Kosten 0, Laufzeit); Blockform der interaktiven Ansicht wird schon erkannt.
- [ ] Prüfen, ob der Code-Bereich der Claude-Desktop-App die Statusline auslöst.
- [ ] Englische Oberfläche auch in der Artefakt-App.
- [ ] Nach einigen Tagen Test: Entscheidung über eigenständige Technik (z. B. Swift/SwiftUI-Menüleisten-App oder bei SwiftBar bleiben).
- [ ] Bei Veröffentlichung: README mit Voraussetzung Claude Code, Hinweis zu Nutzungsbedingungen, Lizenz, Homebrew.
- [ ] Modellspezifische Wochenlimits (aus `/usage`) eventuell anzeigen.
