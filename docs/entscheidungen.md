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
| 29.11. | Name **tokentempo** | Namensrecherche (siehe `recherche/namen-und-konkurrenz.md`) |
| 29.11. | Erst als Claude-Artefakt-App testen, später über eigenständige Technik entscheiden (am 01.12. und 02.12. gefallen, siehe unten) | schnell ausprobierbar |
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
| 01.12. | Eigene Mac-App im Repo (`app/`), die dieselbe Oberfläche zeigt wie das Claude-Artefakt; die Claude-Desktop-App wird nicht mehr gebraucht | Das HTML lag nur im Claude-Konto, jede Änderung lief über einen Prompt und `⌘Q`; Bremse und Kosten fehlten dadurch in der App |
| 01.12. | Die App spricht den Kern nur über die Kommandozeile an (`json`, `collect --force`, `config`); der Kern bleibt vorerst Python, ein Rust-Port ist eine eigene Spec | Die App bleibt gleich, solange ein neuer Kern denselben Vertrag erfüllt ([cli.md](cli.md)) |
| 01.12. | Kein freies `exec`: Die Oberfläche ruft benannte Kern-Aufrufe, die Hülle prüft sie gegen eine feste Liste und startet ohne Shell | Das Artefakt durfte jeden Shell-Befehl ausführen; die Liste ist eine zweite Sicherung zu geringem Preis |
| 01.12. | Keine Einrichtung aus der App heraus; fehlt der Kern, zeigt sie den Terminalbefehl | macOS schützt `~/Documents`; eine App mit neuer Signatur bei jedem Bau würde dort jedes Mal nachfragen (Entscheidung vom 29.11. gilt weiter) |
| 01.12. | Kein Frontend-Bundler, kein Framework, kein Node zum Bauen; Node nur für den Adapter-Test | Die Oberfläche ist fertiges HTML und JavaScript |
| 01.12. | Nur macOS, lokal gebaut, ohne Signieren und Notarisieren | Vorerst ein Nutzer; Verteilung, Windows und Linux sind eigene Specs |
| 02.12. | Hülle ist Tauri, nicht Swift | Probe vor dem Bau: alle neun Prüfpunkte hielten (Tauri 2.13.0). Tauri hält Windows und Linux offen |
| 02.12. | Der Takt der Aktualisierung (3 Minuten) kommt aus der Hülle, nicht aus einem JS-Timer | gemessen im verborgenen Fenster: 32 von 32 Ereignissen der Hülle im Takt, der JS-Timer nur 27, viermal erst nach 117 s (WebKit drosselt) |
| 02.12. | Klick auf den Menüleisten-Eintrag setzt das Fenster aus der Position des Klicks; nach dem Verbergen 500 ms Sperre gegen sofortiges Wiederzeigen | Fokusverlust verbirgt das Fenster vor dem Tray-Klick, sonst öffnete der zweite Klick es sofort wieder |
| 02.12. | Mitteilungen nur aus der App in `~/Applications` testen | aus `/private/tmp` lehnt macOS sie ohne Nachfrage ab (Tauri und eine Swift-Gegenprobe gleich) |
| 02.12. | Content-Security-Policy ohne Netzquellen; `style=`-Attribute über `style-src-attr` erlaubt | die App braucht keine Verbindung; Inline-Stile der Oberfläche müssen laufen |
| 07.12. | Login-Item über `SMAppService` (macOS 13+) statt über ein LaunchAgent-Plugin; löst die Zeile vom 02.12. ab. Ein Schalter der App (`--unregister-login-item`) meldet es für `uninstall.sh` ab; eine alte Plist wird beim Start umgezogen (registrieren, dann löschen, ohne `launchctl bootout`) | Die Systemeinstellungen zeigten den LaunchAgent als „tokentempo-app“ mit exec-Symbol; die Bundle-ID in der Plist half ohne Team-ID nicht, AppleScript hätte einen Automation-Dialog gebraucht. Der Eintrag heißt jetzt „TokenTempo“ mit App-Symbol. Aus der Shell lässt sich `SMAppService` nicht abmelden, deshalb der Schalter der App |
| 07.12. | App ad hoc signiert mit fester Kennung (`signingIdentity: "-"`, Kennung = Bundle-ID) | Gemessen: Ohne feste Kennung trug jede Binärdatei `tokentempo_app-<Hash>`, und der Eintrag von `SMAppService` hing nach dem nächsten Bau an der alten Kennung. Mit fester Kennung blieb er nach einem neuen Bau aktiv. Nicht notarisiert, „unbekannter Entwickler“ bleibt |
| 02.12. | Login-Item über das Autostart-Plugin, beim ersten Start an (Marke `first-run-done`); `uninstall.sh` löscht die Plist | Der Zustand kommt vom System; ein geleerter Speicher der Oberfläche schaltet die Anmeldung nicht wieder ein |
| 06.12. | Endwert der Woche aus einer Mischung von Menge und Anteil (`Verbrauch + R̄ · (Verbrauch / S̄)^β`), nicht aus dem Anteil allein; der Anteil bleibt Rückfall und unterer Anker des oberen Bandrands | Eine ruhige Woche erschien knapp, eine starke zu mild; auf zehn Log-Wochen 15,9 % Fehler gegen 27,2 % (Anteil) und 52,0 % (Menge) |
| 06.12. | β ist fest 0,5; der Prüfstand meldet nur, wenn ein anderes β klar besser trifft | Bei einer gemessenen Woche und 5 bis 7 Testwochen liegt 1 % Verbesserung im Rauschen; rollierend gewählt lag β zu Beginn bei 0,10 bis 0,25 |
| 06.12. | Band nach Tagen bis zum Reset (Tabelle B), mit dem täglich gemessenen Fehler des Prüfstands gemischt, Mindestbreite 2 Punkte | Das Band soll mit jedem Tag genauer werden, nicht erst nach Wochen; `confidence` fällt aus der Breite heraus |
| 06.12. | Frühere Wochen ohne Messung mit festem `k` aus gemessenen Stunden fertiger Wochen, nicht mehr aus der laufenden Woche | Die schraffierten Vorwochen wanderten mit jeder neuen Stunde der laufenden Woche |
| 06.12. | Satz „Beim Reset wahrscheinlich X %, im ungünstigen Fall Y %.“ statt „Gelernt aus …“ und „Bisher im Schnitt ±X“ | Der Satz beantwortet, ob die Tokens bis zum Reset reichen; die Aufzählung des Gelernten und die Trefferzahl taten es nicht |
| 07.12. | Ausweichweg `/usage` entfernt (ersetzt die Zeile vom 29.11.); alte Schlüssel `usage_probe`, `probe_min_minutes` in `config.json` werden ignoriert, `last_probe_at`, `probe_error`, `probe_disabled` in `collector.json` beim nächsten Lauf verworfen | Gemessen mit claude 2.1.337: `/usage` liefert im Druckmodus keine Prozentwerte mehr (`rate_limits` ist `null`, der Text nennt nur „What's contributing to your usage?“), `/status` ist dort gesperrt, kein Unterbefehl liefert die Werte. Seit 29.11. kam keine einzige Messung aus dem Weg (Verlauf: 48 Statusline, 17 Cache, 8 Endpunkt, 0 `usage-probe`). Reparieren hielte toten Code. Lücke für Nutzung außerhalb von Claude Code deckt nur der Endpunkt (opt-in) |
| 07.12. | Sammler-LaunchAgent startet über den Wrapper `bin/tokentempo` statt direkt über Python | Systemeinstellungen zeigten ihn als „python3“. Bundle-ID ohne Team-ID wirkungslos (am Login-Item der App gemessen), Sammeln in der App ginge ohne laufende App nicht |
| 10.12. | Wochenprognose ab dem ersten Wert von Mischung oder Anteil statt nach festen 10 % der Zeit; `early` nur, solange beide fehlen (das 5-Stunden-Fenster behält die 10 %) | Gemessen an 8 früheren Wochen (relativer Fehler gegen den Endstand): Stunde 4 65 %, Stunde 7 bis 15 39 bis 42 %, Stunde 17 (alte Grenze) 51 %, Stunde 18 bis 24 49 bis 54 %, Stunde 36 33 %, Stunde 48 22 %; ein Wert lag in 7 von 8 Wochen ab Stunde 4 vor, in 8 von 8 ab Stunde 7; die gerade Linie lag bei 64 bis 76 %. Die 10 % sind keine Grenze der Güte; die Sperre trägt die Schwelle von 3 % in `blend` und Anteil |
| 10.12. | Vor 10 % der Zeit nur die Mischung; der Anteil-Wert erst ab 10 % | Echter Lauf: Stunde 8,4, 5 % Verbrauch, Mischung ohne Wert, Profilanteil 3,01 % ergab 166 % und „bremsen“. Das Profil erreicht 3 % durch den gleichmäßigen Vorlauf früh, und die Teilung durch einen so kleinen Anteil springt; gemessen war nur die Mischung |
| 10.12. | Mischung mit Boden (Divisor mindestens 3 % des mittleren Endstands) statt Sperre; Prognose ab dem ersten Verbrauch; Anteil-Wert als Punkt nur ohne vergleichbare Wochen und ab 10 % | Gemessen an 8 früheren Wochen (relativer Fehler gegen den Endstand): mit Boden Stunde 1 bis 3 65 bis 72 % (4 bis 5 von 8 Wochen mit Wert), Stunde 4 bis 6 35 bis 49 %, ab Stunde 7 gleich der Mischung ohne Boden. Ein Punkt Verbrauch verschiebt die Mischung mit Boden um etwa 10 Punkte, den Anteil-Wert von heute Nacht (Profilanteil 3 %) um 33 (echte Woche: Stunde 2 mit 1 % Verbrauch 39 %, Stunde 3 56 %, Stunde 8 78 %, ab Stunde 16 wie zuvor 76 %). Eine grobe Prognose mit breitem Band ist gewollt, ein springender Punkt nicht, weil Richtung, Mitteilung und Bremse an ihm hängen. Der Anteil-Wert springt mit vergleichbaren Wochen nie als Punkt ein und fließt vor 10 % der Zeit auch nicht in den oberen Rand ein (die 166 % von oben) |
| 04.12. | Das Artefakt ist abgelöst; SwiftBar-Plugin und `render.py` bleiben, bis darüber eigens entschieden ist | Bremse und Kosten gibt es dadurch zweimal (`render.py` und `index.html`); eine Änderung an einem dieser Abschnitte betrifft beide |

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
Durchschnittswoche, nicht am Limit. Als „typisch“ gilt der Median der rekonstruierten Vorwochen (bis zu 8), umgerechnet mit
demselben `k` wie die schraffierten Vorwochen der Prognose (gemessene Stunden fertiger Wochen, im Kaltstart die laufende Woche).

## Verworfen bei der Wochenkurve

- **Modellsuche** (Ridge, Konformal-Intervall, bis zu 30 Experimente): bei einer gemessenen Woche und 5 bis 7
  Testwochen läge 1 % Verbesserung im Rauschen. Ridge widerspricht „nur Standardbibliothek“, und ein rollierend
  gewähltes β lag in den ersten Wochen bei 0,10 bis 0,25 (Überanpassung). Deshalb β fest 0,5 und ein Prüfstand, der
  nur meldet.
- **Tabelle der Beobachtungszeiträume:** hätte fast jede Pause als „Verbrauch nach Lücke“ gezählt (jede Pause endet
  mit +1 aus dem Bruchteil davor), und `parse_statusline` setzt `observed_at` auf die Aufrufzeit, auch wenn eine
  untätige Sitzung einen alten Wert schickt. Stattdessen `jump_share` als obere Schätzung.
- **Sicheres Lesen vor dem Reset** (erzwungenes Lesen 30 Minuten vorher, Marke „Ende unsicher“): hätte eine Woche,
  deren letzte Nutzung Mittwoch früh lag (etwa 07:53), fälschlich als unsicher markiert. Der letzte Wert ist das
  Wochenende, wie `measured_weeks` es annimmt.
- **Bandbreiten aus früheren Wochen zur selben Stunde** (49 / 24 / 15 / 6 / 9 / 7 % je Tag): beruhten auf nur 2 bis 7
  früheren Wochen je Zeitpunkt, zu dünn. Tabelle B (0,41 / 0,17 / 0,09 / 0,09 / 0,09 / 0,08) beruht auf 10 Log-Wochen,
  8 davon bewertet.
- **Kalender als Eingabe:** nicht jetzt; erst messen, ob die Rechnung ohne Kalender gut genug wird.
- **Trefferanzeige in der App** („Bisher im Schnitt ±X“): beantwortet nicht, ob die Tokens bis zum Reset reichen, und
  nur das zählt beim Blick in die App.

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

## Gemessen für die Statusline

Python 3.11.8, 01.12.2026, Kopie des echten Datenordners, Grenze 50 ms Zusatzarbeit je Aufruf.

| Messung | Median |
|---|---|
| `budget.json` aktualisieren plus Segment, Datei frisch (Drossel greift) | 0,04 ms |
| dasselbe, Datei veraltet (wird neu geschrieben) | 1,2 ms |
| Sprache ermitteln (`language: auto` startet `defaults`), nur wenn das Segment erscheint und die Statusline verkettet ist | 4,4 ms |
| ganzer Aufruf mit und ohne Segment (25 Läufe je Variante, verkettete Statusline) | 180 ms und 174 ms, Unterschied im Rauschen |

Schlimmster Fall also etwa 6 ms. Die Laufzeit des ganzen Aufrufs geht fast vollständig auf das verkettete Statusline-Kommando. `statusline_warning: false` blendet nur das Segment aus, `budget.json` schreibt die Statusline weiter.

Wochenprognose nach dem Umbau auf die Mischung (06.12.2026, je Median über 50 Aufrufe). Ohne verkettetes Statusline-Kommando rechnet die Statusline die Prognose selbst (`menu_title` → `build_forecasts`); der Rückblick (`accuracy`) baut dabei die Höhen je gemessener Woche neu auf und wächst mit der Zahl der Wochen.

| Messung | Python 3.11.8 | Python 3.9.6 |
|---|---|---|
| `forecast_week`, Kopie des echten Datenordners (eine fertige gemessene Woche, 69 Samples) | 1,06 ms (vorher 0,82 ms) | |
| `forecast_week`, schlimmster Fall synthetisch (10 fertige gemessene Wochen, 18 Wochen Log, `benchmark.json` vorhanden) | 1,98 ms | 3,45 ms |
| `build_forecasts` samt Lesen von `benchmark.json` und der Samples, schlimmster Fall | 3,33 ms | 5,32 ms |

Mehr als 10 Wochen kommen nicht vor: Die Prognose liest Samples der letzten 70 Tage. Der Prüfstand selbst läuft nie in der Statusline, nur einmal am Tag in `collect`.

## Wann ein Modell als teuer gilt

Die Bremse fragt bei knapper Lage für jede ermittelte Modellfamilie außer `haiku` und `sonnet`. Der Grund: Eine
Liste teurer Familien (früher nur `opus`) übersieht jedes neue Modell, etwa `fable`, bis jemand sie ergänzt; die
Liste der billigen ist kurz und stabil. Eine fremde ID (`other`) fragt daher lieber einmal zu viel. `unknown`
(Familie nicht ermittelbar) zählt nicht als teuer, dort entscheiden nur Limit und Zahl paralleler Läufe.

## Kompakte Ausgabe von `costs`

Anlass: In einer echten Sitzung (01.12.2026) lieferte das MCP-Werkzeug `costs` 217.594 Zeichen in einer Zeile
(263 Features, 29 Rollen, 14 Tage). Claude Code hängt eine so große Antwort nicht an („result … exceeds maximum
allowed tokens“); `budget_status` kam an. Gewählt: kompakte Standardausgabe statt einer zweiten Ausgabeform, damit
Kommando und Werkzeug dasselbe JSON behalten. Summen über alle Posten, nur die größten Posten je Liste, dazu
`limit`, `project` und `branch` für Details. Gemessen gegen eine Kopie des echten Datenordners (nur lesend): vorher
218.519 Zeichen, mit 20 Posten je Liste 28.184 (zu viel für das Ziel unter 20.000), mit 10 Posten 15.937 Zeichen
(MCP-Antwort samt Hülle 17.465). Deshalb Standard 10. Der Bericht selbst bleibt vollständig, `reserve-like` liest ihn
ungekürzt, die Kürzung geschieht erst bei der Ausgabe.

## Cache der Detailansicht

Die Kosten der Detailansicht (7 Tage, 5 Posten je Liste) liegen 15 Minuten in `costs-cache.json`. Gemessen kalt
3 bis 6 s bei rund 8 GB Session-Logs, mit Cache unter 0,1 s. Gewählt: Cache statt kürzerem Fenster, weil die
Detailansicht nur per Klick läuft und die Zahl für 7 Tage gelten soll; eine Verzögerung von bis zu 15 Minuten ist dort
unkritisch. Ohne Cache würde jede Detailansicht alle Verläufe neu lesen.

## Bekannte Grenzen

- `costs` und `reserve` mit großem `days` (bis 3650) lesen alle Transkripte: gemessen 26,6 s für 3650 Tage gegenüber
  6,6 s für 14 Tage. Der MCP-Server antwortet in dieser Zeit nicht auf andere Anfragen.
- Ein abgelehnter oder gescheiterter Agent-Start zählt bis zu 60 s als laufend, weil die Bremse das Log vor dem
  Start schreibt und es dann keine `meta.json` dazu gibt.
- Eine Zeile in den Session-Logs mit `Infinity` als Token-Zahl oder Zeitstempel bricht den Kostenbericht ab, auch den
  Abschnitt „Kosten“ der Detailansicht. Claude Code schreibt solche Werte nicht; der Startverlauf liest dieselben
  Logs und hätte dieselbe Grenze.
- `detail.html` ist für alle Benutzer des Macs lesbar (0644) und enthält seit dem Abschnitt „Kosten“ Projektordner,
  Branch- und Rollennamen. `costs-cache.json` mit den vollen Pfaden ist nur für den Besitzer lesbar (0600).

## Offene Punkte

- [x] `claude -p "/usage"`-Ausgabe auf Patricks Mac prüfen: geprüft am 07.12., liefert keine Prozentwerte mehr, Weg entfernt (Entscheidung vom 07.12.).
- [ ] Prüfen, ob der Code-Bereich der Claude-Desktop-App die Statusline auslöst.
- [ ] Englische Oberfläche auch in der Mac-App.
- [x] Entscheidung über eigenständige Technik: Mac-App mit Tauri (02.12.2026), SwiftBar bleibt optional.
- [ ] Zukunft von SwiftBar-Plugin und `render.py` (bis dahin Bremse und Kosten an zwei Stellen).
- [ ] Rust-Port des Kerns (eigene Spec; die App bleibt dabei gleich, solange der Vertrag in `cli.md` gilt).
- [ ] Bei Veröffentlichung: README mit Voraussetzung Claude Code, Hinweis zu Nutzungsbedingungen, Lizenz, Homebrew.
- [ ] Modellspezifische Wochenlimits eventuell anzeigen; eine Quelle dafür gibt es derzeit nicht (die Statusline liefert nur Sitzung und Woche gesamt).
