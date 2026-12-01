# Kommandozeile

Alle Aufrufe laufen über `bin/tokentempo` im Datenordner (`~/Library/Application Support/tokentempo/`). Jedes
Kommando zeigt mit `--help` seine Optionen.

| Kommando | Wer ruft es auf | Was es tut |
|---|---|---|
| `statusline` | Claude Code nach jeder Antwort | liest das Statusline-JSON von stdin, speichert die Limits, aktualisiert `budget.json`, gibt die Statusline-Zeile aus |
| `collect [--force]` | launchd alle 15 Minuten | Ausweichweg, wenn die Statusline länger nichts geliefert hat |
| `menu` | SwiftBar | Menü für die Menüleiste |
| `json` | Desktop-App | alle Daten als JSON, darunter `guard_stats` (Bremse) und `costs` (Kosten), siehe `guard-stats` und `costs` unten |
| `bootstrap [--force]` | Installer, Sammler | Startverlauf aus den Session-Logs |
| `detail [--open]` | SwiftBar, von Hand | HTML-Detailseite |
| `config KEY VALUE` | von Hand | Einstellung ändern, siehe [einstellungen.md](einstellungen.md) |
| `budget --json` | Agenten, Hooks, Director-Regel | Budgetlage für Agenten (Schema unten) |
| `budget --reserve PROZENT [--json]` | Agenten über MCP, von Hand | Wochenfaktor nach einem geplanten Verbrauch (unten) |
| `budget --reserve-like BRANCH [--project PFAD] [--days N] [--json]` | Agenten über MCP, von Hand | wie `--reserve`, Anteil aus den Tokens eines Feature-Branches geschätzt (unten) |
| `costs [--json] [--days N] [--limit N] [--project PFAD] [--branch BRANCH]` | von Hand, Agenten über MCP | Kosten je Projekt, Branch und Rolle, kompakt (unten) |
| `costs --baseline [--force]` | von Hand, einmal vor der Steuerung | Ausgangsstand der Modellanteile (unten) |
| `costs --compare-baseline [--days N] [--json]` | von Hand, Agenten über MCP | Modellanteile jetzt neben der Baseline (unten) |
| `guard-stats [--days N] [--json]` | von Hand, Agenten über MCP | Rückblick auf die Bremse: Starts je Entscheidung, Familie und Lage (unten) |
| `doctor [--json]` | von Hand, nach dem Einrichten | prüft die Einrichtung je Punkt mit ok, Warnung oder Fehler (unten) |
| `mcp` | Claude Code (MCP-Registrierung) | nur lesender MCP-Server auf stdio (unten) |
| `guard` | Claude Code (PreToolUse-Hook für `Agent`) | Bremse: Hinweis oder Rückfrage, wenn das Budget knapp ist (unten) |

## `budget --json`: Vertrag für Agenten

Gibt den Inhalt von `budget.json` aus, wenn dessen Beobachtung frisch ist, sonst rechnet es aus dem gespeicherten
Stand neu. Exit-Code immer 0. Felder ändern sich nur mit einer neuen `version`.

Ohne Daten oder mit veralteter Beobachtung (älter als `stale_after_minutes`):

```json
{"version": 1, "status": "unknown"}
```

In diesem Fall kommen nur `version` und `status` (dazu `observed_at`, wenn bekannt); `decision_allowed` und `upgrade_allowed` fehlen. Fehlend heißt: keine Entscheidung. Wer liest, greift bei `unknown` nicht ein.

Mit Daten:

```json
{
  "version": 1,
  "written_at": 1796071800,
  "observed_at": 1796071626,
  "status": "ok",
  "plan": "Max 20x",
  "tightest": "week",
  "decision_allowed": true,
  "upgrade_allowed": false,
  "windows": {
    "week": {"used_pct": 67.0, "forecast_pct": 99.5, "factor": 1.016, "lage": "onpace", "hint": true,
             "reset_at": 1796330340, "elapsed_pct": 73.0, "confidence": 0.67, "accuracy": null, "limit_at": null},
    "five": null
  }
}
```

| Feld | Bedeutung |
|---|---|
| `version` | Schema-Version, derzeit 1 |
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
| `factor` | was noch ins Limit passt ÷ erwarteter Restverbrauch; `null`, wenn nichts mehr erwartet wird |
| `lage` | `early`, `room`, `onpace`, `ease`, `limited`, mit Hysterese (siehe [prognose.md](prognose.md)) |
| `hint` | Prognose ≥ 90 %, mit 2 Punkten Hysterese |
| `reset_at` | Reset des Fensters (Unix-Sekunden) |
| `elapsed_pct` | verstrichene Zeit des Fensters in Prozent |
| `confidence` | Konfidenz der Prognose (0 bis 1); im 5-h-Fenster immer 0 |
| `accuracy` | mittlerer Backtest-Fehler in Prozentpunkten, erst ab 5 beobachteten Wochen, sonst `null` |
| `limit_at` | voraussichtlicher Zeitpunkt des Limits (Unix-Sekunden, Schätzung, Quelle wie `limit_at` in `json`); `null` bei `early`, bei `limited` (Limit schon erreicht) und wenn er nach `reset_at` läge |

Geschrieben wird `budget.json` von `statusline`, `collect`, `json`, `budget` (auch mit `--reserve` und `--reserve-like`)
und den MCP-Werkzeugen `budget_status` und `reserve`, unter einer Dateisperre und
atomar, nur wenn sich `status`, `tightest`, eines der Flags, `lage`, `hint`, `used_pct` oder `forecast_pct`
(ganze Prozent) ändert (`limit_at` löst kein Schreiben aus), sonst höchstens alle 5 Minuten. Die Statusline rechnet die Prognose nur neu, wenn sich der
Stand geändert hat oder die Datei älter als 5 Minuten ist.

## `budget --reserve` und `--reserve-like`: Faktor nach einem Verbrauch

`--reserve PROZENT` nennt den Wochenfaktor, der bliebe, wenn `PROZENT` Prozentpunkte des Wochenlimits verbraucht
wären (Zahl von 0 bis 100, sonst Parserfehler). Gerechnet wird wie beim Faktor der Budgetlage (`pace_factor`):
Verbrauch und Prognose steigen um den Anteil, der erwartete Restverbrauch bleibt. Grundlage ist die Wochenzeile von
`budget.json`.

`--reserve-like BRANCH` schätzt den Anteil aus den gewichteten Tokens des Branches im Kosten-Bericht (gleiche
Gewichtung wie `costs`): Branch-Tokens ÷ Tokens einer typischen Woche × Prozent des Limits, das diese Woche
verbrauchte (Kalibrierung wie bei der Prognose, `forecast.estimate_log_weeks`, Median über die rekonstruierten
Vorwochen). Die Ausgabe ist immer eine grobe Schätzung (`"estimate": true`, Satz „grobe Schätzung“). Gemessene
Features sind Branch-Posten (`kind` `feature`) mit Tokens im Fenster, in allen Projekten; „ohne Feature“ und „ohne
Branch“ zählen nicht. Unter 5 gibt es keinen Zahlenwert („keine Grundlage“). Kommt der Branch in mehreren Projekten
vor, gilt das Projekt, das das Arbeitsverzeichnis enthält (oder darin liegt); mit `--project PFAD` ist es
ausdrücklich. Ein Projekt umfasst seine Unterordner und Worktrees, deren Tokens werden summiert. Findet sich keins
davon, steht `ambiguous`. Das Fenster ist 14 Tage (`--days N`); das Lesen der Logs braucht rund 6 s je 14 Tage.

Ohne `--json` kommt ein kurzer Text, mit `--json` ein Objekt: die gemeinsamen Felder immer, die Felder „nur mit
Branch“ nur bei `--reserve-like`. `budget` allein gibt immer JSON aus. Das MCP-Werkzeug `reserve` liefert dasselbe
Objekt. `project` und `days` gehören nur zu `--reserve-like`: Mit festem Anteil sind sie ein Fehler (Parserfehler
bei der CLI, `isError` beim MCP-Werkzeug). Ohne gültiges Budget steht im Text „Budget unbekannt“. Der Text folgt der Einstellung `language`; `note` im JSON bleibt deutsch.

`reserve_pct` kann bei `--reserve-like` über 100 liegen, wenn der Branch mehr verbraucht hat, als eine typische Woche
hergibt. Der Wert wird nicht gekappt; der Faktor ist dann 0.

| Feld | Bedeutung |
|---|---|
| `version` | Schemaversion, 1 |
| `status` | `ok`; `unknown` (kein frisches Budget); nur mit Branch: `no_basis` (unter 5 gemessene Features), `no_calibration` (keine Vorwochen mit Aktivität in den Session-Logs), `branch_not_found` (im Fenster oder Projekt), `ambiguous` (mehrere Projekte, keins gewählt) |
| `estimate` | `true` bei `--reserve-like`, sonst `false` |
| `reserve_pct` | Anteil am Wochenlimit in Prozentpunkten, `null` ohne Wert |
| `factor` | Wochenfaktor nach dem Verbrauch, `null` ohne Wert (kein Budget, kein Anteil, Lage `early`, kein erwarteter Restverbrauch) |
| `factor_now` | aktueller Wochenfaktor, `lage` und `decision_allowed` der Wochenzeile (Lesart wie bei `budget`) |
| `note` | nur mit Branch: „grobe Schätzung“, bei fehlendem Wert der Grund („keine Grundlage“ usw.) |
| `branch`, `projects` | nur mit Branch: gesuchter Branch und die gefundenen Projekte |
| `features_measured`, `min_features` | nur mit Branch: Zahl der gemessenen Features im Fenster und die Mindestzahl (5) |
| `feature_tokens` | nur mit Branch: gewichtete Tokens des Branches |
| `typical_week_tokens`, `typical_week_pct` | nur mit Branch: gewichtete Tokens und Limit-Prozent der typischen Woche |
| `window_days` | nur mit Branch: Länge des Fensters |

## `costs`: Kosten je Feature und Rolle

Summiert die Tokens der Session-Logs je Projekt (`cwd`) und Git-Branch, getrennt nach Modellfamilie und
Hauptsitzung gegen Subagenten, dazu je Rolle und Modellfamilie. Ohne Option zwei Tabellen (Sprache nach der Einstellung `language`, Dezimalkomma im Deutschen), mit `--json` das Schema
unten (feste Feldnamen und Werte, auch „ohne Feature“, in jeder Sprache). Zeitraum: die letzten `--days N` Tage (Standard 14, wie bei `--baseline`; Bruchteile erlaubt). Liest nur
Zeitstempel, Token-Zahlen, Modell, Branch, Projektpfad und aus `meta.json` nur `agentType` und `toolUseId`, aus
`guard-log.jsonl` nur `toolUseId`, `subagent_type`, `family`, `lage` und `factor`. Nachrichtentext und Auftragstext (`description`)
werden nie gelesen oder ausgegeben. Gewichtung, Dedupe und Subagent-Erkennung wie bei `--baseline`.

Branches `main`, `master` und `HEAD` laufen unter dem Posten „ohne Feature“, Einträge ohne Branch unter „ohne
Branch“. Die Rolle eines Subagenten kommt aus `agentType` seiner `meta.json`, ersatzweise aus `subagent_type` des
Starts im `guard-log` (Verbindung über `toolUseId`); ohne beides heißt sie `unbekannt`. Die Modellfamilie ist die
tatsächlich gelaufene aus dem Transkript, nicht die angeforderte.

| Feld | Bedeutung |
|---|---|
| `generated_at`, `since`, `window_days`, `files` | wie bei `--baseline` |
| `total_weighted`, `raw` | Summen über alles: gewichtet und roh je Token-Art |
| `families.<familie>` | Summe je Modellfamilie (`weighted`, `raw`), über alle Posten |
| `main`, `subagent` | Summe je Hauptsitzung und Subagenten (`weighted`, `raw`), über alle Posten; darin `families` mit denselben Summen je Modellfamilie |
| `limit`, `filter` | die angewendete Kürzung und die Filter (`project`, `branch`, je `null` ohne Filter) |
| `features_total`, `features_omitted` | Zahl aller Feature-Posten und wie viele wegen `limit` fehlen |
| `roles_total`, `roles_omitted` | dasselbe für `roles[]` |
| `features[]` | je Projekt und Branch, absteigend nach `weighted` |
| `features[].project` | Arbeitsverzeichnis der Sitzung (`cwd`), `null` wenn unbekannt |
| `features[].feature` | Branchname, „ohne Feature“ oder „ohne Branch“ |
| `features[].kind` | `feature`, `no_feature` oder `no_branch` (stabil, anders als `feature`) |
| `features[].weighted`, `raw` | Summe des Postens |
| `features[].main`, `.subagent` | `weighted`, `raw` und `families.<familie>` mit `weighted` und `raw` |
| `roles[]` | je Rolle und Modellfamilie (nur Subagenten), absteigend nach `weighted` |
| `roles[].role`, `.family` | `agentType` (oder `unbekannt`) und `opus`, `sonnet`, `haiku`, `fable`, `other`, `unknown` |
| `roles[].agents` | Zahl der Subagenten-Transkripte |
| `roles[].weighted`, `raw` | Summe der Rolle in dieser Familie |
| `roles[].lagen` | Zahl der Läufe je Lage beim Start (`lage` aus dem `guard-log`), leer ohne Eintrag |
| `roles[].requested` | Zahl der Läufe je angeforderter Modellfamilie (`family` aus dem `guard-log`), zum Vergleich mit `family` (gelaufen); leer ohne Eintrag |
| `roles[].factor_median` | Median von `factor` (Verbrauchsfaktor der engsten Grenze beim Start) über die Starts mit Zahl, `null` ohne Wert |

### Kompakte Ausgabe

Ohne Angabe zeigt `costs` die größten `--limit` (Standard 10, `0` = alle) Posten je Liste (`features[]` und
`roles[]`, nach `weighted`). Die Summen (`total_weighted`, `raw`, `families`, `main`, `subagent`) bleiben die über
alle Posten; `features_omitted` und `roles_omitted` sagen, wie viele fehlen. Die Tabelle schreibt dann
„+N weitere“ unter die Liste. Anlass: Mit 263 Features und 29 Rollen waren es 217.594 Zeichen, mehr als Claude
Code von einem MCP-Werkzeug anhängt. Mit Standardwerten gegen echte Logs sind es jetzt rund 16.000 Zeichen.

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
  `lagen`, `requested` und `factor_median` nur die letzten 35 Tage ab; ältere Läufe haben dort keinen Eintrag, die
  Rolle kommt dann allein aus `meta.json`.
- Ein Subagent, dessen Transkript Antworten zweier Modellfamilien enthält, wird in beiden Zeilen von `roles[]`
  gezählt (`agents`, `lagen`, `requested`, `factor_median`); die Tokens sind dabei auf die Zeilen verteilt.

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

| Werkzeug | Inhalt | wie |
|---|---|---|
| `budget_status` | Budgetlage für Agenten | `budget --json` |
| `rhythm` | Wochenrhythmus (Heatmap-Daten), auch ohne aktuellen Stand; `null` ohne Daten | Feld `rhythm` von `json` |
| `costs` | Kosten je Projekt, Branch und Rolle der letzten 14 Tage, kompakt; Eingabe `limit`, `project`, `branch` (alle optional) | `costs --json [--limit N] [--project PFAD] [--branch BRANCH]` |
| `baseline_compare` | Modellanteile jetzt neben der Baseline (Eingabe `days`, Standard: Fenster der Baseline); ohne brauchbare Baseline `status` `no_baseline` oder `invalid_baseline` | `costs --compare-baseline --json [--days N]` |
| `guard_stats` | Rückblick auf die Bremse der letzten 7 Tage (Eingabe `days`, höchstens 35); ohne Starts steht überall 0 | `guard-stats --json [--days N]` |
| `reserve` | Wochenfaktor nach einem Verbrauch; Eingabe `reserve` (Prozentpunkte) oder `branch` (mit optional `project`, `days`) | `budget --reserve N --json` bzw. `--reserve-like BRANCH --json` |

`reserve` verlangt genau eines von `reserve` und `branch`; ungültige Eingaben kommen als Fehler (`isError`) zurück.
`budget_status` und `reserve` erneuern
wie `budget --json` den Cache `budget.json`, wenn er veraltet ist; sonst ändert der Server nichts. Die Lesart für Agenten
steht im Skill `skills/tokentempo/SKILL.md`, eine Kurzfassung schickt der Server bei `initialize` mit
(`instructions`). Registrierung: [installation.md](installation.md).

### Wozu die Werkzeuge dienen

Der Server beantwortet einem Agenten Fragen, die er sonst nur schätzen könnte. Jede Antwort ist ein Hinweis, keine
Vorschrift. Ob die Budgetlage eine Entscheidung ändern darf, sagt `decision_allowed`.

- **`budget_status`:** vor einer Modellwahl oder dem Start weiterer Subagenten. Beispiel: Ein Auftrag erlaubt
  `Stufe: sonnet|opus`. Der Director nimmt `opus` nur, wenn die Woche `room` meldet und `upgrade_allowed` gesetzt
  ist, und bei `ease` den günstigeren Wert.
- **`reserve`:** bevor eine große Arbeit beginnt. Beispiel: „Passt ein Feature wie `feature/x` noch in diese
  Woche?“ `branch` schätzt den Anteil aus dem Verbrauch dieses Branches. `reserve` mit festen Prozentpunkten
  prüft eine eigene Annahme.
- **`costs`:** nach einer Arbeit oder für einen Rückblick. Beispiel: „Welche Rolle und welche Modellfamilie haben
  in `feature/x` die meisten Tokens verbraucht?“ Mit `project` und `branch` eingegrenzt, ohne Eingabe die größten
  Posten der letzten 14 Tage.
- **`guard_stats`:** für den Rückblick auf die Steuerung. Beispiel: „Wie oft hat die Bremse in den letzten 4 Wochen
  nachgefragt, und bei welcher Modellfamilie?“ `days` bis 35.
- **`rhythm`:** um Arbeit zeitlich zu planen. Beispiel: „Wann bin ich in der Woche gewöhnlich wenig aktiv?“ Ein
  langer Lauf passt dann in eine ruhige Stunde, statt mit der eigenen Spitze zusammenzufallen.

### `rhythm`: Felder

`null`, solange es weder eigene Messwerte noch Session-Logs gibt. Sonst ein Objekt:

| Feld | Bedeutung |
|---|---|
| `matrix` | 7 × 24 Zahlen, `matrix[wochentag][stunde]`, Montag = 0, Stunden in Ortszeit |
| `days` | Zahl der Kalendertage mit Daten, auf denen die Matrix beruht |
| `source` | fehlt bei eigenen Messwerten; `"logs"`, wenn der Rhythmus aus den Session-Logs geschätzt ist |

Ohne `source` ist eine Zelle der mittlere Anstieg des Wochenverbrauchs in Prozentpunkten in dieser Stunde, je
Woche gemittelt über die gespeicherten Messwerte (bis zu 70 Tage). Diese Quelle gilt, sobald sie 14 Tage
abdeckt; vorher nimmt tokentempo die Schätzung aus den Logs, falls es welche gibt. Mit `source: "logs"` ist eine
Zelle die summierte Aktivität dieser Stunde in relativen Einheiten. Dann sind nur Zellen untereinander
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
je angeforderter Modellfamilie und je Lage beim Start. Fenster: `--days N` (Standard 7, höchstens 35, so lange hält
das Log; Bruchteile erlaubt, ungültige Werte sind ein Parserfehler). Ohne `--json` eine kurze Tabelle (Sprache nach
der Einstellung `language`), mit `--json` das Schema unten. Liest nur `ts`, `decision`, `family` und `lage` jeder
Zeile, nie Auftragstext, Sitzung oder Typ. Dasselbe Objekt liefern das MCP-Werkzeug `guard_stats` (Eingabe `days`),
das Feld `guard_stats` von `json` (Fenster 7 Tage) und der Abschnitt „Bremse“ der Detailansicht.

| Feld | Bedeutung |
|---|---|
| `version` | Schema, 1 |
| `window_days`, `max_days` | Länge des Fensters und größtes erlaubtes Fenster (35) |
| `oldest_ts` | Zeit des ältesten gezählten Starts im Fenster (Unix-Sekunden); `null` ohne Start |
| `starts` | Zahl der Starts im Fenster |
| `decisions` | Starts je Entscheidung, immer alle fünf Schlüssel: `none` (nichts), `hint` (Hinweis), `ask` (Rückfrage), `ask_unattended` (Rückfrage ohne Dialog, die als Hinweis ausging), `unbekannt` |
| `families` | Starts je angeforderter Modellfamilie (`family`; `unknown` heißt: Modell nicht ermittelbar) |
| `lagen` | Starts je Lage im engsten Fenster beim Start (`lage`; auch `unknown` für ein unbekanntes Budget) |
| `decision_by_family` | Entscheidung × Familie; nur Entscheidungen mit mindestens einem Start |

Zeilen aus der Zeit vor dem Feld `decision` zählen unter `unbekannt`, ebenso ein fehlender Wert für `family` oder
`lage`. Zählt `decisions.unbekannt` noch, stammt es aus Zeilen vor der Umstellung; nach 35 Tagen ist es verschwunden.
`family` ist die angeforderte Familie (was die Bremse sah), nicht die, in der der Subagent lief.

Die Zahlen decken nur die Zeit seit dem ältesten Eintrag ab: Das Log hielt bis zur Umstellung nur 7 Tage und führt die
Entscheidung erst seit ihrer Einführung. `window_days` ist das angefragte Fenster, nicht die Abdeckung; die Abdeckung
beginnt bei `oldest_ts`.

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
`guard-log.jsonl` hält 35 Tage (Zeit, Sitzung, `toolUseId`, Typ, Modell, Familie, Lage, Faktor, Entscheidung).
