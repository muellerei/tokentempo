# Installation und Fehlerbehebung

## Voraussetzungen

- macOS mit Python 3.9+ (Xcode Command Line Tools oder Homebrew).
- Claude Code mit Pro-, Max- oder Ultra-Abo, im Terminal benutzt.
- Für die Mac-App: macOS 13 oder neuer (das Login-Item braucht `SMAppService`), Rust (`rustc` 1.94.0 beim Bau der ersten Fassung) und die Tauri-Kommandozeile (`cargo install tauri-cli`, 2.13.0). Die App wird lokal gebaut, nicht verteilt.

## Kern installieren oder aktualisieren

Im Terminal, im geklonten Ordner (nicht aus der App heraus, macOS schützt den Dokumente-Ordner):

```bash
./install.sh --no-swiftbar
```

Das Skript kopiert den Kern nach `~/Library/Application Support/tokentempo/app`, legt `bin/tokentempo` an, baut den Kaltstart aus den Session-Logs, plant den Sammler (launchd) ein und trägt die Statusline in `~/.claude/settings.json` ein (mit Sicherung `.bak-tokentempo`, bestehende Statusline wird verkettet). Nach jeder Änderung am Kern erneut ausführen.

Der Sammler steht in den Systemeinstellungen unter „Allgemein > Anmeldeobjekte > Im Hintergrund erlauben“ als „tokentempo“ (ohne Signatur als Objekt eines unbekannten Entwicklers). Ältere Installationen zeigen „python3“, bis `install.sh` erneut läuft. Der Sammler startet über den Wrapper `bin/tokentempo` statt direkt über Python, weil die Systemeinstellungen sonst „python3“ zeigten. Eine Bundle-ID in der Plist hilft ohne Team-ID nicht (am Login-Item der App gemessen), und das Sammeln in der App ginge ohne laufende App nicht.

Optionen: `--no-statusline`, `--no-swiftbar` (ohne diese Option wird das SwiftBar-Plugin eingerichtet, falls SwiftBar vorhanden ist).

## MCP-Server und Skill für Agenten

Nach der Installation des Kerns den Server einmal für den Nutzer registrieren und den Skill bereitstellen. Wer
`~/.claude` über ein Rollout-Werkzeug verteilt, trägt beide Schritte dort ein:

```bash
claude mcp add --scope user tokentempo -- "$HOME/Library/Application Support/tokentempo/bin/tokentempo" mcp
ln -s "$PWD/skills/tokentempo" ~/.claude/skills/tokentempo   # im Repo-Ordner ausführen
```

In einer neuen Claude-Code-Sitzung zeigt `/mcp` dann `tokentempo` mit sechs Werkzeugen. Zweck, Werkzeuge und Beispiele stehen in [mcp.md](mcp.md) (englisch).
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

Die Mac-App ist eine Tauri-Hülle (Tauri 2.13.0) um die Oberfläche `app/ui/index.html`. Sie braucht den installierten
Kern (siehe oben), ruft ihn nur über `tokentempo json`, `collect --force` und `config` auf und baut sich lokal:

```bash
app/build.sh     # im Repo-Ordner ausführen
```

`app/build.sh` baut `TokenTempo.app`, beendet eine laufende Instanz und kopiert die App nach
`~/Applications/TokenTempo.app`. Bei einem Fehler bricht es ab, die installierte App bleibt unverändert. Danach per
Doppelklick oder `open ~/Applications/TokenTempo.app` starten; die Version steht in den Einstellungen. Nach einer
Änderung an `app/ui/index.html` genügt erneutes `app/build.sh`.

- **Nur aus `~/Applications` starten.** Aus einem anderen Ordner (etwa `/private/tmp`) lehnt macOS Mitteilungen ohne
  Nachfrage ab (gemessen mit Tauri und mit einer Swift-Gegenprobe, beide gleich). Mitteilungen deshalb nur aus der App in `~/Applications` testen.
- **Dock-Abzeichen:** Fehlt es, in Systemeinstellungen > Mitteilungen > TokenTempo „App-Symbol mit Kennzeichen“
  einschalten.
- **Anmeldung:** Beim ersten Start schaltet die App „Bei Anmeldung starten“ ein; abschalten geht in den Einstellungen. Der Eintrag steht in den Systemeinstellungen unter „Allgemein > Anmeldeobjekte“ als „TokenTempo“.
- **Fehlt der Kern,** zeigt die App Beispieldaten und den Terminalbefehl für den Installer. Aus der App heraus richtet
  sie nichts ein (macOS schützt den Dokumente-Ordner).
- **Das SwiftBar-Plugin bleibt optional.** Läuft es neben der App, gibt es zwei Menüleisten-Einträge (siehe
  `--no-swiftbar` beim Installer).

Die Oberfläche war zuvor ein Claude-Artefakt in der Claude-Desktop-App. Dieser Weg ist abgelöst. Wer das Artefakt noch
installiert hat, beendet und deinstalliert es vor dem ersten Start der Mac-App (die App liegt unter
`~/Applications/Claude Apps/TokenTempo.app`). Zwei Oberflächen gleichzeitig ergäben doppelte Menüleisten-Einträge,
doppelte Mitteilungen und doppelte Abfragen.

## Deinstallation

Im geklonten Ordner:

```bash
./uninstall.sh          # Daten bleiben
./uninstall.sh --purge  # alles löschen
```

`uninstall.sh` beendet eine laufende Mac-App, entfernt, was `install.sh` angelegt hat, und immer das Login-Item der Mac-App
(es ist beim System angemeldet; die App meldet sich mit `--unregister-login-item` selbst ab). Mit `--purge` löscht es zusätzlich `~/Applications/TokenTempo.app` und die
eigenen Daten der App (`io.github.muellerei.tokentempo` unter `Application Support`, `WebKit` und `Caches` sowie
`~/Library/Preferences/io.github.muellerei.tokentempo.plist`: Marker für den ersten Start, Darstellungs-Einstellungen und die Position
des Menüleisten-Eintrags). Die Abschlussmeldung nennt beides. MCP-Server, Skill-Link und Bremse hast du von Hand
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
| App zeigt Beispieldaten und einen Terminalbefehl | Der Kern ist nicht installiert oder `bin/tokentempo` fehlt. Installer im Terminal ausführen (siehe oben). |
| Kein Abzeichen am Dock-Symbol | Systemeinstellungen > Mitteilungen > TokenTempo > „App-Symbol mit Kennzeichen“ einschalten; in den Einstellungen der App darf das Abzeichen nicht auf „Aus“ stehen. |
| Keine Mitteilung beim Wechsel zu „bremsen“ | Die App muss aus `~/Applications` laufen; unter `/private/tmp` lehnt macOS Mitteilungen ab. |
| Zweites Öffnen startet nichts Neues | Gewollt: Die App läuft nur einmal, ein zweiter Start holt das Fenster der laufenden Instanz nach vorn. |
| Kein Eintrag in der Menüleiste | Menüleisten-Manager (Ice, Bartender, Hidden Bar, Pfeil „<“) versteckt ihn: aufklappen und mit `⌘` gedrückt nach rechts ziehen. Bei Notch-MacBooks verschwinden überzählige Einträge hinter der Kamera; „Nur Symbol“ spart Platz. Der Zustand steht in den Einstellungen. |
| Werte veraltet | Neue Werte kommen nach einer Antwort in einer Claude-Code-Sitzung im Terminal. Sitzungen, die vor der Installation gestartet wurden, neu starten. |
| Statusline zeigt einen höheren Wert als die App | Mehrere Sitzungen; behoben durch die „nur steigend“-Regel (Kern ab 29.11. neu installieren). |
| Sprung von 0 auf X in der Kurve | Messung begann mitten in der Woche; seit 29.11. wird der Anfang geschätzt und gekennzeichnet. |

Nützliche Befehle:

```bash
cat ~/Library/Application\ Support/tokentempo/state.json
"$HOME/Library/Application Support/tokentempo/bin/tokentempo" json | head -c 600
tail -n 20 ~/Library/Application\ Support/tokentempo/logs/collector.log
```
