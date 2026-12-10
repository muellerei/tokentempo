# Prognose

## Begriffe

- **Verbrauch:** aktueller Prozentwert des Fensters.
- **Plan bis 100 %:** so viel dürftest du jetzt verbraucht haben, um beim Reset genau 100 % zu erreichen, verteilt nach deinem üblichen Wochenrhythmus (fairer Pace). Ohne gelernten Rhythmus: gleichmäßig über die Zeit.
- **Prognose beim Reset:** wo du landest, wenn du so weitermachst wie üblich. Sie ist eine Mischung aus der Menge, die in früheren Wochen noch kam, und dem Anteil, den du bisher erreicht hast (Abschnitt „Prognose: Mischung aus Menge und Anteil“).
- **Tempo-Faktor:** `(100 − Verbrauch) / (Prognose − Verbrauch)`. Wie viel schneller (>1) oder langsamer (<1) du sein dürftest.

## Richtung

| Symbol | Wort | Bedingung |
|---|---|---|
| ↗ | Luft nach oben | Faktor ≥ 1,25 |
| → | im Plan | 1 ≤ Faktor < 1,25 |
| ↘ | bremsen | Faktor < 1 |
| ■ | Limit erreicht | Verbrauch ≥ 100 % |
| … | zu früh | noch kein eigener Verbrauch in der Woche (die Mischung hat dann keinen Wert), oder es gibt keine vergleichbaren früheren Wochen und es sind noch keine 10 % der Zeit vergangen, ab denen der Anteil-Wert einspringt |

## Wie die Prognose mit jeder Woche besser wird

Die Prognose stützt sich auf zwei Quellen, die verschiedene Fragen beantworten:

- **Claude-Code-Verlauf** (Session-Logs der letzten Wochen): zeigt, **wann** in der Woche du arbeitest, etwa
  „montags wenig, mittwochs viel“. Er misst aber Aktivität, nicht den Limit-Stand. Modell-Mix, Nutzung in claude.ai
  und in der Desktop-App fehlen darin. Deshalb zählt jede dieser Wochen nur halb.
- **Beobachtete Woche:** eine Woche, die tokentempo von Anfang bis Ende selbst gemessen hat. Sie zeigt, **wie viel
  vom Limit** deine Arbeit tatsächlich kostet, und zählt voll. Sie ersetzt die Woche aus dem Verlauf für denselben
  Zeitraum: Das Wissen wird nicht nur mehr, sondern genauer.

Eine Woche zählt als voll beobachtet, wenn die Messung höchstens 48 Stunden nach Wochenbeginn oder bei höchstens
10 % Verbrauch begann. Startet tokentempo mitten in einer Woche, fehlt deren Anfang. Eine solche Woche zählt mit
dem Teil, den sie gemessen hat, und ihr Endstand ist ihre letzte Messung:

- **Rhythmus:** ab der Stunde ihrer ersten Messung trägt sie bei, mit dem Anteil dieser Stunden als Gewicht (eine
  Woche, die bei Stunde 120 beginnt, zählt etwa 0,29). Für die Stunden davor gilt ihre eigene Claude-Code-Kurve mit
  halbem Gewicht, falls es sie gibt, sonst nichts.
- **Üblich um diese Zeit:** Mittel der Höhen früherer Wochen zur aktuellen Stunde, gemessen oder aus dem Verlauf geschätzt. Das ist dieselbe Größe `S̄`, mit der die Mischung rechnet (Abschnitt unten).
- **Mischung:** jede frühere Woche, gemessen oder geschätzt, geht mit ihrer Höhe je Stunde ein. Bei einer spät
  gestarteten Woche gilt vor dem Messbeginn der erste Messwert mal der Log-Anteil dieser Stunden, ohne Log der Anteil
  des Profils.
- **Treffergenauigkeit (`accuracy`):** jede Woche wird nur an der Wochenmitte geprüft, nur wenn sie diese Stunde
  gemessen hat, gegen ihren Endstand und mit den Höhen und dem `k` der Wochen davor.

Nur `weeks_of_history` zählt weiter allein die voll beobachteten Wochen. Die Prozentzahl des Vertrauens ist intern
und erscheint nirgends. Was die Anzeige ab wann zeigt, gezählt in Wochen, die die jeweilige Stunde gemessen haben:

| Wochen mit Messung | Was erscheint |
|---|---|
| 0 | Rhythmus nur aus dem Claude-Code-Verlauf; Band aus Tabelle B (an Log-Wochen gemessen, nicht an deinen Messungen) |
| 1 | „Üblich um diese Zeit“, sobald es frühere Wochen gibt; die Woche prägt den Rhythmus, und `k` kommt aus ihren gemessenen Stunden |
| ab dem ersten gemessenen Tag | das Band lernt täglich aus deinen Messungen (Prüfstand, siehe unten), ohne Mindestzahl an Wochen |
| 5 | Treffergenauigkeit `accuracy`, sobald drei dieser Wochen prüfbar sind (gemessen zur Wochenmitte); Stufe 3. Sie steuert das Hochstufen für Agenten und steht nicht in der Anzeige |
| 8 | keine Woche aus dem Verlauf mehr, nur noch echte Wochen |

Der größere Gewinn liegt bei den ersten Wochen: Das Band wird mit jedem gemessenen Tag enger, wo deine Wochen
regelmäßig sind, und `k` hält frühere Wochen fest, statt sie mit der laufenden Woche wandern zu lassen. Die Formeln
dazu stehen in den nächsten Abschnitten.

## Fairer Pace und Lernen

Das Wochenprofil ist ein gewichteter Mittelwert aus kumulierten Anteilskurven (Anteil des Wochenverbrauchs bis Stunde h):

| Baustein | Gewicht |
|---|---|
| gleichmäßiges Tempo (Vorannahme) | 1,0 |
| Woche aus dem Claude-Code-Verlauf (bis 8) | je 0,5 |
| selbst beobachtete Woche | je 1,0 |
| angebrochene Woche (Messbeginn mitten in der Woche) | 1,0 je gemessener Stunde, 0,5 je Stunde mit eigener Claude-Code-Kurve davor |

Das Profil wird je Stunde über die Kurven gemittelt, die diese Stunde kennen. Weil die Stunden über unterschiedliche
Wochen mit unterschiedlichen Wochenmengen gemittelt werden, kann der Mittelwert stellenweise fallen. Danach wird er
deshalb monoton gemacht (laufendes Maximum) und bei Stunde 168 auf genau 1 gesetzt: Der Verbrauch fällt nie, und jede
Woche endet bei ihrem eigenen Gesamtwert.

- Jede neue Woche verschiebt das Profil ein Stück: Die Prognose wird **kontinuierlich** besser, ohne feste Stufen.
- **Vertrauen** (`confidence`) = Evidenz / (Evidenz + 2), Evidenz = Summe der Gewichte ohne Vorannahme. Es steuert die Budget-Entscheidung (`decision_allowed`), geht nicht in die Breite des Bands ein und wird nicht angezeigt: Die Zahl ist eine Materialmenge, keine Trefferwahrscheinlichkeit (`measured_days` und `log_weeks` bleiben im JSON, siehe [cli.md](cli.md)).
- **Profil-Anteil:** `Verbrauch / Profilanteil(jetzt)` ist der Anteil-Wert. Er bleibt als Rückfall und als unterer Anker des oberen Bandrands (nächster Abschnitt).

## Prognose: Mischung aus Menge und Anteil

Der Anteil allein schließt aus einem ruhigen Wochenbeginn auf eine ruhige Woche und aus einem starken auf eine
starke. Die Menge allein (Verbrauch plus der Rest, der in früheren Wochen noch kam) ignoriert, wie diese Woche läuft.
Die Mischung verbindet beide:

`Endwert = Verbrauch + R̄ · (Verbrauch / S̄)^β`

`S̄` ist der mittlere Stand früherer Wochen zur aktuellen Stunde, `R̄` ihr mittlerer Rest bis zum Wochenende, beides
in Prozent aus den Höhen je Stunde (höchstens die letzten 10 Wochen, gemessene und geschätzte). `β = 0` ist die
Menge, `β = 1` fast der Anteil. β ist fest 0,5: Auf zehn Log-Wochen lag die Mischung mit 0,5 bei 15,9 % mittlerem
Fehler, der Anteil bei 27,2 % und die Menge bei 52,0 %; rollierend gewählt lag β in den ersten Wochen zwischen 0,10
und 0,25 (siehe [ADR 0004](adr/0004-the-week-end-is-forecast-from-a-blend.md)). Der Prüfstand meldet nur, wenn ein anderes β klar besser
trifft; die Rechnung ändert er nie.

Die Mischung teilt durch `S̄`, hat dafür aber einen Boden: Der Divisor ist `max(S̄, 3 % des mittleren Endstands)`.
Ein sehr kleines `S̄` (eine ruhige Stunde weniger Wochen) ist fast zufällig und würde den Punkt hebeln; mit dem Boden
verschiebt ein Punkt Verbrauch die Prognose um etwa 10 statt 33 Punkte (gemessen an einer echten Woche). Die Prognose
ist dann grob und ihr Band breit, aber sie springt nicht. Liegt `S̄` unter dem Boden und ist noch nichts verbraucht,
gibt es keinen Wert (die Formel gäbe 0 und „Luft“ ohne Ende); ab dem ersten Verbrauch der Woche gibt es ihn. Ohne frühere
Wochen oder bei einem mittleren Endstand von 0 entfällt die Mischung.

Reihenfolge: Mischung, sonst linear (Verbrauch ÷ verstrichene Stunden × 168). Der Anteil-Wert (`Verbrauch / Profilanteil`)
ist nur dann der Punkt, wenn es keine vergleichbaren früheren Wochen gibt (keine Wochen oder alle mit Endstand 0, etwa
ohne `k`), und gilt auch dann erst ab 10 % der Wochenzeit und mit mindestens 3 % Profilanteil: Das Profil enthält einen
gleichmäßigen Vorlauf und erreicht 3 % früh, und die Teilung durch einen so kleinen Anteil springt. Mit vergleichbaren
Wochen springt der Anteil-Wert nie als Punkt ein, auch nicht, wenn die Mischung keinen Wert hat (dann `early`). Das
5-Stunden-Fenster hat keine früheren Fenster und wartet 10 % der Zeit ab. Richtung, Faktor, Limit-Zeit, Reserve und
Balken rechnen aus `point`; die Vorsicht nach oben steckt allein im Band.

Die Kurve läuft von `Verbrauch` zu `point` entlang der Form des Profils.

## Band: Breite nach Tagen bis zum Reset

Der obere Rand ist `max(Anteil-Wert, point + w)` (der Anteil-Wert nur ab 10 % der Zeit und bei mindestens 3 % Profilanteil, sonst `point + w`), der untere `max(Verbrauch, point − w)`. Die halbe Breite
`w = max(2, e)` hat ein Minimum von 2 Punkten. `e` hängt von den ganzen Tagen `h` bis zum Reset ab
(`h = aufrunden((168 − Stunde) / 24)`, 1 bis 7):

| Tage bis zum Reset | 7 und 6 | 5 | 4 | 3 | 2 | 1 |
|---|---|---|---|---|---|---|
| Tabelle B, Anteil von `point` | 0,41 | 0,17 | 0,09 | 0,09 | 0,09 | 0,08 |

Tabelle B beruht auf zehn Log-Wochen, acht davon bewertet. Sie ist die Vorannahme, nicht die Anzeige: Mit jedem
gemessenen Tag mischt sich der gemessene Fehler des Prüfstands (`by_distance`) dazu:

`e(h) = (n · e_gemessen + 7 · Tabelle(7 − h) · point) / (n + 7)`

`n` zählt Starttage mit diesem Abstand, `e_gemessen` ist ihr mittlerer Fehler in Punkten. Das Gewicht 7 für die
Tabelle ist gesetzt, nicht gemessen. Ohne gültige Prüfstand-Datei gilt allein die Tabelle. Das Vertrauen
(`confidence`) geht nicht mehr in die Breite ein.

## Benchmark: wie gut hätte jede Regel getroffen

Einmal am Tag rechnet der Sammler (`collect`) im Hintergrund nach, wie genau jede Regel auf deinen Daten getroffen
hätte, ohne Blick nach vorn: Ein Fall sieht nur Daten bis zu seinem Startpunkt. `k` kommt aus gemessenen Stunden vor
dem Start (die geprüfte Woche zählt nur im Kaltstart, nur bis zum Start), und die Höhen früherer Wochen enthalten nie
die Zielwoche. Ergebnis ist `benchmark.json` (Format in [cli.md](cli.md)); `tokentempo benchmark` zeigt es als
Tabelle.

- **Feste Kandidaten:** Mischung (β 0,5), Anteil (β 1), Menge (β 0), linear, Endwert der Vorwoche und Mittel früherer
  Endwerte. Neue Kandidaten gibt es nur über eine Spec. Der Fehler ist relativ zum Endstand, an den Stunden 24 bis
  156 im Abstand von 6 Stunden, je Tag der Woche und je Woche.
- **Erster Tag je Stunde:** Die Prognose erscheint schon in den ersten Stunden der Woche (Mischung, sonst
  Anteil-Wert). Ihren Fehler rechnet der Prüfstand für die Stunden 1 bis 24 einzeln mit, über dieselben Wochen
  wie oben; jede neu gemessene Woche verbessert die Zahlen von selbst.
- **Fälle nach Abstand:** von jedem gemessenen Zeitpunkt zu jedem späteren gemessenen Zeitpunkt desselben Fensters,
  in Punkten. `e_gemessen(h)` mittelt je Starttag (24-Stunden-Block ab Fensterbeginn) und dann über die Starttage.
  Ein Fall mit Abstand `h` passt nur in die Starttage 0 bis 7 − `h`: Die zweite Wochenhälfte lernt in Tagen, der
  Wochenbeginn in Wochen.
- **Abdeckung:** Anteil der Fälle je Starttag, deren gemessener Wert unter dem oberen Rand lag, wobei `e` nur aus
  früheren Starttagen kommt.
- **Hinweis:** Senkt ein anderes β (0,3 bis 0,7) den mittleren Fehler zum Wochenende über mindestens vier gemessene
  Wochen um mehr als 2 Punkte, steht es im Ergebnis. β bleibt fest; der Hinweis ändert keine Rechnung.
- **Sprünge (`jump_share`):** Summe der Zuwächse von mindestens 2 Punkten zwischen zwei Messungen desselben Fensters
  geteilt durch den Verbrauch der Woche. Obere Schätzung für Verbrauch außerhalb von Claude Code (siehe
  [datenquellen.md](datenquellen.md)).
- **Version und Alter:** Die Prognose liest die Datei nur, wenn `bench_version` stimmt und `generated_at` höchstens
  48 Stunden zurückliegt. Sonst gilt Tabelle B. Ändert sich Fallbildung oder Fehlermaß, steigt `bench_version`, und
  die Zahlen der alten Version stehen neben den neuen.

## Satz unter dem Balken

Die Detailansicht und die App zeigen einen Satz statt einer Aufzählung des Gelernten:
„Beim Reset wahrscheinlich 80 %, im ungünstigen Fall 95 %.“ Wird der obere Rand auf ganze Prozent gerundet 100 oder
mehr, steht „im ungünstigen Fall ist das Limit vor dem Reset erreicht“, ohne oberen Rand nur der erste Teil. Zu früh
in der Woche bleibt der Satz „Die Woche hat gerade erst begonnen.“, am Limit entfällt er. Halbe Werte werden
aufgerundet (52,5 gibt 53). Die Kopfzeile zeigt weiter die Spanne `low` bis `high`.

## Kaltstart aus den Session-Logs

- Beim ersten Start (und dann höchstens täglich, bis 5 voll beobachtete Wochen vorliegen) liest tokentempo `~/.claude/projects/**/*.jsonl` der letzten 12 Wochen.
- Gewicht pro Antwort: `input + output + cache_creation + 0,1 · cache_read`, entdoppelt über `message.id` + `requestId`.
- Gespeichert werden nur stündliche Summen in `session_history.json`.
- Daraus entstehen: der Rhythmus (Heatmap), Profil-Wochen (Gewicht 0,5) und die folgenden Schätzungen.

## Schätzungen (nur Startbefüllung)

Alles Geschätzte ist sichtbar gekennzeichnet und wird durch echte Messungen ersetzt.

1. **Wochenanfang vor Messbeginn:** Beginnt die Messung mitten in der Woche, wird der Verlauf davor aus der Claude-Code-Aktivität dieser Woche (sonst aus dem Profil) rekonstruiert und auf den ersten echten Wert skaliert. Darstellung dünner und heller, Legende „vor Messbeginn geschätzt“. Gilt nur, wenn der erste Wert ≥ 1 % ist.
2. **Tempo letzte 24 h:** nutzt diese Rekonstruktion und trägt dann den Hinweis „teils geschätzt“.
3. **Frühere Wochen ohne Messung:** Aktivität der Woche mal `k`, dem Prozent je Einheit Claude-Code-Aktivität. `k` ist die Summe der gemessenen Zuwächse geteilt durch die Aktivität derselben Stunden, über alle fertigen gemessenen Wochen, jede für sich und ab ihrer ersten Messung (ein Rückgang und sein Ausgleich heben sich auf, der Sprung beim Reset zählt nie). So wandern diese Wochen nicht mehr, wenn die laufende Woche Messwerte dazubekommt. Nur ohne eine solche Woche, und solange keine fertige gemessene Woche Log-Aktivität mit Zuwachs liefert, kalibriert die laufende Woche (`Verbrauch / Aktivität`, ab 5 % Verbrauch und 24 h Daten); dann bewegt sich `k` mit jeder Stunde. Darstellung schraffiert mit „~“. Fehlt dort die Nutzung in claude.ai und der Desktop-App, sind die Werte zu niedrig.
4. **Ersetzen:** Jede Woche mit mindestens einer Messung hat als Endstand ihre letzte Messung, ohne Grenze für Beginn
   oder Ende der Messung (nicht schraffiert). Gespeichert wird nur bei Änderung, eine Lücke danach heißt also „keine
   Änderung gesehen“. Nur Wochen ganz ohne Messung bleiben geschätzt. Nach etwa 8 Wochen ist nichts mehr geschätzt.

Die Kachel „Üblich um diese Zeit“ zeigt `S̄`, also denselben Wert, an dem die Mischung rechnet, ohne den Boden: Die Kachel zeigt den echten Wert, auch wenn die Mischung mit dem Boden teilt. Steckt in dem Mittel eine geschätzte Woche (nur aus dem Verlauf oder vor ihrem Messbeginn rekonstruiert), steht „~“ vor der Zahl, wie bei den früheren Wochen im Verlauf.

## Verworfen bei der Wochenkurve

Die Begründungen zu Mischung, festem β und Modellsuche stehen in [ADR 0004](adr/0004-the-week-end-is-forecast-from-a-blend.md), die zur Breite des Bands in [ADR 0005](adr/0005-the-band-narrows-by-days-until-the-reset.md). Dazu kommt:

- **Tabelle der Beobachtungszeiträume:** hätte fast jede Pause als „Verbrauch nach Lücke“ gezählt (jede Pause endet
  mit +1 aus dem Bruchteil davor), und `parse_statusline` setzt `observed_at` auf die Aufrufzeit, auch wenn eine
  untätige Sitzung einen alten Wert schickt. Stattdessen `jump_share` als obere Schätzung
  ([datenquellen.md](datenquellen.md)).
- **Sicheres Lesen vor dem Reset** (erzwungenes Lesen 30 Minuten vorher, Marke „Ende unsicher“): hätte eine Woche,
  deren letzte Nutzung Mittwoch früh lag (etwa 07:53), fälschlich als unsicher markiert. Der letzte Wert ist das
  Wochenende, wie `measured_weeks` es annimmt.
- **Bandbreiten aus früheren Wochen zur selben Stunde** (49 / 24 / 15 / 6 / 9 / 7 % je Tag): beruhten auf nur 2 bis 7
  früheren Wochen je Zeitpunkt, zu dünn. Tabelle B (0,41 / 0,17 / 0,09 / 0,09 / 0,09 / 0,08) beruht auf 10 Log-Wochen,
  8 davon bewertet.
- **Kalender als Eingabe:** nicht jetzt; erst messen, ob die Rechnung ohne Kalender gut genug wird.
- **Trefferanzeige in der App** („Bisher im Schnitt ±X“): beantwortet nicht, ob die Tokens bis zum Reset reichen, und
  nur das zählt beim Blick in die App.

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
