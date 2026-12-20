"""The app bundles exactly the interface: index.html and the scripts it loads, nothing else."""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TAURI = ROOT / "app" / "src-tauri"


class FrontendBundleTest(unittest.TestCase):
    def dist(self):
        conf = json.loads((TAURI / "tauri.conf.json").read_text(encoding="utf-8"))
        return (TAURI / conf["build"]["frontendDist"]).resolve()

    def test_frontend_dist_holds_only_what_the_page_loads(self):
        dist = self.dist()
        html = (dist / "index.html").read_text(encoding="utf-8")
        scripts = re.findall(r'<script[^>]*\ssrc="([^"]+)"', html)
        self.assertTrue(scripts, "index.html loads no script, the pattern is wrong")
        expected = {"index.html", *scripts}
        found = {p.relative_to(dist).as_posix() for p in dist.rglob("*") if p.is_file()}
        self.assertEqual(expected, found, "the app bundle holds files the page does not load")


if __name__ == "__main__":
    unittest.main()
