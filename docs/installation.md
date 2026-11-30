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

## App installieren

1. Das Artefakt „TokenTempo“ in der Claude-Desktop-App öffnen, „Als App installieren“.
2. Vollzugriff erlauben (nötig, um den Kern aufzurufen). Menüleiste, Kurzbefehle und Mitteilungen gelten damit meist mit.
3. Nach einem Update des Artefakts: App mit `⌘Q` beenden und neu öffnen. Die Version steht in den Einstellungen.

## Deinstallation

```bash
bash ~/Documents/tokentempo/uninstall.sh          # Daten bleiben
bash ~/Documents/tokentempo/uninstall.sh --purge  # alles löschen
```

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
