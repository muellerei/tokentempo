// The header buttons must stay clickable in the app's WebKit view.
// Measured there: the page's zero-size <svg> that only carries the hatch pattern is laid out
// with a box of the page width (480x150 at the top), sits on top of the settings gear
// (it is positioned) and swallows every mouse event over it. A zero-size defs holder has to
// be transparent to the mouse.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const html = readFileSync(new URL("../ui/index.html", import.meta.url), "utf8");

test("the zero-size defs <svg> does not take mouse events", () => {
  const holders = [...html.matchAll(/<svg\b[^>]*width="0"[^>]*height="0"[^>]*>/g)].map(m => m[0]);
  assert.ok(holders.length >= 1, "defs holder not found");
  for (const tag of holders) {
    assert.match(tag, /style="[^"]*pointer-events:\s*none/, `lets clicks hit it: ${tag}`);
  }
});
