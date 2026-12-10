# Architektur

Wie tokentempo heute aufgebaut ist: welche Teile es gibt, wie die Zahlen fließen, wo was liegt und mit welchen
Werkzeugen es gebaut ist.

## Überblick

tokentempo besteht aus einem **Kern** in Python und mehreren **Anzeigen**, die nur lesen, was der Kern liefert.
Der Kern bekommt seine Zahlen auf drei Wegen, speichert sie lokal und rechnet daraus die Prognose.

```
 EINGÄNGE                          KERN (Python, src/tokentempo)                AUSGÄNGE / ANZEIGEN
 ────────                          ─────────────────────────────                ───────────────────

 Claude Code                       ┌───────────────────────────────┐
 (nach jeder Antwort) ──JSON──────▶│ statusline   (Haupteingang)   │──────────▶ Statusline in Claude Code
                                   │                               │            (eigene Kurzanzeige oder
 launchd (alle 15 min) ───────────▶│ collect      (Ausweichweg)    │             verkettetes Fremdskript)
   ├ Caches anderer Skripte        │   1. Caches                   │
   └ Usage-Endpunkt (opt-in)       │   2. Endpunkt (opt-in)        │
                                   │                               │
 ~/.claude/projects/**/*.jsonl ───▶│ bootstrap    (Kaltstart,      │
 (nur Zähler und Metadaten)        │               Wochenrhythmus) │
                                   └───────────────┬───────────────┘
                                                   ▼
                                   ┌───────────────────────────────┐
                                   │ Datenordner (Application      │
                                   │ Support/tokentempo):          │
                                   │ state.json, history.sqlite3,  │
                                   │ session_history.json,         │
                                   │ budget.json, benchmark.json, │
                                   │ guard-log.jsonl, ...          │
                                   └───────────────┬───────────────┘
                                                   ▼
                                   ┌───────────────────────────────┐
                                   │ forecast.py / forecasts.py:   │
                                   │ Prognose, Faktor, Lage ↗→↘■,  │
                                   │ Band (benchmark.py, täglich) │
                                   │ budget.py, costs.py           │
                                   └──┬──────┬──────┬──────┬───────┘
                                      │      │      │      │
              tokentempo json ────────┘      │      │      └──── budget --json ─▶ Agenten, Director
                    │                        │      │            (budget.json)
                    ▼                        │      │
 ┌──────────────────────────────────┐        │      └── guard (PreToolUse) ─────▶ Bremse beim
 │ MAC-APP (app/)                   │        │                                    Subagenten-Start
 │                                  │        │
 │  Hülle: Rust/Tauri (src-tauri)   │        └── mcp (stdio) ────────────────────▶ Agenten per MCP
 │   • ruft den Kern nur aus fester │            budget_status, reserve, costs,     (docs/mcp.md)
 │     Liste: json, collect --force,│            baseline_compare, rhythm,
 │     config api_fallback on|off   │            guard_stats
 │   • Menüleiste, Dock, Fenster,   │
 │     Ticker alle 3 min            │            menu | detail ──────────────────▶ SwiftBar-Plugin
 │             ▲ desktop.js         │                                               (Alternative)
 │  Oberfläche: app/ui/index.html   │
 │   (Vanilla-JS, rechnet nichts    │
 │    selbst nach)                  │
 └──────────────────────────────────┘
```

## Die Teile

### Statusline-Hook (Haupteingang)

Claude Code ruft nach jeder Antwort das Statusline-Kommando auf und übergibt ein JSON mit den aktuellen Limits.
Der Installer trägt `tokentempo statusline` als dieses Kommando ein (`scripts/settings_tool.py`). Gab es vorher
schon ein eigenes Statusline-Skript, wird es nicht ersetzt, sondern verkettet (`chain_statusline_command`):
tokentempo liest die Zahlen mit und gibt dann die Ausgabe des alten Skripts zurück. Ohne Verkettung zeigt
tokentempo eine eigene Kurzanzeige wie `↗ 42 % ▸ 78 %`.

Der Hook darf nie abstürzen, sonst stört er Claude Code. Er schreibt `state.json` nur bei geänderten Werten oder
nach 5 Minuten und legt jede Änderung im Verlauf ab. Danach hält er `budget.json` aktuell (unter einer Dateisperre,
nur bei Änderung oder alle 5 Minuten) und hängt, wenn das Budget eng oder unbekannt ist, ein Warnsegment an die
Ausgabe (`statusline_warning`).

### Sammler (Ausweichweg)

launchd startet alle 15 Minuten `tokentempo collect`. Der Sammler tut nur etwas, wenn die Statusline länger nichts
geliefert hat (Standard 30 Minuten) und der Mac nicht ruht. Dann versucht er der Reihe nach: Cache-Dateien
anderer Statusline-Skripte, den inoffiziellen Usage-Endpunkt (nur wenn eingeschaltet). Er verlängert seine
Pausen selbst, wenn sich nichts ändert.

### Kaltstart aus den Session-Logs

Beim ersten Start gibt es noch keinen Verlauf. `tokentempo bootstrap` liest deshalb aus den lokalen Claude-Code-
Logs der letzten 12 Wochen nur Zeitstempel und Token-Zahlen und baut daraus einen groben Wochenrhythmus
(`session_history.json`). Nachrichteninhalt wird nie gelesen.

### Prognose

`forecast.py` rechnet aus Verlauf und Rhythmus, wo der Verbrauch beim Reset landet, den Faktor (was noch passt ÷
was voraussichtlich kommt) und daraus die Lage: Luft (`↗`), im Plan (`→`), bremsen (`↘`), Limit (`■`), „zu früh“, solange in der Woche noch nichts verbraucht ist (die Mischung hat dann keinen Wert) oder es keine vergleichbaren früheren Wochen gibt und der Anteil-Wert noch nicht gilt (er ist nur ohne vergleichbare Wochen der Punkt und erst ab 10 % der Zeit; ebenso wartet das 5-Stunden-Fenster 10 % der Zeit). `forecasts.py` sammelt dafür die Eingaben (Verlauf, Rhythmus, Ergebnis des Prüfstands) und ist die
gemeinsame Stelle für alle Ausgaben. `benchmark.py` rechnet einmal am Tag im Sammler nach, wie genau jede Regel
getroffen hätte, und liefert die Breite des Bands (`benchmark.json`); er importiert aus `forecast.py`, nicht umgekehrt. Einzelheiten: [prognose.md](prognose.md).

### Anzeigen

- **Mac-App** (`app/`): eine Tauri-Hülle um die Oberfläche `app/ui/index.html`. Die Oberfläche ruft über den Adapter
  `app/ui/desktop.js` (Objekt `desktop`) nur benannte Fähigkeiten der Hülle auf. Die Hülle ruft den Kern aus einer festen
  Liste (`json`, `collect --force`, `config api_fallback on|off`), ohne Shell, mit Zeitlimit und Abbruch der
  ganzen Prozessgruppe. Sie löst alle 3 Minuten ein Ereignis aus, auf das die Oberfläche `tokentempo json` aufruft
  (auch bei verborgenem Fenster; ein JS-Timer würde dort gedrosselt), und zeichnet Fenster, Menüleiste und
  Dock-Abzeichen. `json` liefert dabei auch den Kostenbericht (`costs`); nur alle 15 Minuten liest es die Verläufe neu
  (einige Sekunden), sonst kommt er aus dem Cache. Aufbau und Bauen: `app/README.md`.
- **SwiftBar-Plugin** (Alternative): ruft `tokentempo menu` auf, die Detailseite kommt von `tokentempo detail`
  als statisches HTML.
- **Statusline**: siehe oben.

### Gemessene Entscheidungen der App und der Statusline

**Takt aus der Hülle.** Die Aktualisierung (3 Minuten) kommt aus der Hülle, nicht aus einem JS-Timer. Gemessen im
verborgenen Fenster (02.12.2026): 32 von 32 Ereignissen der Hülle kamen im Takt, der JS-Timer nur 27, viermal erst nach
117 s (WebKit drosselt).

**Klick auf den Menüleisten-Eintrag.** Die Hülle setzt das Fenster aus der Position des Klicks. Nach dem Verbergen gilt
eine Sperre von 500 ms gegen sofortiges Wiederzeigen: Der Fokusverlust verbirgt das Fenster vor dem Klick auf den
Eintrag, sonst öffnete der zweite Klick es sofort wieder.

**Cache der Detailansicht.** Die Kosten der Detailansicht (7 Tage, 5 Posten je Liste) liegen 15 Minuten in
`costs-cache.json`. Gemessen kalt 3 bis 6 s bei rund 8 GB Session-Logs, mit Cache unter 0,1 s. Gewählt wurde ein Cache
statt eines kürzeren Fensters, weil die Detailansicht nur per Klick läuft und die Zahl für 7 Tage gelten soll; eine
Verzögerung von bis zu 15 Minuten ist dort unkritisch. Ohne Cache würde jede Detailansicht alle Verläufe neu lesen.

**Statusline: Zusatzarbeit je Aufruf** (Python 3.11.8, 01.12.2026, Kopie des echten Datenordners, Grenze 50 ms):

| Messung | Median |
|---|---|
| `budget.json` aktualisieren plus Segment, Datei frisch (Drossel greift) | 0,04 ms |
| dasselbe, Datei veraltet (wird neu geschrieben) | 1,2 ms |
| Sprache ermitteln (`language: auto` startet `defaults`), nur wenn das Segment erscheint und die Statusline verkettet ist | 4,4 ms |
| ganzer Aufruf mit und ohne Segment (25 Läufe je Variante, verkettete Statusline) | 180 ms und 174 ms, Unterschied im Rauschen |

Der schlimmste Fall liegt bei etwa 6 ms. Die Laufzeit des ganzen Aufrufs geht fast vollständig auf das verkettete
Statusline-Kommando. `statusline_warning: false` blendet nur das Segment aus, `budget.json` schreibt die Statusline weiter.

**Statusline: Wochenprognose nach dem Umbau auf die Mischung** (06.12.2026, je Median über 50 Aufrufe). Ohne verkettetes
Statusline-Kommando rechnet die Statusline die Prognose selbst (`menu_title` → `build_forecasts`); der Rückblick
(`accuracy`) baut dabei die Höhen je gemessener Woche neu auf und wächst mit der Zahl der Wochen.

| Messung | Python 3.11.8 | Python 3.9.6 |
|---|---|---|
| `forecast_week`, Kopie des echten Datenordners (eine fertige gemessene Woche, 69 Samples) | 1,06 ms (vorher 0,82 ms) | |
| `forecast_week`, schlimmster Fall synthetisch (10 fertige gemessene Wochen, 18 Wochen Log, `benchmark.json` vorhanden) | 1,98 ms | 3,45 ms |
| `build_forecasts` samt Lesen von `benchmark.json` und der Samples, schlimmster Fall | 3,33 ms | 5,32 ms |

Mehr als 10 Wochen kommen nicht vor: Die Prognose liest Samples der letzten 70 Tage. Der Prüfstand selbst läuft nie in
der Statusline, nur einmal am Tag in `collect`.

## Dateien

### Im Repository

| Ort | Inhalt |
|---|---|
| `src/tokentempo/` | Kern (Module siehe unten) |
| `src/cli.py` | Kommandozeile, Einstieg für alle Aufrufe |
| `scripts/settings_tool.py` | trägt die Statusline in `~/.claude/settings.json` ein oder aus |
| `scripts/check.sh` | alle Tests: Kern unter `python3` und `/usr/bin/python3` (3.9), Oberfläche (`node --test`), Hülle (`cargo test`); einzelne Teile mit `python`, `ui`, `rust` |
| `scripts/hooks/pre-commit` | ruft vor jedem Commit die Teile von `check.sh` auf, die die vorgemerkten Dateien berühren; aktiv mit `git config core.hooksPath scripts/hooks` |
| `install.sh`, `uninstall.sh` | Installation für den aktuellen macOS-Nutzer |
| `tests/` | Tests mit `unittest` |
| `app/` | Mac-App: `ui/` (Oberfläche `index.html`, Adapter `desktop.js`, Satztext `weektext.js`, Tests), `src-tauri/` (Hülle in Rust), `build.sh` |
| `docs/` | diese Dokumentation |

### Nach der Installation

`install.sh` kopiert den Kern nach `~/Library/Application Support/tokentempo/app/` und legt dort `bin/tokentempo`
an, ein kleines Shell-Skript, das `cli.py` mit dem gefundenen Python startet. Änderungen im Repo wirken erst nach
erneutem `./install.sh`.

| Datei im Datenordner | Inhalt |
|---|---|
| `state.json` | letzter bekannter Stand der Limits |
| `history.sqlite3` | Verlauf, nur Änderungen |
| `session_history.json` | stündlicher Rhythmus aus den Session-Logs |
| `collector.json` | Takt und Pausen des Sammlers, dazu `bench_day`, `bench_error`, `bench_slow` des Prüfstand-Laufs |
| `benchmark.json` | Ergebnis des täglichen Prüfstands, [cli.md](cli.md) |
| `config.json` | Einstellungen (optional), siehe [einstellungen.md](einstellungen.md) |
| `pending_drop.json` | unbestätigte große Rückgänge (möglicher vorzeitiger Reset) |
| `detail.html` | Detailseite für SwiftBar |
| `costs-cache.json` | kompakter Kostenbericht (7 Tage, 5 je Liste) für die Detailansicht und das Feld `costs` von `json`, 15 Minuten gültig (`paths.costs_cache_file()`, geschrieben von `app.costs_detail`) |
| `logs/` | Protokolle des Sammlers |
| `budget.json`, `budget.lock` | Budgetlage für Agenten (Schema in [cli.md](cli.md)) und ihre Schreibsperre |
| `guard-log.jsonl` | Starts, die die Bremse gesehen hat (geschrieben von `guard.py`, gelesen von `costs` und `guardstats`), 35 Tage |
| `guard-log.jsonl.lock`, `guard-log.jsonl.pruned` | Sperre für Anhängen und Zählen; Marke des letzten Aufräumens (höchstens einmal am Tag) |
| `.tmp-*` | kurzlebige Temp-Dateien beim atomaren Schreiben der JSON-Dateien; `guard-log.jsonl.tmp` beim Aufräumen des Logs. Beide verschwinden mit dem Umbenennen |
| `baseline.json` | Ausgangsstand der Modellanteile (`paths.baseline_file()`, geschrieben von `costs --baseline`) |

Die Mac-App legt außerhalb des Datenordners nur an:

| Ort | Inhalt |
|---|---|
| `~/Applications/TokenTempo.app` | die gebaute App (`app/build.sh`) |
| Login-Item (kein Pfad: beim System über `SMAppService` angemeldet) | Einstellung „Bei Anmeldung starten“; Zustand und Umschalten kommen vom System |
| `~/Library/Application Support/io.github.muellerei.tokentempo/first-run-done` | Marke des ersten Starts: Ohne sie schaltet die App die Anmeldung einmal ein |
| `~/Library/WebKit/io.github.muellerei.tokentempo`, `~/Library/Caches/io.github.muellerei.tokentempo` | Speicher der Oberfläche (Darstellungs-Einstellungen, letzter Zustand für die Mitteilung) und Caches |

`uninstall.sh` entfernt das Login-Item immer, mit `--purge` auch die übrigen Orte der Tabelle.

## Module (`src/tokentempo`)

| Modul | Aufgabe |
|---|---|
| `paths.py` | Datenordner (`TOKENTEMPO_HOME` für Tests) und Dateipfade |
| `jsonio.py` | JSON und JSONL lesen, JSON atomar schreiben |
| `locking.py` | exklusive Dateisperre mit kurzer Wartezeit (`budget.json`, `guard-log.jsonl`) |
| `config.py` | Einstellungen mit sicheren Standards und Bereichsprüfung |
| `model.py` | `Window`, `Snapshot` |
| `sources.py` | Statusline-JSON, Zugangsdaten, Usage-Endpunkt |
| `store.py` | SQLite-Verlauf, schreibt nur Änderungen |
| `sessionlogs.py` | Reader der Session-Logs (Zeit, Token-Zahlen, Modell, Branch, Subagent, Projekt; nie Inhalt), Kaltstart |
| `costs.py` | Token-Kosten aus demselben Reader; Baseline der Modellanteile; Kosten je Projekt, Branch und Rolle (`costs`) |
| `guard.py` | Bremse für Subagenten (PreToolUse-Hook): effektives Modell, laufende Subagenten, Entscheidung |
| `mcp.py` | nur lesender MCP-Server auf stdio (JSON-RPC mit Standardbibliothek) über dieselben Funktionen wie die Kommandos |
| `forecast.py` | Profil, Prognose (Mischung), Band, `k` und Höhen früherer Wochen, Rekonstruktion, Schätzungen, Rhythmus |
| `benchmark.py` | täglicher Prüfstand: Fehler je Regel, Fehler nach Abstand, Abdeckung, Hinweis, `jump_share` |
| `forecasts.py` | Prognose für den aktuellen Stand, gemeinsam für alle Ausgaben |
| `budget.py` | Budgetlage für Agenten (`budget.json`): Lage mit Hysterese, engstes Fenster, Entscheidungs-Flags; Reserve (Faktor nach einem Verbrauch) und `typical_week` (Tokens und Limit-Prozent einer typischen Woche) |
| `i18n.py` | Texte Deutsch/Englisch, Symbole, Zahlenformate (Dezimalkomma, Tausenderpunkt) |
| `guardstats.py` | Rückblick auf die Bremse aus `guard-log.jsonl` (Starts je Entscheidung, Familie, Lage); eigenes Modul, damit der Hook `guard.py` klein bleibt |
| `doctor.py` | Einrichtung prüfen (`doctor`): je Punkt eine Prüffunktion, nur lesend; aus `~/.claude.json` wird nur der Eintrag `tokentempo` gelesen |
| `render.py` | statische Detailseite (SwiftBar) |
| `app.py` | Statusline-Hook, Sammler, Bootstrap, JSON-Export, Menü, Einstellungen setzen; `reserve` (Faktor nach einem Verbrauch, gemeinsam für `budget --reserve...` und MCP) |

Kommandos in `cli.py`: `statusline`, `collect`, `bootstrap`, `menu`, `json`, `detail`, `config`, `budget`, `costs`, `guard-stats`, `doctor`, `mcp`, `guard`.
Beschreibung und Schema: [cli.md](cli.md).

## Technologiestack

| Bereich | Technik | Bemerkung |
|---|---|---|
| Kern | Python ≥ 3.9, nur Standardbibliothek | keine Pakete zu installieren; der Installer sucht Homebrew- oder System-Python |
| Speicher | SQLite (`sqlite3` aus der Standardbibliothek), JSON-Dateien | alles lokal im Datenordner, JSON atomar geschrieben |
| Zeitsteuerung | launchd (macOS) | LaunchAgent, alle 15 Minuten |
| Anbindung Claude Code | Statusline-Kommando in `~/.claude/settings.json`, Session-Logs | |
| Mac-App | HTML, CSS, JavaScript (ohne Bundler, ohne Framework) in einer Tauri-Hülle, Rust | Tauri 2.13.0 mit den Plugins `notification`, `global-shortcut`, `single-instance`, dazu `objc2-service-management` für das Login-Item; nur macOS, lokal gebaut (`app/build.sh`), nur ad hoc signiert mit fester Kennung `io.github.muellerei.tokentempo`, nicht notarisiert; keine Netzquellen (CSP) |
| Menüleiste alternativ | SwiftBar-Plugin (Shell) | optional |
| Installation | Bash (`install.sh`, `uninstall.sh`) | nur macOS |
| Tests | `unittest` | ohne Netz, ohne echte Claude-Daten |

Die Mac-App braucht weder die Claude-Desktop-App noch Python in der Hülle: Sie spricht den Kern nur über die
Kommandozeile an (Vertrag: [cli.md](cli.md)). Ein späterer Kern in einer anderen Sprache bräuchte an der Hülle nichts zu
ändern, solange er diesen Vertrag erfüllt.

## Tests

```bash
cd tests && python3 -m unittest            # Kern
cd app/src-tauri && cargo test             # Hülle: Liste der Kern-Aufrufe, Zeitlimit, Prozessgruppe, Rechte
cd app/ui && node --test                   # Adapter desktop.js gegen eine nachgebaute Hülle
```

Die Python-Tests laufen mit Python 3.9 und neuer, ohne Netz und ohne echte Claude-Daten. `TempHomeTestCase` gibt jedem Test einen
eigenen Datenordner und schirmt die echten Session-Logs unter `~/.claude` ab. Fremde Cache-Dateien liest kein
Test, weil `shared_caches` ohne eigene `config.json` leer ist. Ohne diese Abschirmung hingen Ergebnis und
Laufzeit vom Rechner ab (gemessen 30.11.2026: 7 rote Tests, knapp 5 Minuten statt unter einer Sekunde; damals
stand noch ein Cache-Pfad in der Vorgabe).
