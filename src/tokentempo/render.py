"""Static HTML detail view (no JavaScript, works offline)."""

from __future__ import annotations

import html
import time
from datetime import date, timedelta
from typing import List, Optional, Sequence, Tuple

import math
import os

from .forecast import STATUS_EARLY, STATUS_EASE, STATUS_LIMITED, Forecast
from .costs import UNKNOWN_ROLE, feature_name
from .guardstats import decision_label, guard_period, guard_title
from .i18n import STATUS_SYMBOLS, Translator
from .model import Snapshot

CSS = """
:root {
  --bg: #eef0f3; --surface: #ffffff; --surface-2: #f4f5f7; --fg: #1b1f24; --muted: #5b6470;
  --hair: #dde1e6; --band: rgba(60, 70, 85, 0.16); --ok: #1e64a8; --warn: #b35c00;
  --over: #1b1f24; --over-fg: #ffffff;
  --font-ui: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", sans-serif;
  --font-num: ui-monospace, "SF Mono", Menlo, monospace;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #15181c; --surface: #23272d; --surface-2: #2b3037; --fg: #eceff2; --muted: #a1a9b3;
    --hair: #3a4048; --band: rgba(200, 210, 225, 0.16); --ok: #74b3ee; --warn: #f2a54a;
    --over: #eceff2; --over-fg: #15181c; color-scheme: dark;
  }
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--fg); font: 14px/1.45 var(--font-ui);
  padding: 24px max(16px, env(safe-area-inset-left, 0px)); }
main { max-width: 440px; margin: 0 auto; background: var(--surface); border: 1px solid var(--hair);
  border-radius: 12px; padding: 16px; display: grid; gap: 14px; }
.row { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; flex-wrap: wrap; }
h1 { margin: 0; font-size: 16px; }
.muted, .note { color: var(--muted); font-size: 12px; margin: 0; }
.num { font-family: var(--font-num); font-variant-numeric: tabular-nums; }
.badge { display: inline-flex; align-items: center; gap: 6px; font-weight: 600; font-size: 13px;
  padding: 3px 9px; border-radius: 999px; border: 1.5px solid currentColor; }
.badge.room, .badge.onpace { color: var(--ok); }
.badge.ease { color: var(--warn); border-style: dashed; }
.badge.limited { color: var(--over-fg); background: var(--over); border-color: var(--over); }
.badge.early, .badge.none { color: var(--muted); border-style: dotted; }
.badge .sym { font-size: 15px; line-height: 1; }
.factor { font-family: var(--font-num); color: var(--muted); font-size: 13px; }
.pacebar { display: grid; gap: 6px; }
.pacebar .keys { display: flex; flex-wrap: wrap; gap: 4px 14px; font-size: 12px; color: var(--muted); }
.pacebar .keys span { display: inline-flex; align-items: center; gap: 6px; white-space: nowrap; }
.pacebar .keys b { color: var(--fg); font-family: var(--font-num); font-weight: 600; }
.big { display: flex; gap: 18px; flex-wrap: wrap; }
.big div { display: grid; }
.big .v { font-family: var(--font-num); font-size: 22px; font-weight: 600; }
.big .l { font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.05em; }
section { display: grid; gap: 8px; border-top: 1px solid var(--hair); padding-top: 12px; }
h2 { margin: 0; font-size: 11px; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted); }
svg { display: block; width: 100%; height: auto; }
svg text { fill: var(--muted); font: 10px var(--font-ui); }
.legend { display: flex; flex-wrap: wrap; gap: 6px 14px; font-size: 12px; color: var(--muted); }
.legend span { display: inline-flex; align-items: center; gap: 6px; white-space: nowrap; }
.kpis { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.kpi { background: var(--surface-2); border-radius: 8px; padding: 8px 10px; display: grid; gap: 2px; }
.kpi .l, .kpi .s { font-size: 11px; color: var(--muted); }
.kpi .v { font-family: var(--font-num); font-weight: 600; font-size: 15px; }
.gs { width: 100%; border-collapse: collapse; font-size: 12px; }
.gs th { text-align: left; color: var(--muted); font-weight: 600; }
.gs th:last-child, .gs td:last-child { text-align: right; }
.gs th, .gs td { padding: 3px 0; border-bottom: 1px solid var(--hair); }
.empty { font-size: 12px; color: var(--muted); background: var(--surface-2); border-radius: 8px; padding: 10px; }
footer { display: flex; justify-content: space-between; gap: 8px; flex-wrap: wrap; font-size: 11px;
  color: var(--muted); border-top: 1px solid var(--hair); padding-top: 10px; }
"""

# Shared SVG pattern for the hatched forecast segment (defined once per page).
SHARED_DEFS = ('<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>'
               '<pattern id="hatch" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
               '<line x1="0" y1="0" x2="0" y2="5" stroke="var(--fg)" stroke-width="1.6" opacity="0.6"/>'
               '</pattern></defs></svg>')

LEGEND_SVGS = {
    "used": '<line x1="0" y1="4" x2="26" y2="4" stroke="currentColor" stroke-width="2.5"/>',
    "even": '<line x1="0" y1="4" x2="26" y2="4" stroke="currentColor" stroke-width="1.6" '
            'stroke-dasharray="1.5 3" stroke-linecap="round"/>',
    "forecast": '<line x1="0" y1="4" x2="26" y2="4" stroke="currentColor" stroke-width="2" stroke-dasharray="6 4"/>',
    "band": '<rect x="0" y="0" width="26" height="8" fill="var(--band)"/>',
    "reconstructed": '<line x1="0" y1="4" x2="26" y2="4" stroke="currentColor" stroke-width="1.4" opacity="0.55"/>',
}


def _e(text: object) -> str:
    return html.escape(str(text), quote=True)


def badge(t: Translator, status: str, extra: str = "") -> str:
    label = t(f"status.{status}") + (f" · {extra}" if extra else "")
    return f'<span class="badge {status}"><span class="sym">{STATUS_SYMBOLS[status]}</span>{_e(label)}</span>'


def factor_text(t: Translator, fc: Forecast) -> str:
    if fc.status in (STATUS_EARLY, STATUS_LIMITED):
        return ""
    if not math.isfinite(fc.factor) or fc.factor >= 4:
        return "×4+"
    return f"×{t.number(fc.factor, 2)}"


def explain(t: Translator, fc: Forecast) -> str:
    if fc.status == "room":
        factor = "4" if not math.isfinite(fc.factor) or fc.factor >= 4 else t.number(fc.factor, 1)
        return t("explain.room", factor=factor)
    if fc.status == STATUS_EASE:
        return t("explain.ease", pct=t.pct(fc.factor * 100))
    return t(f"explain.{fc.status}")


def pace_bar(t: Translator, fc: Forecast) -> str:
    """One bar, three values: used (solid), forecast at reset (hatched) and the fair-pace marker (tick)."""
    width, height, left, right, track_y, track_h = 360, 34, 2, 2, 14, 12
    span = width - left - right

    def x(v: float) -> float:
        return left + max(0.0, min(v, 100.0)) / 100 * span

    show_forecast = fc.status not in (STATUS_EARLY, STATUS_LIMITED)
    parts = [
        f'<rect x="{left}" y="{track_y}" width="{span}" height="{track_h}" rx="6" fill="var(--surface-2)" '
        f'stroke="var(--hair)"/>',
    ]
    if show_forecast and fc.point > fc.used:
        parts.append(f'<rect x="{x(fc.used):.1f}" y="{track_y}" width="{x(fc.point) - x(fc.used):.1f}" '
                     f'height="{track_h}" fill="url(#hatch)"/>')
        if fc.point > 100:
            parts.append(f'<path d="M{width - right - 1} {track_y - 3} l0 {track_h + 6}" stroke="var(--fg)" '
                         f'stroke-width="2.5"/>')
    parts.append(f'<rect x="{left}" y="{track_y}" width="{max(0.0, x(fc.used) - left):.1f}" height="{track_h}" '
                 f'rx="6" fill="var(--fg)"/>')
    tx = x(fc.target_now)
    parts.append(f'<rect x="{tx - 1.5:.1f}" y="{track_y - 6}" width="3" height="{track_h + 12}" rx="1.5" '
                 f'fill="var(--fg)" stroke="var(--surface)" stroke-width="1"/>')
    parts.append(f'<path d="M{tx - 5:.1f} 2 l10 0 l-5 6 z" fill="var(--fg)"/>')
    svg = (f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="{_e(t("bar.used"))} '
           f'{round(fc.used)} %, {_e(t("bar.target"))} {round(fc.target_now)} %">{"".join(parts)}</svg>')
    target_label = t("bar.target_hint") if fc.fair_curve else t("bar.target_even")
    keys = [
        ('<svg width="22" height="10" aria-hidden="true"><rect width="22" height="10" rx="5" fill="var(--fg)"/></svg>',
         t("bar.used"), t.pct(fc.used)),
        ('<svg width="10" height="14" aria-hidden="true"><path d="M0 0 l10 0 l-5 6 z" fill="var(--fg)"/>'
         '<rect x="3.5" y="5" width="3" height="9" fill="var(--fg)"/></svg>', target_label, t.pct(fc.target_now)),
    ]
    if show_forecast:
        keys.append(('<svg width="22" height="10" aria-hidden="true"><rect width="22" height="10" fill="url(#hatch)" '
                     'stroke="var(--hair)"/></svg>', t("bar.forecast"), "~" + t.pct(fc.point)))
    keys_html = "".join(f"<span>{icon}{_e(label)} <b>{_e(value)}</b></span>" for icon, label, value in keys)
    note = t("bar.plan_note") if fc.fair_curve else t("bar.plan_note_even")
    return (f'<div class="pacebar">{svg}<div class="keys">{keys_html}</div>'
            f'<p class="note">{_e(note)}</p></div>')


def direction_block(t: Translator, fc: Forecast, extra: str = "") -> str:
    factor = factor_text(t, fc)
    factor_html = f'<span class="factor">{_e(factor)}</span>' if factor else ""
    return (f'<div class="row" style="justify-content:flex-start">{badge(t, fc.status, extra)}{factor_html}</div>'
            f'<p class="note">{_e(explain(t, fc))}</p>{pace_bar(t, fc)}')


def forecast_text(t: Translator, fc: Forecast) -> str:
    if fc.status == "early":
        return "-"
    if fc.low is not None and fc.high is not None:
        return f"{round(fc.low)}–{round(fc.high)} %"
    return t.pct(fc.point)


def _round_half_up(value: float) -> int:
    # round() goes to even (52.5 gives 52); the app rounds half up, and both must print the same words
    return int(math.floor(value + 0.5))


def stage_note(t: Translator, fc: Forecast) -> str:
    """Where the week most likely ends and where in the worst case; empty once the limit is reached."""
    if fc.status == "early":
        return t("stage.early")
    if fc.status == "limited":
        return ""
    point = _round_half_up(fc.point)
    if fc.high is None:
        return t("note.range.point", point=point)
    high = _round_half_up(fc.high)
    if high >= 100:
        return t("note.range.limit", point=point)
    return t("note.range", point=point, high=high)


def week_chart(t: Translator, fc: Forecast, start: int) -> str:
    width, height, left, right, top, bottom = 360, 180, 32, 10, 10, 24
    hours = 168
    peak = max([100.0, fc.point] + [b[2] for b in fc.band])
    y_max = max(100, min(150, int(-(-peak // 25) * 25)))

    def x(h: float) -> float:
        return left + h / hours * (width - left - right)

    def y(v: float) -> float:
        return top + (1 - min(v, y_max) / y_max) * (height - top - bottom)

    parts: List[str] = []
    for v in range(0, y_max + 1, 25):
        parts.append(f'<line x1="{left}" x2="{width - right}" y1="{y(v):.1f}" y2="{y(v):.1f}" stroke="var(--hair)"/>')
        parts.append(f'<text x="{left - 6}" y="{y(v) + 3:.1f}" text-anchor="end">{v}</text>')
    for d in range(8):
        parts.append(f'<text x="{x(d * 24):.1f}" y="{height - 8}" text-anchor="middle">'
                     f'{_e(t.weekday(start + d * 86400))}</text>')
    parts.append(f'<line x1="{left}" x2="{width - right}" y1="{y(100):.1f}" y2="{y(100):.1f}" '
                 f'stroke="var(--fg)" stroke-width="1.2"/>')
    if fc.band:
        upper = [f"{x(h):.1f},{y(hi):.1f}" for h, _, hi in fc.band]
        lower = [f"{x(h):.1f},{y(lo):.1f}" for h, lo, _ in reversed(fc.band)]
        parts.append(f'<polygon points="{" ".join(upper + lower)}" fill="var(--band)"/>')
    if fc.fair_curve:
        fair = " ".join(f"{x(h):.1f},{y(v):.1f}" for h, v in fc.fair_curve)
        parts.append(f'<polyline points="{fair}" fill="none" stroke="var(--muted)" stroke-width="1.6" '
                     f'stroke-dasharray="1.5 3.5" stroke-linecap="round"/>')
    else:
        parts.append(f'<line x1="{x(0):.1f}" y1="{y(0):.1f}" x2="{x(hours):.1f}" y2="{y(100):.1f}" '
                     f'stroke="var(--muted)" stroke-width="1.6" stroke-dasharray="1.5 3.5" stroke-linecap="round"/>')
    if fc.status != "early" and fc.curve:
        points = " ".join(f"{x(h):.1f},{y(v):.1f}" for h, v in fc.curve)
        parts.append(f'<polyline points="{points}" fill="none" stroke="var(--fg)" stroke-width="2" '
                     f'stroke-dasharray="6 4"/>')
    now_h = fc.elapsed / 100 * hours
    used_points = [(float(h), v) for h, v in enumerate(fc.current_hourly[:-1])] + [(now_h, fc.used)]
    cut = fc.reconstructed_until
    if cut > 0:
        # Estimated start of the week: thinner and lighter, so it never reads as measured data.
        joint = (cut, fc.reconstructed_value)
        estimated = [p for p in used_points if p[0] < cut] + [joint]
        used_points = [joint] + [p for p in used_points if p[0] > cut]
        parts.append('<polyline points="{}" fill="none" stroke="var(--fg)" stroke-width="1.4" opacity="0.55" '
                     'stroke-linejoin="round"/>'.format(" ".join(f"{x(h):.1f},{y(v):.1f}" for h, v in estimated)))
    parts.append('<polyline points="{}" fill="none" stroke="var(--fg)" stroke-width="2.5" '
                 'stroke-linejoin="round"/>'.format(" ".join(f"{x(h):.1f},{y(v):.1f}" for h, v in used_points)))
    parts.append(f'<line x1="{x(now_h):.1f}" x2="{x(now_h):.1f}" y1="{top}" y2="{height - bottom}" stroke="var(--muted)"/>')
    parts.append(f'<circle cx="{x(now_h):.1f}" cy="{y(fc.used):.1f}" r="4" fill="var(--surface)" '
                 f'stroke="var(--fg)" stroke-width="2"/>')
    return (f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="{_e(t("trend"))}">'
            + "".join(parts) + "</svg>")


def weeks_chart(t: Translator, fc: Forecast) -> str:
    # Real weeks first; estimates only fill weeks without own measurements.
    weeks = sorted([(r, v, False) for r, v in fc.past_weeks] + [(r, v, True) for r, v in fc.estimated_weeks])[-8:]
    if len(weeks) < 2:
        return f'<div class="empty">{_e(t("history.empty"))}</div>'
    bars: List[Tuple[str, float, str]] = [
        (time.strftime("%d.%m", time.localtime(resets_at - 86400)), value, "estimated" if est else "real")
        for resets_at, value, est in weeks
    ]
    if fc.status != "early":
        bars.append((t("this_week"), fc.point, "current"))
    width, height, left, bottom, top = 360, 110, 8, 20, 14
    bar_w = (width - 2 * left) / len(bars)

    def y(v: float) -> float:
        return top + (1 - min(v, 130) / 130) * (height - top - bottom)

    parts = [f'<line x1="{left}" x2="{width - left}" y1="{y(100):.1f}" y2="{y(100):.1f}" stroke="var(--fg)"/>']
    for i, (label, value, kind) in enumerate(bars):
        x0, w = left + i * bar_w + bar_w * 0.18, bar_w * 0.64
        style = {"current": 'fill="none" stroke="var(--fg)" stroke-width="1.5" stroke-dasharray="4 3"',
                 "estimated": 'fill="url(#hatch)" stroke="var(--muted)" stroke-width="1"'}.get(
                     kind, 'fill="var(--muted)" opacity="0.55"')
        parts.append(f'<rect x="{x0:.1f}" y="{y(value):.1f}" width="{w:.1f}" '
                     f'height="{height - bottom - y(value):.1f}" {style}/>')
        parts.append(f'<text x="{x0 + w / 2:.1f}" y="{y(value) - 3:.1f}" text-anchor="middle" '
                     f'style="fill:var(--fg)">{"~" if kind == "estimated" else ""}{round(value)}</text>')
        parts.append(f'<text x="{x0 + w / 2:.1f}" y="{height - 6}" text-anchor="middle">{_e(label)}</text>')
    notes = [t("history.early" if fc.status == "early" else "history.current")]
    if fc.estimated_weeks:
        notes.append(t("history.estimated"))
    note = f'<p class="note">{_e(" ".join(notes))}</p>'
    return f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="{_e(t("history"))}">{"".join(parts)}</svg>{note}'


def rhythm_chart(t: Translator, data: Optional[dict], now: float) -> str:
    days = int(data["days"]) if data else 0
    from_logs = bool(data and data.get("source") == "logs")
    if not data or (days < 14 and not from_logs):
        return f'<div class="empty">{_e(t("rhythm.empty", days=days))}</div>'
    matrix: Sequence[Sequence[float]] = data["matrix"]
    peak = max(max(row) for row in matrix) or 1.0
    width, left, top, cell_h = 360, 26, 4, 11
    cell_w = (width - left - 4) / 24
    labels = t("weekdays").split(",")
    parts: List[str] = []
    for r, row in enumerate(matrix):
        parts.append(f'<text x="0" y="{top + r * cell_h + 8.5:.1f}">{_e(labels[r])}</text>')
        for h, value in enumerate(row):
            opacity = 0.06 if value <= 0 else min(0.9, 0.15 + 0.75 * value / peak)
            percent = int(100 * max(value, 0) / peak + 0.5)
            tip = t("rhythm.cell", day=labels[r], start=h, end=h + 1, pct=percent)
            parts.append(f'<rect x="{left + h * cell_w:.1f}" y="{top + r * cell_h}" width="{cell_w - 1:.1f}" '
                         f'height="{cell_h - 1}" rx="1.5" fill="var(--fg)" opacity="{opacity:.2f}">'
                         f'<title>{_e(tip)}</title></rect>')
    local = time.localtime(now)
    parts.append(f'<rect class="now" x="{left + local.tm_hour * cell_w:.1f}" y="{top + local.tm_wday * cell_h}" '
                 f'width="{cell_w - 1:.1f}" height="{cell_h - 1}" rx="1.5" fill="none" stroke="var(--fg)" '
                 f'stroke-width="1.5" pointer-events="none"/>')
    for h in (0, 6, 12, 18):
        parts.append(f'<text x="{left + h * cell_w:.1f}" y="{top + 7 * cell_h + 10}">{h}</text>')
    height = top + 7 * cell_h + 14
    if from_logs:
        until = date.fromtimestamp(now) + timedelta(days=max(0, 14 - int(data.get("own_days") or 0)))
        note = t("rhythm.logs", days=days, date=t.short_date(until))
    else:
        note = t("rhythm.note", days=days)
    return (f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="{_e(t("rhythm"))}">{"".join(parts)}</svg>'
            f'<p class="note">{_e(note)} {_e(t("rhythm.now"))}</p>')


def guard_section(t: Translator, data: dict) -> str:
    """Subagent starts of the budget guard per decision; a short note instead of an empty table."""
    if not data["starts"]:
        return f'<div class="empty">{_e(t("gs.empty", period=guard_period(t, data)))}</div>'
    rows = "".join(f'<tr><td>{_e(decision_label(t, d))}</td><td class="num">{_e(t.integer(n))}</td></tr>'
                   for d, n in data["decisions"].items() if n)
    items = ", ".join(f"{k} {t.integer(v)}" for k, v in data["families"].items())
    return (f'<p class="note">{_e(guard_title(t, data))}</p>'
            f'<table class="gs"><tr><th>{_e(t("gs.decision"))}</th><th>{_e(t("gs.starts"))}</th></tr>{rows}</table>'
            f'<p class="note">{_e(t("gs.by_family", items=items))}</p>')


def _project_name(project: Optional[str]) -> str:
    """Only the last folder of a project path (full paths are long and say more than needed)."""
    return os.path.basename((project or "").rstrip("/")) or "-"


def _more(t: Translator, omitted: int) -> str:
    return f'<p class="note">{_e(t("cd.more", n=t.integer(omitted)))}</p>' if omitted else ""


def costs_section(t: Translator, data: dict) -> str:
    """Model mix, biggest features and roles of the compact costs report; a short note without costs."""
    days = t.number(data["window_days"], 4, trim=True)
    if not data["total_weighted"]:
        return f'<div class="empty">{_e(t("cd.empty", days=days))}</div>'
    parts = [("cd.main", data["main"]), ("cd.sub", data["subagent"])]
    families = sorted({fam for _, part in parts for fam in part.get("families", {})},
                      key=lambda fam: -sum(part.get("families", {}).get(fam, {}).get("weighted", 0) for _, part in parts))
    head = "".join(f"<th>{_e(f)}</th>" for f in families)
    mix = ""
    for key, part in parts:
        if not part["weighted"]:
            continue
        cells = "".join(
            f'<td class="num">{_e(t.pct(100 * part["families"].get(f, {}).get("weighted", 0) / part["weighted"]))}</td>'
            for f in families)
        mix += f'<tr><td>{_e(t(key))}</td>{cells}<td class="num">{_e(t.integer(part["weighted"]))}</td></tr>'
    out = [f'<p class="note">{_e(t("cd.title", days=days, total=t.integer(data["total_weighted"])))}</p>',
           f'<h3>{_e(t("cd.mix"))}</h3><table class="gs"><tr><th>{_e(t("cd.part"))}</th>{head}'
           f'<th>{_e(t("cd.sum"))}</th></tr>{mix}</table>']
    rows = "".join(f'<tr><td>{_e(_project_name(f["project"]))} / {_e(feature_name(f, t))}</td>'
                   f'<td class="num">{_e(t.integer(f["weighted"]))}</td></tr>' for f in data["features"])
    out.append(f'<h3>{_e(t("cd.features"))}</h3><table class="gs"><tr><th>{_e(t("cd.feature"))}</th>'
               f'<th>{_e(t("cd.sum"))}</th></tr>{rows}</table>{_more(t, data.get("features_omitted", 0))}')
    if data["roles"]:
        rows = "".join(f'<tr><td>{_e(t("costs.unknown_role") if r["role"] == UNKNOWN_ROLE else r["role"])}</td>'
                       f'<td>{_e(r["family"])}</td><td class="num">{_e(t.integer(r["agents"]))}</td>'
                       f'<td class="num">{_e(t.integer(r["weighted"]))}</td></tr>' for r in data["roles"])
        out.append(f'<h3>{_e(t("cd.roles"))}</h3><table class="gs"><tr><th>{_e(t("cd.role"))}</th>'
                   f'<th>{_e(t("cd.model"))}</th><th>{_e(t("cd.runs"))}</th><th>{_e(t("cd.sum"))}</th></tr>'
                   f'{rows}</table>{_more(t, data.get("roles_omitted", 0))}')
    return "".join(out)


def source_text(t: Translator, snapshot: Snapshot, now: float) -> str:
    name = t({"statusline": "source.statusline", "shared-cache": "source.cache"}.get(snapshot.source, "source.api"))
    return f"{name} · {t('source.age', age=t.duration(now - snapshot.observed_at))}"


def render_detail(t: Translator, snapshot: Snapshot, week: Optional[Forecast], five: Optional[Forecast],
                  rhythm_data: Optional[dict], now: float, guard_stats: Optional[dict] = None,
                  costs_data: Optional[dict] = None) -> str:
    body: List[str] = []
    title = t("week")
    plan = f'<span class="muted">{_e(t("plan"))}: {_e(snapshot.plan)}</span>' if snapshot.plan else ""
    if week:
        window = snapshot.windows["seven_day"]
        body.append(f'<div class="row"><h1>{_e(title)}</h1>{plan}</div>')
        body.append(f'<p class="note num">{_e(t("reset"))} {_e(t.when(window.resets_at))} · {_e(t("remaining"))} '
                    f'{_e(t.duration(window.resets_at - now))} · {_e(t.pct(week.elapsed))} {_e(t("elapsed"))}</p>')
        body.append(direction_block(t, week))
        note = stage_note(t, week)
        if note:
            body.append(f'<p class="note">{_e(note)}</p>')

        legend = [("used", t("legend.used")), ("even", t("legend.fair") if week.fair_curve else t("legend.even")),
                  ("forecast", t("legend.forecast"))]
        if week.band:
            legend.append(("band", t("legend.band")))
        if week.reconstructed_until > 0:
            legend.append(("reconstructed", t("legend.reconstructed")))
        legend_html = "".join(f'<span><svg width="26" height="8" aria-hidden="true">{LEGEND_SVGS[k]}</svg>{_e(v)}</span>'
                              for k, v in legend)
        body.append(f'<section><h2>{_e(t("trend"))}</h2>{week_chart(t, week, window.starts_at)}'
                    f'<div class="legend">{legend_html}</div></section>')

        if week.status == STATUS_EASE and week.limit_at:
            reserve_label, reserve_value = t("limit_at"), t.when(week.limit_at)
        elif week.status == "early":
            reserve_label, reserve_value = t("reserve"), "-"
        else:
            reserve_label, reserve_value = t("reserve"), f"{max(0, round(100 - week.point))} {t('points')}"
        pace_note = ""
        if week.pace_avg_24h and week.pace_24h is not None and week.elapsed > 100 / 7:
            ratio = week.pace_24h / week.pace_avg_24h if week.pace_avg_24h > 0 else 1
            pace_note = t("pace.faster") if ratio > 1.15 else t("pace.slower") if ratio < 0.85 else t("pace.same")
        if week.pace_24h_estimated:
            pace_note = f"{pace_note} ({t('pace.estimated')})" if pace_note else t("pace.estimated")
        if week.typical_now is not None:
            diff = round(week.used - week.typical_now)
            diff_text = t("compare.same") if diff == 0 else f"{'▲ +' if diff > 0 else '▼ '}{diff} {t('points')}"
            compare, compare_note = ('~' if week.typical_now_estimated else '') + t.pct(week.typical_now), t("compare.diff", diff=diff_text)
        else:
            compare, compare_note = "-", t("compare.later")
        kpis = [
            (t("daily_budget"), f"{t.number(week.daily_budget or 0)} % {t('per_day')}", ""),
            (reserve_label, reserve_value, ""),
            (t("pace"), t.pct(week.pace_24h, 1), pace_note),
            (t("compare"), compare, compare_note),
        ]
        body.append('<section><div class="kpis">' + "".join(
            f'<div class="kpi"><span class="l">{_e(l)}</span><span class="v">{_e(v)}</span>'
            f'<span class="s">{_e(s)}</span></div>' for l, v, s in kpis) + "</div></section>")
    else:
        body.append(f'<h1>{_e(title)}</h1><p class="empty">{_e(t("no_data"))}</p>')

    if five:
        window = snapshot.windows["five_hour"]
        body.append(
            f'<section><h2>{_e(t("five"))}</h2>'
            f'<p class="note num">{_e(t("reset_in", duration=t.duration(window.resets_at - now)))} · '
            f'{_e(t.pct(five.elapsed))} {_e(t("elapsed"))}</p>{direction_block(t, five)}</section>'
        )

    if week:
        body.append(f'<section><h2>{_e(t("history"))}</h2>{weeks_chart(t, week)}</section>')
        body.append(f'<section><h2>{_e(t("rhythm"))}</h2>{rhythm_chart(t, rhythm_data, now)}</section>')

    if guard_stats is not None:
        body.append(f'<section><h2>{_e(t("gs.heading"))}</h2>{guard_section(t, guard_stats)}</section>')

    if costs_data is not None:
        body.append(f'<section><h2>{_e(t("cd.heading"))}</h2>{costs_section(t, costs_data)}</section>')

    body.append(f'<footer><span>{_e(source_text(t, snapshot, now))}</span><span>{_e(t("local_only"))}</span></footer>')
    return (f'<!doctype html><html lang="{t.language}"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>tokentempo</title><style>{CSS}</style></head><body>{SHARED_DEFS}<main>'
            + "".join(body) + "</main></body></html>")
