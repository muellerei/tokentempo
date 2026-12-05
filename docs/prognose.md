# Prognose

## Begriffe

- **Verbrauch:** aktueller Prozentwert des Fensters.
- **Plan bis 100 %:** so viel dürftest du jetzt verbraucht haben, um beim Reset genau 100 % zu erreichen, verteilt nach deinem üblichen Wochenrhythmus (fairer Pace). Ohne gelernten Rhythmus: gleichmäßig über die Zeit.
- **Prognose beim Reset:** wo du landest, wenn du so weitermachst wie üblich.
- **Tempo-Faktor:** `(100 − Verbrauch) / (Prognose − Verbrauch)`. Wie viel schneller (>1) oder langsamer (<1) du sein dürftest.

## Richtung

| Symbol | Wort | Bedingung |
|---|---|---|
| ↗ | Luft nach oben | Faktor ≥ 1,25 |
| → | im Plan | 1 ≤ Faktor < 1,25 |
| ↘ | bremsen | Faktor < 1 |
| ■ | Limit erreicht | Verbrauch ≥ 100 % |
| … | zu früh | weniger als 10 % der Zeit vergangen |

## Wie die Prognose mit jeder Woche besser wird

Die Prognose stützt sich auf zwei Quellen, die verschiedene Fragen beantworten:

- **Claude-Code-Verlauf** (Session-Logs der letzten Wochen): zeigt, **wann** in der Woche du arbeitest, etwa
  „montags wenig, mittwochs viel“. Er misst aber Aktivität, nicht den Limit-Stand. Modell-Mix, Nutzung in claude.ai
  und in der Desktop-App fehlen darin. Deshalb zählt jede dieser Wochen nur halb.
- **Beobachtete Woche:** eine Woche, die TokenTempo von Anfang bis Ende selbst gemessen hat. Sie zeigt, **wie viel
  vom Limit** deine Arbeit tatsächlich kostet, und zählt voll. Sie ersetzt die Woche aus dem Verlauf für denselben
  Zeitraum: Das Wissen wird nicht nur mehr, sondern genauer.

Eine Woche zählt nur als beobachtet, wenn die Messung höchstens 48 Stunden nach Wochenbeginn oder bei höchstens
10 % Verbrauch begann. Startet TokenTempo mitten in einer Woche, fehlt deren Anfang, und sie zählt nicht. Die erste
beobachtete Woche ist deshalb meist die erste volle Woche nach der Installation.

Mit 8 Wochen aus dem Verlauf beginnt die Prognose-Sicherheit bei 67 % und steigt so:

| Beobachtete Wochen | Sicherheit | Was dazukommt |
|---|---|---|
| 0 | 67 % | Wochenrhythmus nur aus dem Verlauf |
| 1 | 69 % | erste echt gemessene Woche im Rhythmus |
| 3 | 73 % | Unsicherheitsband aus deiner echten Streuung statt nur aus einer Faustformel |
| 5 | 76 % | Rückblick-Test: Die Prognose wird an früheren Wochen nachgerechnet und ihre Treffergenauigkeit angezeigt |
| 8 | 80 % | keine Woche aus dem Verlauf mehr, nur noch echte Wochen |

Die Prozentzahl steigt langsam. Der größere Gewinn liegt bei 3 und 5 Wochen: Dann beruht die Spanne auf deinem
Verhalten, und die Treffsicherheit ist gemessen statt angenommen. Die Formeln dazu stehen im nächsten Abschnitt.

## Fairer Pace und Lernen

Das Wochenprofil ist ein gewichteter Mittelwert aus kumulierten Anteilskurven (Anteil des Wochenverbrauchs bis Stunde h):

| Baustein | Gewicht |
|---|---|
| gleichmäßiges Tempo (Vorannahme) | 1,0 |
| Woche aus dem Claude-Code-Verlauf (bis 8) | je 0,5 |
| selbst beobachtete Woche | je 1,0 |

- Jede neue Woche verschiebt das Profil ein Stück: Die Prognose wird **kontinuierlich** besser, ohne feste Stufen.
- **Prognose-Sicherheit** = Evidenz / (Evidenz + 2), Evidenz = Summe der Gewichte ohne Vorannahme. Anzeige: niedrig < 34 %, mittel < 67 %, hoch.
- **Prognose:** `Verbrauch / Profilanteil(jetzt)`.
- **Unsicherheitsband:** halbe Breite `2 + (Prognose − Verbrauch) · (0,08 + 0,4 · (1 − Sicherheit))`; ab 3 eigenen Wochen zusätzlich aus den Quantilen (20 %/80 %) der Wochenverläufe.
- **Treffergenauigkeit** (Rückblick-Test): ab 5 eigenen Wochen, mittlere Abweichung der Prognose zur Wochenmitte.

## Kaltstart aus den Session-Logs

- Beim ersten Start (und dann höchstens täglich, bis 5 eigene Wochen vorliegen) liest TokenTempo `~/.claude/projects/**/*.jsonl` der letzten 12 Wochen.
- Gewicht pro Antwort: `input + output + cache_creation + 0,1 · cache_read`, entdoppelt über `message.id` + `requestId`.
- Gespeichert werden nur stündliche Summen in `session_history.json`.
- Daraus entstehen: der Rhythmus (Heatmap), Profil-Wochen (Gewicht 0,5) und die folgenden Schätzungen.

## Schätzungen (nur Startbefüllung)

Alles Geschätzte ist sichtbar gekennzeichnet und wird durch echte Messungen ersetzt.

1. **Wochenanfang vor Messbeginn:** Beginnt die Messung mitten in der Woche, wird der Verlauf davor aus der Claude-Code-Aktivität dieser Woche (sonst aus dem Profil) rekonstruiert und auf den ersten echten Wert skaliert. Darstellung dünner und heller, Legende „vor Messbeginn geschätzt“. Gilt nur, wenn der erste Wert ≥ 1 % ist.
2. **Tempo letzte 24 h:** nutzt diese Rekonstruktion und trägt dann den Hinweis „teils geschätzt“.
3. **Frühere Wochen:** Kalibrierung `aktueller Verbrauch / Claude-Code-Aktivität dieser Woche` (ab 5 % Verbrauch und 24 h Daten), multipliziert mit der Aktivität früherer Wochen. Darstellung schraffiert mit „~“. Fehlt dort die Nutzung in claude.ai und der Desktop-App, sind die Werte zu niedrig.
4. **Ersetzen:** Für jede selbst gemessene Woche entfällt die Schätzung. Nach etwa 8 Wochen ist nichts mehr geschätzt.

„Üblich um diese Zeit“ zeigt bewusst keine Schätzung, sondern erst nach 2 beobachteten Wochen echte Werte.

## 5-Stunden-Fenster

Lineare Hochrechnung, da kein Rhythmus gelernt wird. Wird nur angezeigt, wenn die Daten das Fenster enthalten.

## Lage für Agenten

`budget.json` (Schema in [cli.md](cli.md)) übernimmt die Richtung je Fenster als `lage`, aber mit Hysterese:
Eine Stufe wechselt erst, wenn der Faktor die Grenze (1,0 bzw. 1,25) um mehr als 0,05 überschreitet. So springt
die Lage nicht bei jedem Aufruf zwischen `→` und `↘`, wenn die Woche nahe Faktor 1 steht. Beginnt ein neues
Fenster oder ist die vorige Beobachtung veraltet, gilt wieder der Faktor allein. Der Hinweis ab 90 % Prognose hat
2 Prozentpunkte Hysterese.

Das 5-Stunden-Fenster zählt für die engste Lage erst ab 20 % verstrichener Zeit, weil die lineare Hochrechnung am
Anfang stark schwankt. Ob das Budget eine Modellwahl beeinflussen darf (`decision_allowed`), richtet sich nur nach
der Woche und ihrer Konfidenz; hochstufen (`upgrade_allowed`) erst, wenn die Genauigkeit an echten Wochen belegt
ist.
