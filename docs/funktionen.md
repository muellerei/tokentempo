# Funktionen

Alles in diesem Dokument zeigt die Mac-App (`app/`). Sie liest nur, was `tokentempo json` liefert.

## Fenster und Aktualisierung

- **Fenster:** 480 × 820, mindestens 380 breit, ohne Systemrahmen. Am oberen Streifen lässt es sich ziehen. `⌘W` und
  Schließen verbergen es, die App läuft weiter; ein Klick aufs Dock-Symbol holt es zurück, `⌘Q` beendet die App.
- **Aktualisierung:** alle 3 Minuten, auch bei verborgenem Fenster (die Hülle gibt den Takt vor). Dazu der Knopf
  „Aktualisieren“ im Fuß und „TokenTempo > Jetzt aktualisieren“ im App-Menü; beide fragen den Kern mit `collect --force`.
- **Ohne Kern:** Beispieldaten und der Terminalbefehl für den Installer, ohne Knopf zum Einrichten.
- **Einzelinstanz:** Ein zweiter Start öffnet kein zweites Fenster, sondern holt das Fenster der laufenden App nach vorn.
- **Anmeldung:** Die App startet nach der Anmeldung von selbst (Einstellung „Bei Anmeldung starten“, beim ersten Start an).
  Der Zustand kommt vom System, nicht aus der App.

## Menüleiste

- **Symbol:** ein Mini-Balken, gefüllt bis zum aktuellen Verbrauch, mit einem Strich an der Plan-Marke. Er ändert sich mit den Daten (Vorlagen-Bild, macOS färbt es passend zur Menüleiste).
- **Text daneben** (einstellbar): Richtungspfeil, Verbrauch, Prognose beim Reset, 5-Stunden-Wert. Beispiel: `→ 44 % ▸ 96 %`.
- **Nur bei Handlungsbedarf** (Option): Werte erscheinen erst bei „↘ bremsen“ oder „■ Limit erreicht“, sonst nur der Mini-Balken.
- **Klick (Standard, wie ein Popover):** blendet das Fenster unter dem Eintrag ein (oben rechts, wenn ein Menüleisten-Manager den Eintrag versteckt); ein zweiter Klick, ein Klick daneben oder Esc blendet es wieder aus. Abschaltbar in den Einstellungen.
- **Alternativ Menü** (Einstellung „Menü öffnen“): Zustand in Worten, Verbrauch und Plan, Prognose, „Details öffnen“, „Jetzt aktualisieren“, „Einstellungen …“. macOS erlaubt nur eins von beiden: Klick-Aktion oder Menü.

Hinweis: Der Eintrag lebt nur, solange die App läuft. Menüleisten-Manager (Ice, Bartender, Hidden Bar) können ihn verstecken, siehe [installation.md](installation.md#fehlerbehebung).

## Warnung in der Statusline von Claude Code

Wird es eng, hängt die Statusline ein Segment an, beim verketteten Skript an dessen Ausgabe, sonst an die eigene
Anzeige. Solange nichts eng ist, bleibt die Zeile unverändert. Höchstens ein Segment, in dieser Reihenfolge:

| Lage | Segment |
|---|---|
| ein Fenster am Limit | `■ Limit` (rot, fett) |
| engstes Fenster knapp (Faktor unter 1), Bremse an | `▲ knapp, Bremse aktiv` (rot) |
| engstes Fenster knapp, Bremse aus | `↘ knapp` (gelb) |
| Lage seit über 60 Minuten unbekannt, Bremse an | `? Budget` (grau) |

Bei beiden „knapp“-Segmenten steht dahinter der erwartete Limit-Zeitpunkt des engsten Fensters in Ortszeit, heute nur die Uhrzeit
(`Limit ~14:00`), sonst mit Wochentag (`Limit ~Do 14:00`); ohne `limit_at` oder bei einem Zeitpunkt in der Vergangenheit bleibt
es beim Segment. Die Lage stammt aus `budget.json`, also dieselbe, nach der sich Agenten richten. Der Text trägt die Bedeutung
auch ohne Farbe. Abschalten mit `tokentempo config statusline_warning false`. Ohne Segment kostet das keine
messbare Zeit, mit Segment rund 5 ms (Sprache ermitteln); die Zeitangabe kommt aus `budget.json` und kostet unter 0,1 ms.

## Detailansicht (App-Fenster)

Die Abschnitte 10 (Bremse) und 11 (Kosten) liefert `tokentempo json` als Felder `guard_stats` und `costs`; die App zeichnet sie daraus. Dieselben Abschnitte stehen auch in der statischen Seite, die `tokentempo detail --open` erzeugt (SwiftBar), dort als HTML aus denselben Daten.

1. **Kopf:** Reset-Zeitpunkt, Restzeit, Anteil vergangener Zeit, Abo (aus den Claude-Code-Zugangsdaten).
2. **Richtung:** Abzeichen mit Pfeil und Wort, dazu der Tempo-Faktor (z. B. `×1,06`) und ein erklärender Satz.
3. **Pace-Balken:** Verbrauch (voll), Plan bis 100 % (Marke), Prognose beim Reset (schraffiert), darunter die Erklärung der Plan-Marke.
4. **Prognosesatz:** ein Satz, wo du beim Reset wahrscheinlich landest und wo im ungünstigen Fall („Beim Reset wahrscheinlich 80 %, im ungünstigen Fall 95 %.“). Zu früh in der Woche der Hinweis darauf, am Limit entfällt er.
5. **Verlauf diese Woche:** Verbrauchskurve, Plan-Kurve nach deinem Rhythmus, Prognose mit Unsicherheitsband. Vor dem Messbeginn geschätzte Stunden sind dünner und heller gezeichnet.
6. **Kacheln:** Tagesbudget bis zum Reset, Reserve beim Reset (oder voraussichtlicher Limit-Zeitpunkt), Tempo der letzten 24 h, üblicher Wert um diese Zeit der Woche.
7. **5-Stunden-Fenster:** nur wenn die Daten es enthalten (bei Ultra in der Regel nicht).
8. **Frühere Wochen:** Endstände; geschätzte Wochen schraffiert mit „~“. Der gestrichelte Balken für diese Woche fehlt in der frühen Phase; der Hinweis darunter sagt dann „Prognose folgt“.
9. **Dein Rhythmus:** Heatmap Wochentag × Uhrzeit.
10. **Bremse:** wie oft die Bremse bei Subagent-Starts der letzten 7 Tage nichts tat, einen Hinweis gab oder nachfragte, je Entscheidung und je angeforderter Familie; ohne Starts ein kurzer Hinweis.
11. **Kosten:** die letzten 7 Tage in gewichteten Tokens: Modellmix (Anteil je Modellfamilie, Hauptsitzung und Subagenten getrennt), die 5 größten Posten je Feature (Projektordner und Branch, nur der letzte Ordnername) und je Rolle; ohne Kosten ein kurzer Hinweis. Die Daten kommen aus derselben Auswertung wie `tokentempo costs --json`. Das Lesen der Verläufe dauert einige Sekunden (gemessen kalt 3 bis 6 s je Aufruf), deshalb gilt das Ergebnis 15 Minuten aus `costs-cache.json`; innerhalb dieser Zeit erzeugt `tokentempo detail` die Seite ohne Mehraufwand, das Fenster der Kosten hinkt dann bis zu 15 Minuten nach.
12. **Fuß:** Quelle und Alter der Daten, Zeitpunkt der letzten Abfrage, „Aktualisieren“.

## Dock

- Eigenes Symbol (Balken mit Pfeil); die App erscheint auch in `⌘Tab`.
- **Abzeichen** (einstellbar): aus, nur bei Handlungsbedarf, nur Pfeil (Standard), Pfeil und Prozent. Farbe (Rot) und Position gibt macOS vor. Es erscheint nur, wenn in Systemeinstellungen > Mitteilungen > TokenTempo „App-Symbol mit Kennzeichen“ an ist.

## Mitteilungen

Nur bei einem Wechsel zu „↘ bremsen“ oder „■ Limit erreicht“, nicht bei jedem Update. macOS zeigt sie nur für die App aus `~/Applications`.

## Tastenkürzel

- `⌥⇧T` holt das Fenster nach vorn (global).
- `⌘,` öffnet die Einstellungen, ebenso „TokenTempo > Einstellungen …“ im App-Menü.
- `⌘W` verbirgt das Fenster, `⌘Q` beendet die App, `Esc` verbirgt das Fenster (abschaltbar, siehe Menüleiste).

## Bewusst nicht enthalten

- Keine To-do-Vorschläge, keine Analyse von Projekten oder Inhalten.
- Keine Farbe als einziges Signal.
