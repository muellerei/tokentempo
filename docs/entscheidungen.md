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

## Offene Punkte

- [ ] `claude -p "/usage"`-Ausgabe auf Patricks Mac prüfen (Format, Kosten 0, Laufzeit); Blockform der interaktiven Ansicht wird schon erkannt.
- [ ] Prüfen, ob der Code-Bereich der Claude-Desktop-App die Statusline auslöst.
- [ ] Englische Oberfläche auch in der Artefakt-App.
- [ ] Nach einigen Tagen Test: Entscheidung über eigenständige Technik (z. B. Swift/SwiftUI-Menüleisten-App oder bei SwiftBar bleiben).
- [ ] Bei Veröffentlichung: README mit Voraussetzung Claude Code, Hinweis zu Nutzungsbedingungen, Lizenz, Homebrew.
- [ ] Modellspezifische Wochenlimits (aus `/usage`) eventuell anzeigen.
