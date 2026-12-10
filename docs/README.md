# tokentempo: Dokumentation

tokentempo zeigt auf dem Mac, wie viel von deinem Claude-Wochenlimit (und, falls vorhanden, vom 5-Stunden-Fenster) verbraucht ist, im Verhältnis zur verstrichenen Zeit. Es sagt voraus, wo du beim Reset landest, und gibt eine Richtung vor: Luft nach oben, im Plan oder bremsen.

Mac-App mit Tauri 2.13.0 (die App-Version steht in den Einstellungen der App, im Code `APP_VERSION` in `app/ui/index.html`) · Kern in Python (nur Standardbibliothek)

## Inhalt

| Dokument | Worum es geht |
|---|---|
| [funktionen.md](funktionen.md) | Was die App kann: Fenster, Menüleiste, Detailansicht, Dock, Mitteilungen, Anmeldung |
| [datenquellen.md](datenquellen.md) | Woher die Zahlen kommen, Hauptquelle und Ausweichwege |
| [prognose.md](prognose.md) | Fairer Pace, Lernen aus dem Verlauf, Mischung aus Menge und Anteil, Band, Prüfstand, Kaltstart, Schätzungen |
| [design.md](design.md) | Gestaltungsentscheidungen: Symbol und Text statt Farbe, Balken mit drei Werten, Pfeile |
| [einstellungen.md](einstellungen.md) | Alle Einstellungen in der App und im Kern |
| [datenschutz.md](datenschutz.md) | Was gelesen, gespeichert und nie gesendet wird, dazu bekannte Grenzen |
| [installation.md](installation.md) | Installation von Kern und Mac-App, Update, Deinstallation, Fehlerbehebung |
| [architektur.md](architektur.md) | Aufbau des Codes (Kern und Mac-App) und der Dateien, Technologiestack |
| [cli.md](cli.md) | Kommandozeile, Felder von `json` (Vertrag zwischen Kern und Mac-App), Schema von `budget.json` für Agenten und von `benchmark.json` |
| [mcp.md](mcp.md) | MCP-Server für Agenten (englisch): wozu er dient, Registrierung, Werkzeuge, Beispiele |
| [adr/](adr/) | Architekturentscheidungen (englisch): warum etwas so gebaut ist, mit den verworfenen Alternativen |

## In einem Satz pro Teil

- **Kern** (`src/tokentempo`): sammelt die Werte, speichert den Verlauf, rechnet die Prognose, liefert JSON.
- **Statusline-Hook**: Claude Code ruft ihn nach jeder Antwort auf; er schreibt die aktuellen Limits in eine lokale Datei.
- **Sammler** (launchd, alle 15 Minuten): springt nur ein, wenn die Statusline länger nichts geliefert hat, und rechnet einmal am Tag den Prüfstand der Prognose.
- **Mac-App** (`app/`, Tauri-Hülle um `app/ui/index.html`): Fenster, Menüleisten-Eintrag, Dock-Abzeichen, Mitteilungen, Einstellungen. Sie liest nur, was der Kern über `tokentempo json` liefert, und hat keine Netzverbindung. Details: [app/README.md](../app/README.md).
- Optional: **SwiftBar-Plugin** als zweite Menüleisten-Anzeige neben der App.
