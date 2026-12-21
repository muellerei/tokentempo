// The sentence under the week bar: the likely end of the week, and how high it may go if it runs high.
// Pure function, no DOM. `t(key, vars)` is the translator of texts.js; the keys are those of the
// core (`note.range*`, `stage.early` in i18n.py), so the app says what the core says.
(function () {
  function weekNote(fc, t) {
    if (!fc) return "";
    if (fc.status === "early") return t("stage.early");
    if (fc.status === "limited") return "";
    if (typeof fc.point !== "number" || !isFinite(fc.point)) return "";
    // Half values round up, like math.floor(x + 0.5) in the core.
    const point = Math.round(fc.point);
    if (typeof fc.high !== "number" || !isFinite(fc.high)) return t("note.range.point", { point });
    const high = Math.round(fc.high);
    if (high >= 100) return t("note.range.limit", { point });
    return t("note.range", { point, high });
  }
  window.weekNote = weekNote;
})();
