# TokenTempo – Dokumentation

TokenTempo zeigt auf dem Mac, wie viel von deinem Claude-Wochenlimit (und, falls vorhanden, vom 5-Stunden-Fenster) verbraucht ist, im Verhältnis zur verstrichenen Zeit. Es sagt voraus, wo du beim Reset landest, und gibt eine Richtung vor: Luft nach oben, im Plan oder bremsen.

Stand: 29.11.2026 · App-Version 11 (Artefakt-App) · Kern in Python (nur Standardbibliothek)

## Inhalt

| Dokument | Worum es geht |
|---|---|
| [funktionen.md](funktionen.md) | Was die App kann: Menüleiste, Detailansicht, Dock, Mitteilungen |
| [datenquellen.md](datenquellen.md) | Woher die Zahlen kommen, Hauptquelle und Ausweichwege |
| [prognose.md](prognose.md) | Fairer Pace, Lernen aus dem Verlauf, Kaltstart, Schätzungen |
| [design.md](design.md) | Gestaltungsentscheidungen: Symbol und Text statt Farbe, Balken mit drei Werten, Pfeile |
| [einstellungen.md](einstellungen.md) | Alle Einstellungen in der App und im Kern |
| [datenschutz.md](datenschutz.md) | Was gelesen, gespeichert und nie gesendet wird |
| [installation.md](installation.md) | Installation, Update, Deinstallation, Fehlerbehebung |
| [architektur.md](architektur.md) | Aufbau des Codes und der Dateien, Technologiestack |
| [cli.md](cli.md) | Kommandozeile und Schema von `budget.json` für Agenten |
| [entscheidungen.md](entscheidungen.md) | Entscheidungshistorie und offene Punkte |

## In einem Satz pro Teil

- **Kern** (`src/tokentempo`): sammelt die Werte, speichert den Verlauf, rechnet die Prognose, liefert JSON.
- **Statusline-Hook**: Claude Code ruft ihn nach jeder Antwort auf; er schreibt die aktuellen Limits in eine lokale Datei.
- **Sammler** (launchd, alle 15 Minuten): springt nur ein, wenn die Statusline länger nichts geliefert hat.
- **Desktop-App** (Claude-Artefakt mit `desktop`-Fähigkeit): Fenster, Menüleisten-Eintrag, Dock-Abzeichen, Einstellungen. Sie liest nur, was der Kern liefert.
- Optional: **SwiftBar-Plugin** als Alternative zur Artefakt-App.
