# Kommandozeile

Alle Aufrufe laufen über `bin/tokentempo` im Datenordner (`~/Library/Application Support/tokentempo/`). Jedes
Kommando zeigt mit `--help` seine Optionen.

| Kommando | Wer ruft es auf | Was es tut |
|---|---|---|
| `statusline` | Claude Code nach jeder Antwort | liest das Statusline-JSON von stdin, speichert die Limits, aktualisiert `budget.json`, gibt die Statusline-Zeile aus |
| `collect [--force]` | launchd alle 15 Minuten | Ausweichweg, wenn die Statusline länger nichts geliefert hat |
| `menu` | SwiftBar | Menü für die Menüleiste |
| `json` | Desktop-App | alle Daten als JSON |
| `bootstrap [--force]` | Installer, Sammler | Startverlauf aus den Session-Logs |
| `detail [--open]` | SwiftBar, von Hand | HTML-Detailseite |
| `config KEY VALUE` | von Hand | Einstellung ändern, siehe [einstellungen.md](einstellungen.md) |
| `budget --json` | Agenten, Hooks, Director-Regel | Budgetlage für Agenten (Schema unten) |
| `costs --baseline [--force]` | von Hand, einmal vor der Steuerung | Ausgangsstand der Modellanteile (unten) |
| `mcp` | Claude Code (MCP-Registrierung) | nur lesender MCP-Server auf stdio (unten) |

## `budget --json`: Vertrag für Agenten

Gibt den Inhalt von `budget.json` aus, wenn dessen Beobachtung frisch ist, sonst rechnet es aus dem gespeicherten
Stand neu. Exit-Code immer 0. Felder ändern sich nur mit einer neuen `version`.

Ohne Daten oder mit veralteter Beobachtung (älter als `stale_after_minutes`):

```json
{"version": 1, "status": "unknown"}
```

Wer liest, greift bei `unknown` nicht ein. Ist die letzte Beobachtung bekannt, steht zusätzlich `observed_at` da.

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
             "reset_at": 1796330340, "elapsed_pct": 73.0, "confidence": 0.67, "accuracy": null},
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

Geschrieben wird `budget.json` von `statusline`, `collect`, `json` und `budget`, unter einer Dateisperre und
atomar, nur wenn sich `status`, `tightest`, eines der Flags, `lage`, `hint`, `used_pct` oder `forecast_pct`
(ganze Prozent) ändert, sonst höchstens alle 5 Minuten. Die Statusline rechnet die Prognose nur neu, wenn sich der
Stand geändert hat oder die Datei älter als 5 Minuten ist.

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
| `families.<familie>` | `weighted` und `share` je `opus`, `sonnet`, `haiku`, `other` (unbekannte ID) oder `unknown` (ohne Modell) |
| `raw` | rohe Summen je Token-Art (`input_tokens`, `output_tokens`, `cache_creation_input_tokens`, `cache_read_input_tokens`) |

## `mcp`: Server für Agenten

Nur lesender MCP-Server auf stdio, JSON-RPC 2.0 je Zeile, handgeschrieben mit der Standardbibliothek (ein MCP-SDK
bräuchte Python 3.10, der Installer sichert nur 3.9 zu). Jedes Werkzeug liefert dasselbe JSON wie das passende
Kommando:

| Werkzeug | Inhalt | wie |
|---|---|---|
| `budget_status` | Budgetlage für Agenten | `budget --json` |
| `rhythm` | Wochenrhythmus (Heatmap-Daten), auch ohne aktuellen Stand; `null` ohne Daten | Feld `rhythm` von `json` |

Weitere Werkzeuge (`costs`, `reserve`) kommen mit den Kommandos, deren Daten sie liefern. `budget_status` schreibt
wie `budget --json` gegebenenfalls `budget.json` neu; sonst ändert der Server nichts. Die Lesart für Agenten
steht im Skill `skills/tokentempo/SKILL.md`, eine Kurzfassung schickt der Server bei `initialize` mit
(`instructions`). Registrierung: [installation.md](installation.md).
