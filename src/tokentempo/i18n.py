"""Minimal UI translations (German and English)."""

from __future__ import annotations

import os
import subprocess
import time
from typing import Dict, Optional

STRINGS: Dict[str, Dict[str, str]] = {
    "de": {
        "status.room": "Luft nach oben",
        "status.onpace": "im Plan",
        "status.ease": "bremsen",
        "status.limited": "Limit erreicht",
        "status.early": "zu früh",
        "explain.room": "Du könntest etwa {factor}-mal so schnell weitermachen und kämst beim Reset auf 100 %.",
        "explain.onpace": "Dein Tempo passt: Du landest beim Reset knapp unter 100 %.",
        "explain.ease": "Reduziere auf etwa {pct} deines Tempos, sonst ist das Limit vor dem Reset erreicht.",
        "explain.limited": "Das Limit ist erreicht. Weiter geht es nach dem Reset.",
        "explain.early": "Für eine Richtung ist es noch zu früh.",
        "bar.used": "verbraucht",
        "bar.target": "Plan",
        "bar.target_hint": "Plan bis 100 %",
        "bar.plan_note": "Plan: So viel dürftest du jetzt verbraucht haben, um beim Reset genau 100 % zu erreichen. Verteilt nach deinem üblichen Wochenrhythmus, also mit ruhigeren Nächten und Wochenenden.",
        "bar.plan_note_even": "Plan: So viel dürftest du jetzt verbraucht haben, um am Ende genau 100 % zu erreichen, gleichmäßig über die Zeit verteilt.",
        "bar.target_even": "Plan bis 100 %",
        "bar.forecast": "beim Reset",
        "status.none": "keine Daten",
        "week": "Wochenlimit",
        "five": "5-Stunden-Fenster",
        "used": "verbraucht",
        "elapsed": "Zeit vergangen",
        "forecast": "Prognose zum Reset",
        "reset": "Reset",
        "remaining": "noch",
        "reset_in": "Reset in {duration}",
        "daily_budget": "Tagesbudget",
        "per_day": "/ Tag",
        "limit_at": "Limit voraussichtlich",
        "reserve": "Reserve beim Reset",
        "points": "Punkte",
        "pace": "Tempo letzte 24 h",
        "pace.faster": "▲ schneller als dein Schnitt",
        "pace.slower": "▼ langsamer als dein Schnitt",
        "pace.same": "● wie dein Schnitt",
        "compare": "Üblich um diese Zeit",
        "compare.later": "nach 2 beobachteten Wochen",
        "compare.diff": "du: {diff}",
        "compare.same": "wie üblich",
        "conf.none": "Prognose-Sicherheit: niedrig. Noch nichts gelernt, deshalb wird gleichmäßiges Tempo angenommen.",
        "conf.text": "Prognose-Sicherheit: {level} ({pct}). Gelernt aus {own} beobachteten Wochen und {logs} Wochen Claude-Code-Verlauf.",
        "conf.own": "Prognose-Sicherheit: {level} ({pct}). Gelernt aus {own} beobachteten Wochen.",
        "conf.accuracy": " Bisher im Schnitt ±{acc} Punkte daneben.",
        "conf.low": "niedrig",
        "conf.mid": "mittel",
        "conf.high": "hoch",
        "stage.early": "Die Woche hat gerade erst begonnen. Eine Prognose folgt nach etwa 10 % der Zeit.",
        "source.statusline": "Statusline von Claude Code",
        "source.api": "Usage-Endpunkt",
        "source.probe": "Claude Code /usage",
        "source.cache": "Cache eines Statusline-Skripts",
        "history.estimated": "Schraffiert: geschätzt aus deinem Claude-Code-Verlauf, ohne Nutzung in claude.ai und der Desktop-App. Echte Wochen ersetzen die Schätzung nach und nach.",
        "source.age": "vor {age}",
        "stale": "Daten veraltet",
        "open_details": "Details öffnen",
        "refresh": "Jetzt aktualisieren",
        "api_on": "Usage-Endpunkt als Fallback: an",
        "api_off": "Usage-Endpunkt als Fallback: aus",
        "no_data": "Noch keine Daten. Nutze Claude Code einmal, dann erscheinen die Werte.",
        "no_data_short": "Claude ?",
        "warn.limited": "■ Limit",
        "warn.tight_brake": "▲ knapp, Bremse aktiv",
        "warn.tight": "↘ knapp",
        "warn.unknown": "? Budget",
        "guard.week": "Woche",
        "guard.five": "5-h-Fenster",
        "guard.limited": "tokentempo: Limit erreicht ({window}, {used}). Kein Verbot, falls Zusatznutzung aktiv ist oder das Fenster falsch erkannt wurde. Trotzdem starten?",
        "guard.ask": "tokentempo: {window} knapp (Prognose {forecast}, Faktor {factor}), {reason}. Trotzdem starten?",
        "guard.reason_model": "Lauf mit teurem Modell ({family})",
        "guard.reason_parallel": "schon {count} Subagenten laufen",
        "guard.hint_tight": "tokentempo: {window} knapp (Prognose {forecast}, Faktor {factor}). Ein günstigeres Modell oder weniger parallele Agenten schonen das Budget.",
        "guard.hint_high": "tokentempo: {window} bei Prognose {forecast}, noch im Plan (Faktor {factor}).",
        "costs.title": "Kosten der letzten {days} Tage (gewichtete Tokens, Cache-Lesen mit {cache}), gesamt {total}",
        "costs.summary": "Je Modellfamilie: {families}; Hauptsitzung {main}, Subagenten {subagents}",
        "costs.more": "+{n} weitere",
        "costs.filter": "Filter: {filters}",
        "costs.filter_project": "Projekt {value}",
        "costs.filter_branch": "Branch {value}",
        "costs.project": "Projekt",
        "costs.feature": "Feature",
        "costs.total": "gesamt",
        "costs.main": "Hauptsitzung",
        "costs.subagents": "Subagenten",
        "costs.roles_title": "Je Rolle und Modellfamilie (Subagenten)",
        "costs.role": "Rolle",
        "costs.model": "Modell",
        "costs.runs": "Läufe",
        "costs.weighted": "gewichtet",
        "costs.lage": "Lage beim Start",
        "costs.requested": "angefordert",
        "costs.factor": "Faktor",
        "costs.no_feature": "ohne Feature",
        "costs.no_branch": "ohne Branch",
        "costs.unknown_role": "unbekannt",
        "costs.no_data": "(keine Daten)",
        "costs.cmp_title": "Modellanteile im Vergleich zur Baseline (Anteil an allen gewichteten Tokens, Differenz in Prozentpunkten)",
        "costs.cmp_baseline": "Baseline: {window}",
        "costs.cmp_current": "Jetzt:     {window}",
        "costs.cmp_window": "ab {since}, {days} Tage",
        "costs.cmp_before": "Baseline",
        "costs.cmp_now": "jetzt",
        "costs.cmp_diff": "Differenz",
        "costs.cmp_none": "Keine Baseline vorhanden. Mit `tokentempo costs --baseline` anlegen.",
        "costs.cmp_invalid": "baseline.json ist unlesbar oder unvollständig. Mit `tokentempo costs --baseline --force` neu erheben.",
        "gs.title": "Bremse: {starts} Subagent-Starts {period}",
        "gs.title.one": "Bremse: {starts} Subagent-Start {period}",
        "gs.period": "in den letzten {days} Tagen",
        "gs.period.one": "in den letzten 24 Stunden",
        "gs.heading": "Bremse",
        "gs.empty": "Keine Starts {period} protokolliert.",
        "gs.decision": "Entscheidung",
        "gs.starts": "Starts",
        "gs.d.none": "nichts getan",
        "gs.d.hint": "Hinweis",
        "gs.d.ask": "Rückfrage",
        "gs.d.ask_unattended": "Rückfrage ohne Dialog (als Hinweis)",
        "gs.d.unbekannt": "unbekannt",
        "gs.by_family": "Je angeforderter Familie: {items}",
        "gs.by_lage": "Je Lage beim Start: {items}",
        "gs.crossing": "Entscheidung nach Familie",
        "reserve.branch": "Branch {branch}: {tokens} gewichtete Tokens in {days} Tagen, {measured} gemessene Features (mindestens {minimum})",
        "reserve.unknown": "Budget unbekannt: kein Zahlenwert.",
        "reserve.no_value": "{note}: kein Zahlenwert.",
        "reserve.line": "Reserve {pct} % des Wochenlimits{suffix}",
        "reserve.estimate": "grobe Schätzung",
        "reserve.no_basis": "keine Grundlage",
        "reserve.branch_not_found": "Branch im Fenster nicht gefunden",
        "reserve.ambiguous": "Branch in mehreren Projekten, Projekt angeben",
        "reserve.no_calibration": "keine Kalibrierung aus den Session-Logs",
        "reserve.factor": "Wochenfaktor danach: {factor}, jetzt {now} (Lage jetzt: {lage})",
        "reserve.factor_none": "Wochenfaktor danach: kein Wert (Lage jetzt: {lage})",
        "reserve.share": "Anteil: Branch-Tokens ÷ typische Woche ({tokens} Tokens ≈ {pct} % des Limits)",
        "guard.unattended": "Hier gibt es keinen Dialog: vor dem Start beim Nutzer nachfragen.",
        "plan": "Abo",
        "history": "Frühere Wochen (Endstand)",
        "history.empty": "Erscheint, sobald zwei volle Wochen protokolliert sind.",
        "rhythm": "Dein Rhythmus",
        "rhythm.empty": "Sammelt Daten ({days} von 14 Tagen).",
        "rhythm.note": "Je kräftiger das Feld, desto mehr Verbrauch.",
        "rhythm.logs": "Je kräftiger das Feld, desto mehr Aktivität. Vorläufig aus deinem Claude-Code-Verlauf.",
        "trend": "Verlauf diese Woche",
        "legend.used": "Verbrauch",
        "legend.fair": "Plan bis 100 % (nach deinem Rhythmus)",
        "legend.even": "Plan bis 100 % (gleichmäßig)",
        "legend.forecast": "Prognose",
        "legend.band": "Unsicherheit",
        "legend.reconstructed": "vor Messbeginn geschätzt",
        "pace.estimated": "teils geschätzt",
        "local_only": "Daten nur lokal gespeichert",
        "five.calc": "{elapsed} % der Zeit vorbei · hochgerechnet {fc} %",
        "updated": "Stand",
        "weekdays": "Mo,Di,Mi,Do,Fr,Sa,So",
        "this_week": "diese",
    },
    "en": {
        "status.room": "room to spare",
        "status.onpace": "on pace",
        "status.ease": "ease off",
        "status.limited": "limit reached",
        "status.early": "too early",
        "explain.room": "You could go about {factor} times as fast and still land on 100 % at the reset.",
        "explain.onpace": "Your pace fits: you land just below 100 % at the reset.",
        "explain.ease": "Ease off to about {pct} of your pace, or you hit the limit before the reset.",
        "explain.limited": "The limit is reached. It continues after the reset.",
        "explain.early": "Too early to tell a direction.",
        "bar.used": "used",
        "bar.target": "plan",
        "bar.target_hint": "plan to 100 %",
        "bar.plan_note": "Plan: how much you could have used by now to reach exactly 100 % at the reset, spread by your usual weekly rhythm, with quieter nights and weekends.",
        "bar.plan_note_even": "Plan: how much you could have used by now to reach exactly 100 % at the end, spread evenly over time.",
        "bar.target_even": "plan to 100 %",
        "bar.forecast": "at reset",
        "status.none": "no data",
        "week": "Weekly limit",
        "five": "5-hour window",
        "used": "used",
        "elapsed": "time elapsed",
        "forecast": "forecast at reset",
        "reset": "Reset",
        "remaining": "in",
        "reset_in": "Resets in {duration}",
        "daily_budget": "Daily budget",
        "per_day": "/ day",
        "limit_at": "Limit expected",
        "reserve": "Reserve at reset",
        "points": "points",
        "pace": "Pace last 24 h",
        "pace.faster": "▲ faster than your average",
        "pace.slower": "▼ slower than your average",
        "pace.same": "● like your average",
        "compare": "Usual at this time",
        "compare.later": "after 2 observed weeks",
        "compare.diff": "you: {diff}",
        "compare.same": "as usual",
        "conf.none": "Forecast confidence: low. Nothing learned yet, so an even pace is assumed.",
        "conf.text": "Forecast confidence: {level} ({pct}). Learned from {own} observed weeks and {logs} weeks of Claude Code history.",
        "conf.own": "Forecast confidence: {level} ({pct}). Learned from {own} observed weeks.",
        "conf.accuracy": " Average error so far ±{acc} points.",
        "conf.low": "low",
        "conf.mid": "medium",
        "conf.high": "high",
        "stage.early": "The week has just started. A forecast follows after about 10 % of the time.",
        "source.statusline": "Claude Code statusline",
        "source.api": "usage endpoint",
        "source.probe": "Claude Code /usage",
        "source.cache": "statusline script cache",
        "history.estimated": "Hatched: estimated from your Claude Code history, without usage in claude.ai and the desktop app. Real weeks replace the estimate over time.",
        "source.age": "{age} ago",
        "stale": "data outdated",
        "open_details": "Open details",
        "refresh": "Refresh now",
        "api_on": "Usage endpoint fallback: on",
        "api_off": "Usage endpoint fallback: off",
        "no_data": "No data yet. Use Claude Code once and the values will appear.",
        "no_data_short": "Claude ?",
        "warn.limited": "■ Limit",
        "warn.tight_brake": "▲ tight, brake on",
        "warn.tight": "↘ tight",
        "warn.unknown": "? Budget",
        "guard.week": "Week",
        "guard.five": "5-hour window",
        "guard.limited": "tokentempo: limit reached ({window}, {used}). Not a block, in case extra usage is on or the window was misread. Start anyway?",
        "guard.ask": "tokentempo: {window} tight (forecast {forecast}, factor {factor}), {reason}. Start anyway?",
        "guard.reason_model": "run with an expensive model ({family})",
        "guard.reason_parallel": "{count} subagents already running",
        "guard.hint_tight": "tokentempo: {window} tight (forecast {forecast}, factor {factor}). A cheaper model or fewer parallel agents save budget.",
        "guard.hint_high": "tokentempo: {window} at forecast {forecast}, still on pace (factor {factor}).",
        "costs.title": "Costs of the last {days} days (weighted tokens, cache reads at {cache}), total {total}",
        "costs.summary": "By model family: {families}; main session {main}, subagents {subagents}",
        "costs.more": "+{n} more",
        "costs.filter": "Filter: {filters}",
        "costs.filter_project": "project {value}",
        "costs.filter_branch": "branch {value}",
        "costs.project": "Project",
        "costs.feature": "Feature",
        "costs.total": "total",
        "costs.main": "Main session",
        "costs.subagents": "Subagents",
        "costs.roles_title": "By role and model family (subagents)",
        "costs.role": "Role",
        "costs.model": "Model",
        "costs.runs": "Runs",
        "costs.weighted": "weighted",
        "costs.lage": "Level at start",
        "costs.requested": "requested",
        "costs.factor": "Factor",
        "costs.no_feature": "no feature",
        "costs.no_branch": "no branch",
        "costs.unknown_role": "unknown",
        "costs.no_data": "(no data)",
        "costs.cmp_title": "Model shares compared with the baseline (share of all weighted tokens, difference in percentage points)",
        "costs.cmp_baseline": "Baseline: {window}",
        "costs.cmp_current": "Now:      {window}",
        "costs.cmp_window": "from {since}, {days} days",
        "costs.cmp_before": "Baseline",
        "costs.cmp_now": "now",
        "costs.cmp_diff": "Difference",
        "costs.cmp_none": "No baseline yet. Create it with `tokentempo costs --baseline`.",
        "costs.cmp_invalid": "baseline.json is unreadable or incomplete. Record it again with `tokentempo costs --baseline --force`.",
        "gs.title": "Guard: {starts} subagent starts {period}",
        "gs.title.one": "Guard: {starts} subagent start {period}",
        "gs.period": "in the last {days} days",
        "gs.period.one": "in the last 24 hours",
        "gs.heading": "Guard",
        "gs.empty": "No starts logged {period}.",
        "gs.decision": "Decision",
        "gs.starts": "Starts",
        "gs.d.none": "did nothing",
        "gs.d.hint": "hint",
        "gs.d.ask": "question",
        "gs.d.ask_unattended": "question without dialog (as hint)",
        "gs.d.unbekannt": "unknown",
        "gs.by_family": "By requested family: {items}",
        "gs.by_lage": "By level at start: {items}",
        "gs.crossing": "Decision by family",
        "reserve.branch": "Branch {branch}: {tokens} weighted tokens in {days} days, {measured} measured features (at least {minimum})",
        "reserve.unknown": "Budget unknown: no figure.",
        "reserve.no_value": "{note}: no figure.",
        "reserve.line": "Reserve {pct} % of the weekly limit{suffix}",
        "reserve.estimate": "rough estimate",
        "reserve.no_basis": "no basis",
        "reserve.branch_not_found": "branch not found in the window",
        "reserve.ambiguous": "branch in several projects, give the project",
        "reserve.no_calibration": "no calibration from the session logs",
        "reserve.factor": "Week factor afterwards: {factor}, now {now} (level now: {lage})",
        "reserve.factor_none": "Week factor afterwards: no value (level now: {lage})",
        "reserve.share": "Share: branch tokens ÷ typical week ({tokens} tokens ≈ {pct} % of the limit)",
        "guard.unattended": "No dialog is possible here: ask the user before starting.",
        "plan": "Plan",
        "history": "Previous weeks (final value)",
        "history.empty": "Appears once two full weeks are logged.",
        "rhythm": "Your rhythm",
        "rhythm.empty": "Collecting data ({days} of 14 days).",
        "rhythm.note": "Stronger cells mean more usage.",
        "rhythm.logs": "Stronger cells mean more activity. Preliminary, from your Claude Code history.",
        "trend": "This week",
        "legend.used": "usage",
        "legend.fair": "plan to 100 % (your rhythm)",
        "legend.even": "plan to 100 % (even)",
        "legend.forecast": "forecast",
        "legend.band": "uncertainty",
        "legend.reconstructed": "estimated before tracking began",
        "pace.estimated": "partly estimated",
        "local_only": "Data stored locally only",
        "five.calc": "{elapsed} % of the time passed · projected {fc} %",
        "updated": "Updated",
        "weekdays": "Mon,Tue,Wed,Thu,Fri,Sat,Sun",
        "this_week": "this",
    },
}

STATUS_SYMBOLS = {"room": "↗", "onpace": "→", "ease": "↘", "limited": "■", "early": "…", "none": "?"}


def detect_language(preference: str = "auto") -> str:
    if preference in STRINGS:
        return preference
    candidates = [os.environ.get("LC_ALL", ""), os.environ.get("LANG", "")]
    try:
        result = subprocess.run(["defaults", "read", "-g", "AppleLocale"],
                                capture_output=True, text=True, timeout=2, check=False)
        candidates.insert(0, result.stdout.strip())
    except (OSError, subprocess.TimeoutExpired):
        pass
    for value in candidates:
        code = value[:2].lower()
        if code in STRINGS:
            return code
    return "en"


class Translator:
    def __init__(self, language: str) -> None:
        self.language = language if language in STRINGS else "en"
        self._strings = STRINGS[self.language]

    def __call__(self, key: str, **kwargs: object) -> str:
        text = self._strings.get(key) or STRINGS["en"].get(key, key)
        return text.format(**kwargs) if kwargs else text

    def pct(self, value: Optional[float], digits: int = 0) -> str:
        if value is None:
            return "-"
        text = f"{value:.{digits}f}"
        if self.language == "de":
            text = text.replace(".", ",")
        return f"{text} %"

    def number(self, value: object, digits: int = 1, trim: bool = False) -> str:
        """Decimal number in the language's notation (comma in German); "-" for a missing value.

        ``trim`` drops trailing zeros (1,50 becomes 1,5; 7,0 becomes 7).
        """
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return "-"
        text = f"{value:.{digits}f}"
        if trim and "." in text:
            text = text.rstrip("0").rstrip(".")
        return text.replace(".", ",") if self.language == "de" else text

    def integer(self, value: object) -> str:
        """Whole number with the thousands separator of the language (1.234 in German, 1,234 in English)."""
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return "-"
        text = f"{value:,.0f}"
        return text.replace(",", ".") if self.language == "de" else text

    def weekday(self, epoch: float) -> str:
        return self("weekdays").split(",")[time.localtime(epoch).tm_wday]

    def when(self, epoch: float) -> str:
        """Short local time like 'Do 14:00'."""
        return f"{self.weekday(epoch)} {time.strftime('%H:%M', time.localtime(epoch))}"

    def duration(self, seconds: float) -> str:
        minutes = max(0, int(round(seconds / 60)))
        if minutes < 60:
            return f"{minutes} min"
        hours, minutes = divmod(minutes, 60)
        if hours < 48:
            return f"{hours} h {minutes:02d} min" if minutes else f"{hours} h"
        return f"{hours // 24} d {hours % 24} h"
