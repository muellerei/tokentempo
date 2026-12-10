# Kommandozeile

Alle Aufrufe laufen über `bin/tokentempo` im Datenordner (`~/Library/Application Support/tokentempo/`). Jedes
Kommando zeigt mit `--help` seine Optionen.

| Kommando | Wer ruft es auf | Was es tut |
|---|---|---|
| `statusline` | Claude Code nach jeder Antwort | liest das Statusline-JSON von stdin, speichert die Limits, aktualisiert `budget.json`, gibt die Statusline-Zeile aus |
| `collect [--force]` | launchd alle 15 Minuten, Mac-App (`--force`) | Ausweichweg, wenn die Statusline länger nichts geliefert hat |
| `menu` | SwiftBar | Menü für die Menüleiste |
| `json` | Mac-App | alle Daten als JSON, Felder und Schema im Abschnitt `json` unten; darunter `guard_stats` (Bremse) und `costs` (Kosten) |
| `bootstrap [--force]` | Installer, Sammler | Startverlauf aus den Session-Logs |
| `detail [--open]` | SwiftBar, von Hand | HTML-Detailseite |
| `config KEY VALUE` | von Hand, Mac-App (`api_fallback`) | Einstellung ändern, siehe [einstellungen.md](einstellungen.md) |
| `budget --json` | Agenten, Hooks, Director-Regel | Budgetlage für Agenten (Schema unten) |
| `budget --reserve PROZENT [--json]` | Agenten über MCP, von Hand | Wochenfaktor nach einem geplanten Verbrauch (unten) |
| `budget --reserve-like BRANCH [--project PFAD] [--days N] [--json]` | Agenten über MCP, von Hand | wie `--reserve`, Anteil aus den Tokens eines Feature-Branches geschätzt (unten) |
| `costs [--json] [--days N] [--limit N] [--project PFAD] [--branch BRANCH]` | von Hand, Agenten über MCP | Kosten je Projekt, Branch und Rolle, kompakt (unten) |
| `costs --baseline [--force]` | von Hand, einmal vor der Steuerung | Ausgangsstand der Modellanteile (unten) |
| `costs --compare-baseline [--days N] [--json]` | von Hand, Agenten über MCP | Modellanteile jetzt neben der Baseline (unten) |
| `guard-stats [--days N] [--json]` | von Hand, Agenten über MCP | Rückblick auf die Bremse: Starts je Entscheidung, Familie und Lage (unten) |
| `benchmark [--json]` | von Hand | rechnet nach, wie genau jede Regel der Wochenprognose getroffen hätte (unten); der Sammler schreibt dasselbe einmal am Tag nach `benchmark.json` |
| `doctor [--json]` | von Hand, nach dem Einrichten | prüft die Einrichtung je Punkt mit ok, Warnung oder Fehler (unten) |
| `mcp` | Claude Code (MCP-Registrierung) | nur lesender MCP-Server auf stdio (unten) |
| `guard` | Claude Code (PreToolUse-Hook für `Agent`) | Bremse: Hinweis oder Rückfrage, wenn das Budget knapp ist (unten) |

## `json`: alle Daten für die Oberfläche

`tokentempo json` gibt ein JSON-Objekt auf stdout aus: alles, was die Mac-App anzeigt. Die Oberfläche liest nur dieses
Objekt und ruft sonst nur `collect --force` und `config` auf. Ein Kern, der diese Felder liefert, ersetzt den
Python-Kern, ohne dass die Oberfläche sich ändert. Ein unbekanntes Feld ignoriert die Oberfläche (tolerant lesen).

Verschachtelte Felder stehen mit Punkt (`week.factor`). `snapshot`, `week`, `five` und `rhythm` sind `null`, solange
es dafür keine Daten gibt; dann fehlen auch ihre Unterfelder. Zeiten sind Unix-Sekunden. Prozentwerte sind Punkte
des Limits (0 bis 100, bei der Prognose auch darüber). Einzelwerte sind auf drei Nachkommastellen gerundet, Verläufe auf zwei; was nicht endlich ist
(etwa ein Faktor ohne erwarteten Verbrauch), steht als `null`.

| Feld | Typ | Bedeutung |
|---|---|---|
| `version` | Zahl | Schema, 2 (Regel unten) |
| `now` | Zahl | Zeitpunkt der Ausgabe |
| `api_fallback` | Wahrheitswert | Einstellung `api_fallback` (inoffizieller Usage-Endpunkt an oder aus) |
| `snapshot` | Objekt oder `null` | zuletzt gespeicherter Stand der Limits; `null` ohne Stand |
| `snapshot.observed_at` | Zahl | Zeit der Messung |
| `snapshot.source` | Text | Quelle: `statusline`, `shared-cache` oder `api` |
| `snapshot.plan` | Text oder `null` | Tarifname, nur bekannt, wenn der Endpunkt ihn geliefert hat |
| `snapshot.age_seconds` | Zahl | Alter der Messung in Sekunden |
| `week` | Objekt oder `null` | Prognose des 7-Tage-Fensters; `null` ohne aktives Wochenfenster |
| `five` | Objekt oder `null` | Prognose des 5-Stunden-Fensters; `null` ohne aktives Fenster |
| `collector` | Objekt | Zustand des Sammlers aus `collector.json`; jedes Unterfeld `null`, solange es nie gesetzt wurde |
| `collector.last_run` | Zahl oder `null` | Zeit des letzten Sammlerlaufs |
| `collector.last_outcome` | Text oder `null` | Ergebnis des letzten Laufs, etwa `fresh`, `waiting`, `idle`, `changed`, `stale-no-fallback` |
| `collector.next_poll_at` | Zahl oder `null` | frühester Zeitpunkt der nächsten Abfrage |
| `rhythm` | Objekt oder `null` | Wochenrhythmus (Heatmap-Daten), auch ohne aktuellen Stand; `null` ohne Daten |
| `rhythm.matrix` | Liste | 7 × 24 Zahlen, Felder siehe `rhythm`: Felder |
| `rhythm.days` | Zahl | Tage mit Daten, siehe `rhythm`: Felder |
| `rhythm.source` | Text | nur bei `"logs"` vorhanden, siehe `rhythm`: Felder |
| `guard_stats` | Objekt | Rückblick auf die Bremse der letzten 7 Tage, Schema im Abschnitt `guard-stats` |
| `costs` | Objekt oder `null` | kompakter Kostenbericht, Schema und Zwischenspeicher unter „Feld `costs` in `json`“ |

### `week` und `five`: Felder der Prognose

Beide Objekte haben dieselben Felder. `five` rechnet linear und füllt nur die ersten Felder; was für das
5-Stunden-Fenster nicht gerechnet wird, ist `null` oder eine leere Liste. Stunden zählen ab Beginn des Fensters
(`week`: 0 bis 168).

| Feld | Typ | Bedeutung |
|---|---|---|
| `week.window`, `five.window` | Text | Name des Fensters: `seven_day` oder `five_hour` |
| `week.status`, `five.status` | Text | Lage: `early` (zu früh: noch kein Verbrauch in der Woche, oder ohne vergleichbare Wochen vor 10 % der Zeit), `room` (Faktor ab 1,25), `onpace` (ab 1), `ease` (unter 1, das Limit wird vor dem Zurücksetzen erreicht), `limited` (Limit erreicht) |
| `week.stage`, `five.stage` | Zahl | Güte der Prognose: 1 ohne Vorwissen, 2 mit gelernten Wochen, 3 mit geprüfter Treffsicherheit (`accuracy`) |
| `week.used`, `five.used` | Zahl | verbrauchter Anteil des Limits in Prozent |
| `week.elapsed`, `five.elapsed` | Zahl | vergangener Anteil des Fensters in Prozent |
| `week.point`, `five.point` | Zahl | erwarteter Verbrauch zum Zurücksetzen in Prozent; `week`: Mischung aus Menge und Anteil mit Boden für `S̄` (ab dem ersten Verbrauch der Woche), ohne vergleichbare Wochen der Anteil-Wert (erst ab 10 % der Zeit), sonst linear (siehe [prognose.md](prognose.md)) |
| `week.low`, `five.low` | Zahl oder `null` | untere Grenze von `point`: `point` minus halbe Bandbreite (mindestens 2 Punkte), nicht unter dem Verbrauch; `null` ohne Prognose aus dem Rhythmus |
| `week.high`, `five.high` | Zahl oder `null` | obere Grenze von `point`: `point` plus halbe Bandbreite, mindestens der Anteil-Wert; `null` ohne Prognose aus dem Rhythmus |
| `week.factor`, `five.factor` | Zahl oder `null` | wie viel vom erwarteten Rest noch ins Limit passt: 1 landet genau auf 100 %, 0,5 verlangt halbes Tempo; `null`, wenn nichts mehr erwartet wird und solange der Status `early` ist |
| `week.target_now`, `five.target_now` | Zahl | fairer Stand jetzt (Prozent): was verbraucht sein dürfte, wenn das Fenster genau auf 100 % endet |
| `week.limit_at`, `five.limit_at` | Zahl oder `null` | Zeit, zu der die Prognose 100 % erreicht; `null`, wenn das Limit nicht erwartet wird |
| `week.daily_budget`, `five.daily_budget` | Zahl oder `null` | Prozentpunkte je verbleibendem Tag, bis das Limit erreicht ist; nur `week` |
| `week.pace_24h`, `five.pace_24h` | Zahl oder `null` | Verbrauch der letzten 24 Stunden in Prozentpunkten; nur `week` |
| `week.pace_avg_24h`, `five.pace_avg_24h` | Zahl oder `null` | mittlerer Verbrauch je 24 Stunden seit Beginn des Fensters; nur `week`, ab einer Stunde Fensterzeit |
| `week.typical_now`, `five.typical_now` | Zahl oder `null` | typischer Stand jetzt (Prozent): Mittel der Höhen früherer Wochen, gemessen oder aus dem Verlauf geschätzt, zur aktuellen Stunde; dieselbe Größe `S̄`, mit der die Mischung rechnet; `null` ohne frühere Wochen; nur `week` |
| `week.typical_now_estimated`, `five.typical_now_estimated` | Wahrheitswert | `true`, wenn in `typical_now` mindestens eine Woche steckt, die diese Stunde nicht gemessen hat (nur aus dem Claude-Code-Verlauf oder vor ihrem Messbeginn rekonstruiert); die Anzeige setzt dann „~“ vor die Zahl; ohne `typical_now` `false` |
| `week.accuracy`, `five.accuracy` | Zahl oder `null` | mittlerer Fehler der Mischung (`point`) in Prozentpunkten, geprüft an früheren Wochen, jede nur an der Wochenmitte und nur, wenn sie diese Stunde gemessen hat; `null`, solange weniger als drei Wochen prüfbar sind (mindestens fünf Wochen mit Messung); nur `week` |
| `week.weeks_of_history`, `five.weeks_of_history` | Zahl | Zahl der abgeschlossenen, voll beobachteten Wochen (angebrochene Wochen fließen in `confidence`, `measured_days` und `accuracy` ein, werden hier aber nicht gezählt) |
| `week.confidence`, `five.confidence` | Zahl | Vertrauen von 0 bis 1, wächst mit jeder gelernten Woche; die Anzeige nennt es nicht, es steuert nur die Budget-Entscheidung (die Bandbreite hängt nicht davon ab) |
| `week.measured_days`, `five.measured_days` | Zahl | gemessene Tage, aus denen die Prognose lernt: Summe der eigenen gemessenen Stunden aller vergangenen Wochen im Profil (ab erstem Messwert, volle Woche 7,0) geteilt durch 24, eine Nachkommastelle; die laufende Woche zählt nicht; `five` immer 0 |
| `week.log_weeks`, `five.log_weeks` | Zahl | Zahl der Wochen, die aus den Session-Logs rekonstruiert sind |
| `week.resets_at`, `five.resets_at` | Zahl | Zeit, zu der das Fenster zurückgesetzt wird |
| `week.starts_at`, `five.starts_at` | Zahl | Beginn des Fensters |
| `week.curve`, `five.curve` | Liste | erwarteter Verlauf als Paare `[Stunde, Prozent]` ab jetzt bis zum Ende; `five` leer |
| `week.band`, `five.band` | Liste | Unsicherheitsband als Tripel `[Stunde, unten, oben]`, skaliert wie `curve` zwischen `low` und `high`; die Breite folgt den Tagen bis zum Reset (Tabelle und täglich gelernter Fehler, [prognose.md](prognose.md)); `five` leer |
| `week.fair_curve`, `five.fair_curve` | Liste | gelernter fairer Verlauf als Paare `[Stunde, Prozent]`; leer, solange nichts gelernt ist, dann gilt gleichmäßiges Tempo |
| `week.current_hourly`, `five.current_hourly` | Liste | Verbrauch des laufenden Fensters je Stunde (kumuliert, Prozent), Stunde 0 bis jetzt; `five` leer |
| `week.reconstructed_until`, `five.reconstructed_until` | Zahl | Stunden vor diesem Wert in `current_hourly` sind geschätzt, nicht gemessen (die Messung begann mitten in der Woche); 0 ohne Schätzung |
| `week.reconstructed_value`, `five.reconstructed_value` | Zahl | erster gemessener Wert, wenn `reconstructed_until` größer 0 ist, sonst 0 |
| `week.pace_24h_estimated`, `five.pace_24h_estimated` | Wahrheitswert | `pace_24h` reicht in den geschätzten Teil hinein |
| `week.past_weeks`, `five.past_weeks` | Liste | Endstände früherer Wochen mit mindestens einer Messung (Endstand = letzte Messung, auch bei spätem Messbeginn und egal wie lange vor dem Wechsel) als Paare `[Zeit des Zurücksetzens, Prozent]`, höchstens die letzten 8; `five` leer |
| `week.estimated_weeks`, `five.estimated_weeks` | Liste | geschätzte Endstände früherer Wochen aus den Session-Logs (Aktivität mal `k`, dem Prozent je Aktivität aus den gemessenen Stunden fertiger Wochen), gleiche Form; nur für Wochen ganz ohne Messung, `five` leer |

Die Tabelle nennt `week.…` und `five.…` in einer Zeile; die Oberfläche liest beide Objekte gleich.

### Versionierung

`version` ist das Schema von `json` (heute 2). Wie bei `budget --json`: Ein Feld, das wegfällt, umbenannt wird oder
Typ oder Bedeutung ändert, erhöht `version`. Ein neues Feld erhöht sie nicht; die Oberfläche ignoriert Felder, die
sie nicht kennt. Ein Vertragstest (`tests/test_app.py`) vergleicht die Feldnamen dieser Tabellen mit der Ausgabe
und fällt, sobald eine der beiden Seiten ein Feld mehr hat.

## `budget --json`: Vertrag für Agenten

Gibt den Inhalt von `budget.json` aus, wenn dessen Beobachtung frisch ist, sonst rechnet es aus dem gespeicherten
Stand neu. Exit-Code immer 0. Felder ändern sich nur mit einer neuen `version`.

Ohne Daten oder mit veralteter Beobachtung (älter als `stale_after_minutes`):

```json
{"version": 2, "status": "unknown"}
```

In diesem Fall kommen nur `version` und `status` (dazu `observed_at`, wenn bekannt); `decision_allowed` und `upgrade_allowed` fehlen. Fehlend heißt: keine Entscheidung. Wer liest, greift bei `unknown` nicht ein.

Mit Daten:

```json
{
  "version": 2,
  "written_at": 1796071800,
  "observed_at": 1796071626,
  "status": "ok",
  "plan": "Max 20x",
  "tightest": "week",
  "decision_allowed": true,
  "upgrade_allowed": false,
  "windows": {
    "week": {"used_pct": 67.0, "forecast_pct": 99.5, "factor": 1.016, "level": "onpace", "hint": true,
             "reset_at": 1796330340, "elapsed_pct": 73.0, "confidence": 0.67, "accuracy": null, "limit_at": null},
    "five": null
  }
}
```

| Feld | Bedeutung |
|---|---|
| `version` | Schema-Version, derzeit 2 |
| `written_at` | Zeit des letzten Schreibens (Unix-Sekunden); nur in der Datei und bei frisch gerechnetem Stand |
| `observed_at` | Zeit der zugrunde liegenden Beobachtung; maßgeblich für die Frische |
| `status` | `ok` oder `unknown` (auch, wenn das Wochenfenster fehlt) |
| `plan` | Plan als Anzeigetext, etwa `Max 20x`, oder `null` |
| `tightest` | `week` oder `five`: Fenster mit dem kleineren Faktor; ohne Fenster im Status `early` und ohne 5-h-Fenster unter 20 % Zeit; `null`, wenn keines zählt |
| `decision_allowed` | Wochenfenster nicht `early` und Konfidenz ≥ `agent_min_confidence`; nur dann darf das Budget eine Modellwahl beeinflussen |
| `upgrade_allowed` | `decision_allowed`, Wochenlage `room` und Backtest-Fehler (`accuracy`) vorhanden und ≤ `agent_max_accuracy_error` |
| `windows.week`, `windows.five` | je Fenster die Werte unten oder `null` |
| `used_pct` | Verbrauch in Prozent (eine Nachkommastelle) |
| `forecast_pct` | Prognose zum Reset in Prozent |
| `factor` | was noch ins Limit passt ÷ erwarteter Restverbrauch; `null`, wenn nichts mehr erwartet wird oder solange `level` `early` ist |
| `level` | `early`, `room`, `onpace`, `ease`, `limited`, mit Hysterese (siehe [prognose.md](prognose.md)) |
| `hint` | Prognose ≥ 90 %, mit 2 Punkten Hysterese |
| `reset_at` | Reset des Fensters (Unix-Sekunden) |
| `elapsed_pct` | verstrichene Zeit des Fensters in Prozent |
| `confidence` | Konfidenz der Prognose (0 bis 1); im 5-h-Fenster immer 0 |
| `accuracy` | mittlerer Fehler der Mischung (Backtest) in Prozentpunkten, erst wenn mindestens drei Wochen prüfbar sind (insgesamt mindestens fünf Wochen mit Messung), sonst `null` |
| `limit_at` | voraussichtlicher Zeitpunkt des Limits (Unix-Sekunden, Schätzung, Quelle wie `limit_at` in `json`); `null` bei `early`, bei `limited` (Limit schon erreicht) und wenn er nach `reset_at` läge |

Geschrieben wird `budget.json` von `statusline`, `collect`, `json`, `budget` (auch mit `--reserve` und `--reserve-like`)
und den MCP-Werkzeugen `budget_status` und `reserve`, unter einer Dateisperre und
atomar, nur wenn sich `status`, `tightest`, eines der Flags, `level`, `hint`, `used_pct` oder `forecast_pct`
(ganze Prozent) ändert (`limit_at` löst kein Schreiben aus), sonst höchstens alle 5 Minuten. Die Statusline rechnet die Prognose nur neu, wenn sich der
Stand geändert hat oder die Datei älter als 5 Minuten ist.

## `budget --reserve` und `--reserve-like`: Faktor nach einem Verbrauch

`--reserve PROZENT` nennt den Wochenfaktor, der bliebe, wenn `PROZENT` Prozentpunkte des Wochenlimits verbraucht
wären (Zahl von 0 bis 100, sonst Parserfehler). Gerechnet wird wie beim Faktor der Budgetlage (`pace_factor`):
Verbrauch und Prognose steigen um den Anteil, der erwartete Restverbrauch bleibt. Grundlage ist die Wochenzeile von
`budget.json`.

`--reserve-like BRANCH` schätzt den Anteil aus den gewichteten Tokens des Branches im Kosten-Bericht (gleiche
Gewichtung wie `costs`): Branch-Tokens ÷ Tokens einer typischen Woche × Prozent des Limits, das diese Woche
verbrauchte (Kalibrierung wie bei der Prognose: dasselbe `k` aus den gemessenen Stunden fertiger Wochen, im Kaltstart aus der
laufenden Woche, `forecast.estimate_log_weeks`, Median über die rekonstruierten Vorwochen). Die Ausgabe ist immer eine grobe Schätzung (`"estimate": true`, Text `rough estimate`). Gemessene
Features sind Branch-Posten (`kind` `feature`) mit Tokens im Fenster, in allen Projekten; `no_feature` und `no_branch`
zählen nicht. Unter 5 gibt es keinen Zahlenwert (`no basis`). Kommt der Branch in mehreren Projekten
vor, gilt das Projekt, das das Arbeitsverzeichnis enthält (oder darin liegt); mit `--project PFAD` ist es
ausdrücklich. Ein Projekt umfasst seine Unterordner und Worktrees, deren Tokens werden summiert. Findet sich keins
davon, steht `ambiguous`. Das Fenster ist 14 Tage (`--days N`); das Lesen der Logs braucht rund 6 s je 14 Tage.

Ohne `--json` kommt ein kurzer Text, mit `--json` ein Objekt: die gemeinsamen Felder immer, die Felder „nur mit
Branch“ nur bei `--reserve-like`. `budget` allein gibt immer JSON aus. Das MCP-Werkzeug `reserve` liefert dasselbe
Objekt. `project` und `days` gehören nur zu `--reserve-like`: Mit festem Anteil sind sie ein Fehler (Parserfehler
bei der CLI, `isError` beim MCP-Werkzeug). Ohne gültiges Budget steht im Text „Budget unbekannt“. Der Text folgt der Einstellung `language`; `note` im JSON ist ein fester englischer Text und bleibt es.

`reserve_pct` kann bei `--reserve-like` über 100 liegen, wenn der Branch mehr verbraucht hat, als eine typische Woche
hergibt. Der Wert wird nicht gekappt; der Faktor ist dann 0.

| Feld | Bedeutung |
|---|---|
| `version` | Schemaversion, 2 |
| `status` | `ok`; `unknown` (kein frisches Budget); nur mit Branch: `no_basis` (unter 5 gemessene Features), `no_calibration` (keine Vorwochen mit Aktivität in den Session-Logs), `branch_not_found` (im Fenster oder Projekt), `ambiguous` (mehrere Projekte, keins gewählt) |
| `estimate` | `true` bei `--reserve-like`, sonst `false` |
| `reserve_pct` | Anteil am Wochenlimit in Prozentpunkten, `null` ohne Wert |
| `factor` | Wochenfaktor nach dem Verbrauch, `null` ohne Wert (kein Budget, kein Anteil, Stufe `early`, kein erwarteter Restverbrauch) |
| `factor_now` | aktueller Wochenfaktor, `level` und `decision_allowed` der Wochenzeile (Lesart wie bei `budget`) |
| `note` | nur mit Branch, fester englischer Text: `rough estimate`, bei fehlendem Wert der Grund (`no basis`, `branch not found in the window`, `branch in several projects, give the project`, `no calibration from the session logs`, `budget unknown`) |
| `branch`, `projects` | nur mit Branch: gesuchter Branch und die gefundenen Projekte |
| `features_measured`, `min_features` | nur mit Branch: Zahl der gemessenen Features im Fenster und die Mindestzahl (5) |
| `feature_tokens` | nur mit Branch: gewichtete Tokens des Branches (ganze Zahl) |
| `typical_week_tokens`, `typical_week_pct` | nur mit Branch: gewichtete Tokens (ganze Zahl) und Limit-Prozent der typischen Woche |
| `window_days` | nur mit Branch: Länge des Fensters |

## `costs`: Kosten je Feature und Rolle

Summiert die Tokens der Session-Logs je Projekt (`cwd`) und Git-Branch, getrennt nach Modellfamilie und
Hauptsitzung gegen Subagenten, dazu je Rolle und Modellfamilie. Ohne Option zwei Tabellen (Sprache nach der Einstellung `language`, Dezimalkomma im Deutschen), mit `--json` das Schema
unten (feste englische Feldnamen und Werte in jeder Sprache). Zeitraum: die letzten `--days N` Tage (Standard 14, wie bei `--baseline`; Bruchteile erlaubt). Liest nur
Zeitstempel, Token-Zahlen, Modell, Branch, Projektpfad und aus `meta.json` nur `agentType` und `toolUseId`, aus
`guard-log.jsonl` nur `toolUseId`, `subagent_type`, `family`, `level` und `factor`. Nachrichtentext und Auftragstext (`description`)
werden nie gelesen oder ausgegeben. Gewichtung, Dedupe und Subagent-Erkennung wie bei `--baseline`.

Branches `main`, `master` und `HEAD` laufen unter dem Posten mit `kind` `no_feature`, Einträge ohne Branch unter
`no_branch`; beide tragen `feature: null`, und je Projekt gibt es beide als eigene Posten. Die Rolle eines Subagenten kommt aus `agentType` seiner `meta.json`, ersatzweise aus `subagent_type` des
Starts im `guard-log` (Verbindung über `toolUseId`); ohne beides heißt sie `unknown`. Die Modellfamilie ist die
tatsächlich gelaufene aus dem Transkript, nicht die angeforderte.

| Feld | Bedeutung |
|---|---|
| `generated_at`, `since`, `window_days`, `files` | wie bei `--baseline` |
| `total_weighted`, `raw` | Summen über alles: gewichtet (ganze Zahl) und roh je Token-Art |
| `families.<familie>` | Summe je Modellfamilie (`weighted`, `raw`), über alle Posten |
| `main`, `subagent` | Summe je Hauptsitzung und Subagenten (`weighted`, `raw`), über alle Posten; darin `families` mit denselben Summen je Modellfamilie |
| `limit`, `filter` | die angewendete Kürzung und die Filter (`project`, `branch`, je `null` ohne Filter) |
| `features_total`, `features_omitted` | Zahl aller Feature-Posten und wie viele wegen `limit` fehlen |
| `roles_total`, `roles_omitted` | dasselbe für `roles[]` |
| `features[]` | je Projekt und Branch, absteigend nach `weighted` |
| `features[].project` | Arbeitsverzeichnis der Sitzung (`cwd`), `null` wenn unbekannt |
| `features[].feature` | Branchname, `null` bei `no_feature` und `no_branch` |
| `features[].kind` | `feature`, `no_feature` oder `no_branch` (sagt, warum `feature` fehlt) |
| `features[].weighted`, `raw` | Summe des Postens |
| `features[].main`, `.subagent` | `weighted`, `raw` und `families.<familie>` mit `weighted` und `raw` |
| `roles[]` | je Rolle und Modellfamilie (nur Subagenten), absteigend nach `weighted` |
| `roles[].role`, `.family` | `agentType` (oder `unknown`) und `opus`, `sonnet`, `haiku`, `fable`, `other`, `unknown` |
| `roles[].agents` | Zahl der Subagenten-Transkripte |
| `roles[].weighted`, `raw` | Summe der Rolle in dieser Familie |
| `roles[].levels` | Zahl der Läufe je Stufe beim Start (`level` aus dem `guard-log`), leer ohne Eintrag |
| `roles[].requested` | Zahl der Läufe je angeforderter Modellfamilie (`family` aus dem `guard-log`), zum Vergleich mit `family` (gelaufen); leer ohne Eintrag |
| `roles[].factor_median` | Median von `factor` (Verbrauchsfaktor der engsten Grenze beim Start) über die Starts mit Zahl, `null` ohne Wert |

Gewichtete Tokens stehen als ganze Zahl da. Gerundet wird erst bei der Ausgabe, die Summen rechnen mit den ungerundeten
Werten: Die Summe gerundeter Posten darf deshalb um wenige Einheiten von `total_weighted` abweichen.

### Kompakte Ausgabe

Ohne Angabe zeigt `costs` die größten `--limit` (Standard 10, `0` = alle) Posten je Liste (`features[]` und
`roles[]`, nach `weighted`). Die Summen (`total_weighted`, `raw`, `families`, `main`, `subagent`) bleiben die über
alle Posten; `features_omitted` und `roles_omitted` sagen, wie viele fehlen. Die Tabelle schreibt dann
„+N weitere“ unter die Liste. Anlass: Mit 263 Features und 29 Rollen waren es 217.594 Zeichen, mehr als Claude
Code von einem MCP-Werkzeug anhängt. Gewählt wurde eine kompakte Standardausgabe statt einer zweiten Ausgabeform, damit
Kommando und Werkzeug dasselbe JSON behalten. Gemessen gegen eine Kopie der echten Daten (nur lesend): vorher 218.519
Zeichen, mit 20 Posten je Liste 28.184 (zu viel für das Ziel unter 20.000), mit 10 Posten 15.937 Zeichen (die
MCP-Antwort samt Hülle 17.465). Deshalb ist der Standard 10. Der Bericht selbst bleibt vollständig, `reserve-like` liest
ihn ungekürzt; gekürzt wird erst bei der Ausgabe.

- `--project PFAD`: nur Posten dieses Projekts. Der Abgleich trifft in beide Richtungen: Posten in Unterordnern und
  Worktrees des Pfads, aber auch in Elternordnern (derselbe Abgleich wie bei `--reserve-like`). `~` wird
  aufgelöst, ein relativer Pfad (`.`) gilt ab dem Arbeitsverzeichnis. Summen und `roles[]` gelten dann nur für diese
  Posten. Die Tabelle nennt einen aktiven Filter in einer Zeile unter dem Titel.
- `--branch BRANCH`: nur Posten dieses Branches (der echte Branchname, auch `main`).
- Ungültige Werte (`limit` keine ganze Zahl von 0 bis 100000, leeres `project` oder `branch`) lehnt eine zentrale
  Prüfung ab: Parserfehler mit Exit 2, im MCP-Werkzeug eine Fehlerantwort. `--baseline` kennt die Optionen nicht.

`budget --reserve-like` rechnet mit dem vollen Bericht, nicht mit der gekürzten Ausgabe.

Der Spielraum steht nicht im `guard-log` und fehlt deshalb im Bericht. Die Tabelle zeigt `requested` (Spalte
„angefordert“) und `factor_median` (Spalte „Faktor“).

Grenzen der Felder aus dem `guard-log`:

- Das Log hält 35 Tage (`LOG_KEEP_SECONDS` im Wächter). Bei einem größeren Fenster als `--days 35` decken
  `levels`, `requested` und `factor_median` nur die letzten 35 Tage ab; ältere Läufe haben dort keinen Eintrag, die
  Rolle kommt dann allein aus `meta.json`.
- Ein Subagent, dessen Transkript Antworten zweier Modellfamilien enthält, wird in beiden Zeilen von `roles[]`
  gezählt (`agents`, `levels`, `requested`, `factor_median`); die Tokens sind dabei auf die Zeilen verteilt.

## `costs --baseline`: Ausgangsstand vor der Steuerung

Hält einmal fest, wie sich die gewichteten Tokens der letzten 14 Tage auf Hauptsitzung und Subagenten und darin
auf die Modellfamilien verteilen, und schreibt das nach `baseline.json` im Datenordner. Nach 4 Wochen Steuerung
wird derselbe Wert erneut erhoben und mit diesem verglichen. Ein zweiter Aufruf überschreibt die Datei nicht
(Exit 1); `--force` erhebt neu.

Gewichtet wie der Kaltstart: Eingabe, Ausgabe und Cache-Schreiben voll, Cache-Lesen mit 0,1. Doppelte Einträge
(gleiche `message.id` und `requestId`) zählen einmal, Antworten mit Modell `<synthetic>` gar nicht. Subagent ist
ein Eintrag mit `isSidechain` oder aus einer Datei unter `subagents/`.

| Feld | Bedeutung |
|---|---|
| `generated_at`, `since` | Ende und Anfang des Zeitraums (Unix-Sekunden) |
| `window_days` | Länge des Zeitraums, 14 |
| `files` | gelesene Session-Logs |
| `total_weighted` | gewichtete Tokens insgesamt |
| `roles.main`, `roles.subagent` | `weighted`, `share` (Anteil an allen gewichteten Tokens, 0 bis 1) und `families` |
| `roles.<rolle>.families.<familie>` | `weighted` und `share` je `opus`, `sonnet`, `haiku`, `fable`, `other` (unbekannte ID) oder `unknown` (ohne Modell) |
| `raw` | rohe Summen je Token-Art (`input_tokens`, `output_tokens`, `cache_creation_input_tokens`, `cache_read_input_tokens`) |

## `costs --compare-baseline`: Vergleich mit der Baseline

Stellt die Modellanteile des aktuellen Fensters neben `baseline.json`. Die Rechnung ist dieselbe Funktion wie bei
`--baseline`, also gleiche Gewichtung, Dedupe und Subagent-Erkennung. Das Fenster ist standardmäßig so lang wie das der
Baseline (`window_days`, 14), damit gleich lange Zeiträume verglichen werden; `--days N` ändert das (gleiche Prüfung
wie bei den anderen Kommandos). `--limit`, `--project`, `--branch`, `--baseline` und `--force` gehen nicht dazu
(Parserfehler, Exit 2): Die Baseline umfasst alle Projekte, ein gefilterter Vergleich wäre schief.

Ohne `--json` eine Tabelle je Rolle (Hauptsitzung, Subagenten) mit einer Zeile „gesamt“ und einer je Modellfamilie.
JSON, dasselbe liefert das MCP-Werkzeug `baseline_compare` (Eingabe `days`):

| Feld | Bedeutung |
|---|---|
| `status` | `ok`, `no_baseline` (keine `baseline.json`) oder `invalid_baseline` (Datei unlesbar oder unvollständig); dann steht nur dieses Feld da, das Kommando endet mit Exit 1 |
| `baseline`, `current` | `generated_at`, `since`, `window_days` der beiden Fenster |
| `roles.main`, `roles.subagent` | `before`, `now` (Anteil an allen gewichteten Tokens, 0 bis 1, wie in der Baseline), `diff_pp` (Differenz in Prozentpunkten, auf 2 Stellen gerundet) und `families` |
| `roles.<rolle>.families.<familie>` | `before`, `now`, `diff_pp` je Familie; eine Familie, die nur auf einer Seite vorkommt, steht auf der anderen mit 0 |

## `mcp`: Server für Agenten

Nur lesender MCP-Server auf stdio, JSON-RPC 2.0 je Zeile, handgeschrieben mit der Standardbibliothek (ein MCP-SDK
bräuchte Python 3.10, der Installer sichert nur 3.9 zu). Jedes Werkzeug liefert dasselbe JSON wie das passende
Kommando:

| Werkzeug | wie |
|---|---|
| `budget_status` | `budget --json` |
| `rhythm` | Feld `rhythm` von `json` |
| `costs` | `costs --json [--limit N] [--project PFAD] [--branch BRANCH]` |
| `baseline_compare` | `costs --compare-baseline --json [--days N]` |
| `guard_stats` | `guard-stats --json [--days N]` |
| `reserve` | `budget --reserve N --json` bzw. `--reserve-like BRANCH --json` |

`reserve` verlangt genau eines von `reserve` und `branch`; ungültige Eingaben kommen als Fehler (`isError`) zurück. `guard_stats` liefert ohne Starts überall 0, `rhythm` kommt auch ohne aktuellen Stand.
`budget_status` und `reserve` erneuern
wie `budget --json` den Cache `budget.json`, wenn er veraltet ist; sonst ändert der Server nichts. Die Lesart für Agenten
steht im Skill `skills/tokentempo/SKILL.md`, eine Kurzfassung schickt der Server bei `initialize` mit
(`instructions`). Wozu jedes Werkzeug dient, seine Eingaben und Beispiele: [mcp.md](mcp.md). Registrierung: [installation.md](installation.md).

### `rhythm`: Felder

`null`, solange es weder eigene Messwerte noch Session-Logs gibt. Sonst ein Objekt:

| Feld | Bedeutung |
|---|---|
| `matrix` | 7 × 24 Zahlen, `matrix[wochentag][stunde]`, Montag = 0, Stunden in Ortszeit |
| `days` | Zahl der Kalendertage mit Daten, auf denen die Matrix beruht |
| `source` | fehlt bei eigenen Messwerten; `"logs"`, wenn der Rhythmus aus den Session-Logs geschätzt ist |

Ohne `source` ist eine Zelle der mittlere Anstieg des Wochenverbrauchs in Prozentpunkten in dieser Stunde (auf zwei Nachkommastellen gerundet), je
Woche gemittelt über die gespeicherten Messwerte (bis zu 70 Tage). Diese Quelle gilt, sobald sie 14 Tage
abdeckt; vorher nimmt tokentempo die Schätzung aus den Logs, falls es welche gibt. Mit `source: "logs"` ist eine
Zelle die summierte Aktivität dieser Stunde in relativen Einheiten (ganze Zahl). Dann sind nur Zellen untereinander
vergleichbar, nicht mit Prozentpunkten.

### Feld `costs` in `json`

`json` enthält unter `costs` den kompakten Kostenbericht der letzten 7 Tage mit höchstens 5 Einträgen je Liste, also
dasselbe Objekt wie `costs --json --days 7 --limit 5` (Schema oben, mit `features_total`/`features_omitted` und
`roles_total`/`roles_omitted` für das, was die Kappung weglässt). Es ist derselbe Bericht wie im Abschnitt „Kosten“ der
Detailansicht, mit denselben Summen (Projektpfad, Branch, Rolle, Modellfamilie, Tokens, kein Nachrichtentext). Der
Bericht liegt 15 Minuten in `costs-cache.json`; innerhalb dieser Zeit liest `json` die Verläufe nicht neu, die Kosten
hinken dann bis zu 15 Minuten nach. Scheitert der Bericht (Verläufe oder Cache nicht les- oder schreibbar), steht
`"costs": null`. Gemessen auf einer Kopie der echten Daten: kalter Cache 3,4 bis 6,2 s, warmer Cache 0,06 s je Aufruf.

## `guard-stats`: Rückblick auf die Bremse

Zählt aus `guard-log.jsonl`, wie oft die Bremse bei Subagent-Starts nichts tat, einen Hinweis gab oder nachfragte,
je angeforderter Modellfamilie und je Stufe (`level`) beim Start. Fenster: `--days N` (Standard 7, höchstens 35, so lange hält
das Log; Bruchteile erlaubt, ungültige Werte sind ein Parserfehler). Ohne `--json` eine kurze Tabelle (Sprache nach
der Einstellung `language`), mit `--json` das Schema unten. Liest nur `ts`, `decision`, `family` und `level` jeder
Zeile, nie Auftragstext, Sitzung oder Typ. Dasselbe Objekt liefern das MCP-Werkzeug `guard_stats` (Eingabe `days`),
das Feld `guard_stats` von `json` (Fenster 7 Tage) und der Abschnitt „Bremse“ der Detailansicht.

| Feld | Bedeutung |
|---|---|
| `version` | Schema, 2 |
| `window_days`, `max_days` | Länge des Fensters und größtes erlaubtes Fenster (35) |
| `oldest_ts` | Zeit des ältesten gezählten Starts im Fenster (Unix-Sekunden); `null` ohne Start |
| `starts` | Zahl der Starts im Fenster |
| `decisions` | Starts je Entscheidung, immer alle fünf Schlüssel: `none` (nichts), `hint` (Hinweis), `ask` (Rückfrage), `ask_unattended` (Rückfrage ohne Dialog, die als Hinweis ausging), `missing` (Feld fehlt in der Zeile) |
| `families` | Starts je angeforderter Modellfamilie (`family`; `unknown` heißt: Modell nicht ermittelbar) |
| `levels` | Starts je Stufe im engsten Fenster beim Start (`level`; `unknown` heißt: Budget unbekannt, `missing`: Feld fehlt in der Zeile) |
| `decision_by_family` | Entscheidung × Familie; nur Entscheidungen mit mindestens einem Start |

Zeilen aus der Zeit vor dem Feld `decision` zählen unter `missing`, ebenso ein fehlender Wert für `family` oder
`level`. `missing` und das echte `unknown` bleiben getrennt. Zählt `decisions.missing` noch, stammt es aus Zeilen vor der Umstellung; nach 35 Tagen ist es verschwunden.
`family` ist die angeforderte Familie (was die Bremse sah), nicht die, in der der Subagent lief.

Die Zahlen decken nur die Zeit seit dem ältesten Eintrag ab: Das Log hielt bis zur Umstellung nur 7 Tage und führt die
Entscheidung erst seit ihrer Einführung. `window_days` ist das angefragte Fenster, nicht die Abdeckung; die Abdeckung
beginnt bei `oldest_ts`.

## `benchmark`: wie genau hätte jede Regel getroffen

Rechnet auf den gemessenen Wochen und den Session-Logs nach, wie gut jede Regel der Wochenprognose zu den Stunden 24
bis 156 getroffen hätte, ohne Blick nach vorn (Verfahren: [prognose.md](prognose.md)). Ohne `--json` eine Tabelle
(Sprache nach der Einstellung `language`) mit Fehler je Kandidat und Tag der Prognose, Abdeckung des oberen Rands je
Starttag (Tag 0 bis 6), Fehler nach Abstand, Hinweis und Sprunganteil; mit `--json` das Objekt unten. Keine
Zeitgrenze, auf echten Daten unter einer Sekunde. Der Sammler schreibt dasselbe Objekt einmal am Tag nach
`benchmark.json` im Datenordner, nur Zahlen. Neue Felder sind optional, ein Leser ignoriert Unbekanntes.

| Feld | Bedeutung |
|---|---|
| `bench_version` | Version von Fallbildung und Fehlermaß, 1; die Prognose liest nur diese Version |
| `generated_at` | Zeit der Rechnung (Unix-Sekunden); die Prognose verwirft Dateien, die mehr als 48 Stunden zurückliegen |
| `by_distance` | je Abstand `"1"` bis `"7"` (ganze Tage zwischen Start- und Zielstunde, nur Abstände mit Fällen): `e` mittlerer Fehler in Punkten, `n` Zahl der Starttage; nur diese beiden Felder liest `error_for_day`, ein fehlender Abstand heißt `n` = 0 |
| `candidates` | je Kandidat `blend`, `share`, `amount`, `linear`, `previous_end`, `mean_end`: `by_day` (6 Werte, Tag 1 bis 6 = Stunde ÷ 24, mittlerer Fehler in Prozent des Endstands), `by_week` (Reset-Zeit als Text, mittlerer Fehler der Woche) und bei `blend`, `share`, `amount`, `linear` zusätzlich `by_day_log` (nur Log-Wochen) |
| `coverage_by_day` | 7 Werte für Starttag 0 bis 6: Anteil der Fälle, deren gemessener Wert unter dem oberen Rand lag; `null` ohne Fälle |
| `skipped` | Fälle ohne Vergleichswochen (Mischung nicht berechenbar) |
| `hint` | `null` oder `{beta, gain, weeks}`: ein anderes β senkt den mittleren Fehler zum Wochenende über mindestens 4 gemessene Wochen um mehr als 2 Punkte |
| `jump_share` | `total` und `by_week`: Anteil des Verbrauchs, der in Sprüngen von mindestens 2 Punkten zwischen zwei Messungen kam (obere Schätzung für Verbrauch außerhalb von Claude Code) |
| `first_day_by_hour` | 24 Einträge für Stunde 1 bis 24 der Woche: `h`, `e` (mittlerer Fehler der Prognose in Prozent des Endstands, `null` ohne Wert), `n` (Wochen mit Wert), `of` (bewertete Wochen); Wert einer Woche ist die Mischung mit Boden wie in der Prognose (ohne Verbrauch kein Wert); der Anteil-Wert gilt nur ohne vergleichbare Wochen und ab 10 % der Wochenzeit (ab Stunde 17). Die Prognose liest das Feld nicht |

```json
{"bench_version": 1, "generated_at": 1796835600,
 "by_distance": {"1": {"e": 1.4, "n": 7}, "2": {"e": 2.9, "n": 6}},
 "candidates": {"blend": {"by_day": [41.0, 17.2], "by_week": {"1796230800": 6.1}}},
 "coverage_by_day": [0.83, 0.9], "skipped": 3, "hint": null,
 "jump_share": {"total": 0.0, "by_week": {"1796230800": 0.0}}}
```

Das Beispiel kürzt die Listen. Der Sammler schreibt außerdem `bench_day` (lokaler Tag des letzten Versuchs, vor dem
Lauf gesetzt), bei einem Fehler `bench_error` und bei mehr als 5 Sekunden Laufzeit `bench_slow` (das Ergebnis wird
dann verworfen) in `collector.json`.

## `doctor`: Einrichtung prüfen

Prüft, ob alles verdrahtet ist, was das Budget für Agenten braucht, und schreibt nichts (höchstens legt es, wie jedes Kommando, den leeren Datenordner an). Je Punkt steht ok, Warnung oder
Fehler, bei Warnung und Fehler dazu ein Satz, was zu tun ist. Exit-Code 0 bei ok und Warnungen, 1 bei mindestens einem
Fehler. Ohne `--json` eine Tabelle (Sprache nach der Einstellung `language`), mit `--json` ein Objekt mit `version`,
`status` (der schlechteste Wert) und `checks` (je Punkt `id`, `status`, `code`, `message`, bei Warnung und Fehler `fix`). Kann ein Punkt seine Dateien nicht lesen (Rechte, unbrauchbarer Inhalt), steht er auf Fehler mit `code` `unreadable` und einem allgemeinen Text ohne Inhalt der Datei; die anderen Punkte laufen weiter.

| `id` | Geprüft | Fehler | Warnung |
|---|---|---|---|
| `hook` | `hooks.PreToolUse` in `settings.json` hat einen Eintrag mit Matcher `Agent`, der `tokentempo guard` mit dem Pfad des installierten Programms aufruft (ein Matcher `*` zählt nicht) | `settings.json` fehlt oder ist unlesbar, kein solcher Hook, Programm fehlt oder ist nicht ausführbar | Hook ruft einen anderen Pfad auf |
| `permission` | `permissions.allow` enthält `budget --json` des Programms | | fehlt |
| `mcp` | `mcpServers.tokentempo` in `~/.claude.json` (Bereich `user` oder `project`) | | nicht registriert |
| `guard` | `agent_guard_enabled` | | aus (Absicht, deshalb keine Fehlermeldung) |
| `budget` | `budget.json` vorhanden und frisch (`stale_after_minutes`) | | fehlt oder veraltet |
| `statusline` | `statusLine.command` ruft tokentempo auf (eine verkettete frühere Statusline steht in `config.json`) | | ruft es nicht auf |
| `skill` | `skills/tokentempo` im Claude-Ordner ist ein gültiger Link | | fehlt oder zeigt ins Leere |
| `log` | Zeitpunkt des letzten Eintrags in `guard-log.jsonl` | | Hook eingetragen und Bremse an, aber kein Eintrag seit der letzten Änderung von `settings.json` |

Ordner `~/.claude` und `~/.claude.json` folgen `CLAUDE_CONFIG_DIR`. Die Warnung beim Log heißt: Ein neu eingetragener
Hook wirkt erst in neu gestarteten Claude-Code-Sitzungen; eine Sitzung, die vorher lief, startet Subagenten ohne Bremse.

## `guard`: Bremse für Subagenten

Liest das Hook-JSON von Claude Code (PreToolUse, Werkzeug `Agent`) von stdin und gibt nichts, einen Hinweis
(`additionalContext`) oder eine Rückfrage (`permissionDecision: ask`) aus. Es setzt nie ein Modell und verbietet
nie. Jeder Fehler endet still mit Exit 0, auch eine kaputte Installation.

| Lage im engsten Fenster | Wirkung |
|---|---|
| unbekannt, Woche noch zu früh, oder `agent_guard_enabled` aus | nichts (in einer frühen Woche zählt nur ein erreichtes Limit) |
| Prognose ≥ 90 %, nicht knapp | Hinweis |
| knapp und (teures Modell oder schon `agent_parallel_threshold` Subagenten laufen) | Rückfrage |
| knapp, sonst | Hinweis |
| ein Fenster am Limit | Rückfrage mit Begründung |

**Teures Modell:** jede ermittelte Familie außer `haiku` und `sonnet`, also `opus`, `fable` und `other` (eine fremde
oder neue Modell-ID). Ist das Modell nicht ermittelbar (`unknown`), wirken nur Limit und Zahl paralleler Läufe.
Die Bremse hängt bewusst nicht von `decision_allowed` ab: Sie richtet sich nach dem knapperen Fenster, und ein
erreichtes Limit oder eine knappe Lage fragt auch bei geringer Konfidenz.

Ohne Dialog (`claude -p`) wird aus der Rückfrage ein Hinweis mit der Aufforderung, vor dem Start nachzufragen.

**Modell des Starts:** `model` im Aufruf, sonst `model:` aus der Rollendatei (erst `.claude/agents/<typ>.md` im
Projektordner aus `CLAUDE_PROJECT_DIR`, dann `~/.claude/agents/<typ>.md`), sonst eingebaute Typen (`Explore` = Haiku; `general-purpose`, `Plan`,
`claude-code-guide` erben). Erben heißt: Modell der Hauptsitzung, letzter Eintrag im Transkript außer
`<synthetic>`. Bleibt es offen (etwa Plugin-Typen), wirken nur Limit und parallele Läufe.

**Laufende Subagenten:** `subagents/agent-*.meta.json` der Sitzung ohne `finished: true`, deren Transkript in den
letzten 10 Minuten geschrieben wurde, plus Starts aus `guard-log.jsonl` der letzten 60 Sekunden ohne
`meta.json`. Zählen, Entscheiden und Anhängen laufen in einem Abschnitt unter einer Dateisperre, damit parallele Starts
einer Nachricht einander sehen; die Zeile eines Starts entsteht erst mit der Entscheidung und trägt sie als `decision`.
`guard-log.jsonl` hält 35 Tage (Zeit, Sitzung, `toolUseId`, Typ, Modell, Familie, `level`, Faktor, Entscheidung).

### Gemessen für die Bremse

Claude Code 2.1.333, 30.11.2026, je Zeile ein Lauf mit einem Test-Hook in einem Wegwerf-Verzeichnis.

| Frage | Ergebnis |
|---|---|
| `ask` bei `bypassPermissions`, interaktiv | Dialog erscheint mit der Begründung („Hook PreToolUse:Agent requires confirmation …“), Optionen Ja / Ja und nicht mehr fragen / Nein |
| `ask` in `claude -p` (auch mit `bypassPermissions`) | kein Dialog, der Start wird abgelehnt; das Modell sieht die Begründung |
| Erkennbar ohne Dialog? | Hook-Umgebung: `CLAUDE_CODE_SESSION_ATTENDED=0` und `CLAUDE_CODE_ENTRYPOINT=sdk-cli` in `claude -p`, interaktiv `1` und `cli`. Die Bremse prüft `CLAUDE_CODE_SESSION_ATTENDED` |
| `additionalContext` aus PreToolUse | kommt beim Modell an, der Agent startet normal |
| Projekt- vor Nutzer-Rollendatei | Projektdatei gewinnt: `.claude/agents/locate.md` im Projekt überdeckte `~/.claude/agents/locate.md` (Antwort und Modell aus der Projektdatei) |
| OMP über die Bridge | die Bridge reicht nur Bash, eval, Write und Edit an feste Hooks weiter, kein Agent-Ereignis: unter OMP läuft die Bremse nicht. Bekommt die Bridge eine Zuordnung, zählt das Modell als unbekannt: Dann wirken nur das Limit und die Zahl paralleler Läufe |
