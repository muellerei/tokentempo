# Installation und Fehlerbehebung

## Voraussetzungen

- macOS mit Python 3.9+ (Xcode Command Line Tools oder Homebrew).
- Claude Code mit Pro-, Max- oder Ultra-Abo, im Terminal benutzt.
- Für die App: Claude-Desktop-App.

## Kern installieren oder aktualisieren

Im Terminal (nicht aus der App heraus, macOS schützt den Dokumente-Ordner):

```bash
bash ~/Documents/tokentempo/install.sh --no-swiftbar
```

Das Skript kopiert den Kern nach `~/Library/Application Support/tokentempo/app`, legt `bin/tokentempo` an, baut den Kaltstart aus den Session-Logs, plant den Sammler (launchd) ein und trägt die Statusline in `~/.claude/settings.json` ein (mit Sicherung `.bak-tokentempo`, bestehende Statusline wird verkettet). Nach jeder Änderung am Kern erneut ausführen.

Optionen: `--no-statusline`, `--no-swiftbar` (ohne diese Option wird das SwiftBar-Plugin eingerichtet, falls SwiftBar vorhanden ist).

## MCP-Server und Skill für Agenten

Nach der Installation des Kerns den Server einmal für den Nutzer registrieren und den Skill bereitstellen. Wer
`~/.claude` über ein Rollout-Werkzeug verteilt, trägt beide Schritte dort ein:

```bash
claude mcp add --scope user tokentempo -- "$HOME/Library/Application Support/tokentempo/bin/tokentempo" mcp
ln -s "$PWD/skills/tokentempo" ~/.claude/skills/tokentempo   # im Repo-Ordner ausführen
```

In einer neuen Claude-Code-Sitzung zeigt `/mcp` dann `tokentempo` mit den Werkzeugen `budget_status`, `costs`, `baseline_compare`, `reserve`, `rhythm` und `guard_stats`.
Hinweis: `costs` und `reserve` geben jedem verbundenen Agenten Projektpfade und Branch-Namen aller Projekte im Fenster samt Token-Summen (kein Nachrichteninhalt). Mit `--scope user` gilt das für jede Sitzung; wer das nicht will, registriert mit `--scope project` oder `local` (siehe `datenschutz.md`).
Der Server braucht nur das Python, das der Installer gefunden hat (3.9 oder neuer), ohne Zusatzpakete.

## Bremse einrichten

Die Bremse ist ein PreToolUse-Hook für `Agent` in `~/.claude/settings.json`, mit absolutem Pfad und Prüfung, ob
das Programm da ist (fehlt es, endet der Hook mit Exit 0):

```json
{"hooks": {"PreToolUse": [{"matcher": "Agent", "hooks": [{"type": "command", "timeout": 3,
  "command": "B='/Users/<user>/Library/Application Support/tokentempo/bin/tokentempo'; [ -x \"$B\" ] || exit 0; \"$B\" guard || exit 0"}]}]}}
```

Wer `~/.claude` über ein Rollout-Werkzeug verteilt, trägt den Eintrag dort ein. Ausschalten ohne `settings.json`:
`tokentempo config agent_guard_enabled false`. Die Rückfrage erscheint auch im Modus `bypassPermissions`; in
`claude -p` gibt es keinen Dialog, dort kommt stattdessen ein Hinweis an das Modell. Unter OMP läuft die Bremse
nicht, weil die Bridge kein Agent-Ereignis weiterreicht.

## Prüfen

```bash
tokentempo doctor          # Tabelle, je Punkt ok, Warnung oder Fehler mit einem Satz zur Behebung
tokentempo doctor --json   # für Maschinen
```

`doctor` prüft Hook, Berechtigung für `budget --json` (Eintrag `Bash("$HOME/Library/Application Support/tokentempo/bin/tokentempo" budget --json)` in `permissions.allow`), MCP-Server,
Bremse, `budget.json`, Statusline, Skill-Link und das Log der Bremse. Es schreibt nichts, legt höchstens den leeren Datenordner an (wie jedes Kommando). Exit-Code 1 bei einem Fehler, sonst 0. Nach dem
Eintragen des Hooks zeigt es eine Warnung, bis in einer neu gestarteten Sitzung ein Subagent gestartet wurde: Eine
bereits laufende Sitzung kennt den neuen Hook nicht. Details: [cli.md](cli.md).

## App installieren

1. Das Artefakt „TokenTempo“ in der Claude-Desktop-App öffnen, „Als App installieren“.
2. Vollzugriff erlauben (nötig, um den Kern aufzurufen). Menüleiste, Kurzbefehle und Mitteilungen gelten damit meist mit.
3. Nach einem Update des Artefakts: App mit `⌘Q` beenden und neu öffnen. Die Version steht in den Einstellungen.

## Deinstallation

```bash
bash ~/Documents/tokentempo/uninstall.sh          # Daten bleiben
bash ~/Documents/tokentempo/uninstall.sh --purge  # alles löschen
```

`uninstall.sh` entfernt nur, was `install.sh` angelegt hat. MCP-Server, Skill-Link und Bremse hast du von Hand
eingerichtet (siehe oben), also nimmst du sie auch von Hand zurück:

```bash
claude mcp remove --scope user tokentempo
rm ~/.claude/skills/tokentempo   # nur der Link (ohne Schrägstrich am Ende), nicht der Ordner im Repo
```

Die Bremse ist der `PreToolUse`-Eintrag mit dem Matcher `Agent`, dessen Kommando `tokentempo guard` aufruft: ihn aus
`~/.claude/settings.json` entfernen, bei einem Rollout-Werkzeug dort. Bleibt er stehen, schadet er nicht: Fehlt das
Programm, endet der Hook mit Exit 0. Ohne Entfernen aus den Einstellungen lässt er sich auch mit
`tokentempo config agent_guard_enabled false` abschalten (solange der Kern noch installiert ist).

## Fehlerbehebung

| Problem | Ursache und Lösung |
|---|---|
| Einrichten aus der App scheitert | macOS lässt die App nicht in „Dokumente“. Installer im Terminal ausführen. |
| Kein Eintrag in der Menüleiste | Menüleisten-Manager (Ice, Bartender, Hidden Bar, Pfeil „<“) versteckt ihn: aufklappen und mit `⌘` gedrückt nach rechts ziehen. Bei Notch-MacBooks verschwinden überzählige Einträge hinter der Kamera; „Nur Symbol“ spart Platz. Zustand steht in den Einstellungen. |
| „Menüleiste: noch nicht erlaubt“ | Knopf „Menüleiste erlauben“ oben in der App oder in den Einstellungen. |
| Werte veraltet | Neue Werte kommen nach einer Antwort in einer Claude-Code-Sitzung im Terminal. Sitzungen, die vor der Installation gestartet wurden, neu starten. Ohne Claude-Code-Nutzung springt `/usage` höchstens stündlich ein. |
| Statusline zeigt einen höheren Wert als die App | Mehrere Sitzungen; behoben durch die „nur steigend“-Regel (Kern ab 29.11. neu installieren). |
| Sprung von 0 auf X in der Kurve | Messung begann mitten in der Woche; seit 29.11. wird der Anfang geschätzt und gekennzeichnet. |
| `/usage` abgeschaltet | Steht mit Grund in den Einstellungen (z. B. gemeldete Kosten oder unbekannte Ausgabe). |

Nützliche Befehle:

```bash
cat ~/Library/Application\ Support/tokentempo/state.json
"$HOME/Library/Application Support/tokentempo/bin/tokentempo" json | head -c 600
tail -n 20 ~/Library/Application\ Support/tokentempo/logs/collector.log
```
