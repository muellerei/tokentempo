// The sentence under the week bar: where the week likely ends and where in the worst case.
// Pure function, no DOM. The words match the core (`note.range*`, `stage.early` in i18n.py).
(function () {
  function weekNote(fc) {
    if (!fc) return "";
    if (fc.status === "early") return "Die Woche hat gerade erst begonnen. Eine Prognose folgt, sobald frühere Wochen zu dieser Stunde genug Verbrauch zum Vergleich haben.";
    if (fc.status === "limited") return "";
    if (typeof fc.point !== "number" || !isFinite(fc.point)) return "";
    // Half values round up, like math.floor(x + 0.5) in the core.
    const point = Math.round(fc.point);
    if (typeof fc.high !== "number" || !isFinite(fc.high)) return `Beim Reset wahrscheinlich ${point} %.`;
    const high = Math.round(fc.high);
    if (high >= 100) return `Beim Reset wahrscheinlich ${point} %, im ungünstigen Fall ist das Limit vor dem Reset erreicht.`;
    return `Beim Reset wahrscheinlich ${point} %, im ungünstigen Fall ${high} %.`;
  }
  window.weekNote = weekNote;
})();
