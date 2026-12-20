"""scripts/check-licence-notices.py judges the licence notices of the Mac app.

The tests use small example data in the form cargo-about writes with `--format json`, not a real cargo run.
"""

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "check-licence-notices.py"

spec = importlib.util.spec_from_file_location("check_licence_notices", SCRIPT)
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)

OWN = "MIT License\n\nCopyright (c) Someone\n\nPermission is hereby granted, free of charge.\n"
MIT_TEXT = "Copyright (c) 2020 Ann\n\nPermission is hereby granted, free of charge, to any person."
APACHE_TEXT = (
    "Apache License\nVersion 2.0, January 2004\n\nTERMS AND CONDITIONS\n\n"
    "APPENDIX: How to apply\n\nCopyright [yyyy] [name of copyright owner]\n"
)
MPL_TEXT = "Mozilla Public License Version 2.0\n\n1. Definitions"
PLACEHOLDER_MIT = "Copyright (c) <year> <copyright holders>\n\nPermission is hereby granted"


def krate(name, version, license_expr):
    return {"package": {"name": name, "version": version, "repository": f"https://example.org/{name}"},
            "license": license_expr}


def entry(lic_id, text, source_path, used_by):
    return {"name": lic_id, "id": lic_id, "text": text, "source_path": source_path,
            "used_by": [{"crate": {"name": n, "version": v, "repository": f"https://example.org/{n}"}, "path": None}
                        for n, v in used_by]}


def notes_for(data, own=OWN):
    """The file the real template would write: own licence, then each text with its crates."""
    lines = [own, ""]
    for lic in data["licenses"]:
        lines.append(f"{lic['name']} ({lic['id']})")
        for user in lic["used_by"]:
            name, version = user["crate"]["name"], user["crate"]["version"]
            lines.append(f"  * {name} {version} https://example.org/{name}")
            if lic["id"] == "MPL-2.0":
                lines.append(f"    Source code of this version: https://crates.io/crates/{name}/{version}")
        lines += ["", lic["text"], ""]
    return "\n".join(lines)


def good():
    """Two crates under MIT, one OR crate with one own text, one AND crate with both, one MPL crate."""
    return {
        "crates": [
            krate("alpha", "1.0.0", "MIT"),
            krate("beta", "2.0.0", "MIT"),
            krate("gamma", "0.3.0", "Apache-2.0 OR MIT"),
            krate("delta", "0.1.0", "Apache-2.0 AND MIT"),
            krate("epsilon", "0.5.0", "MPL-2.0"),
        ],
        "licenses": [
            entry("MIT", MIT_TEXT, "/src/alpha/LICENSE", [("alpha", "1.0.0"), ("beta", "2.0.0"),
                                                          ("gamma", "0.3.0"), ("delta", "0.1.0")]),
            entry("Apache-2.0", APACHE_TEXT, "/src/delta/LICENSE", [("delta", "0.1.0")]),
            entry("MPL-2.0", MPL_TEXT, "/src/epsilon/LICENSE", [("epsilon", "0.5.0")]),
        ],
    }


TREE = {("alpha", "1.0.0"), ("beta", "2.0.0"), ("gamma", "0.3.0"), ("delta", "0.1.0"), ("epsilon", "0.5.0")}


def check(data, tree=TREE, own=OWN, notes=None):
    return checker.check(data, notes if notes is not None else notes_for(data, own), tree, own)


class GoodDataTest(unittest.TestCase):
    def test_complete_data_has_no_errors(self):
        self.assertEqual(check(good()), [])


class MissingCrateTest(unittest.TestCase):
    def test_a_crate_of_the_tree_missing_in_the_output_of_cargo_about_is_an_error(self):
        errors = check(good(), tree=TREE | {("zeta", "9.9.9")})
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("zeta 9.9.9", errors[0])

    def test_a_crate_missing_in_the_file_is_an_error(self):
        data = good()
        notes = notes_for(data).replace("  * beta 2.0.0 https://example.org/beta\n", "")
        errors = check(data, notes=notes)
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("beta 2.0.0", errors[0])

    def test_a_version_of_the_tree_is_not_covered_by_another_version(self):
        errors = check(good(), tree=(TREE - {("beta", "2.0.0")}) | {("beta", "2.1.0")})
        self.assertTrue(any("beta 2.1.0" in e for e in errors), errors)


class OwnTextTest(unittest.TestCase):
    def test_a_licence_without_a_source_file_is_an_error(self):
        data = good()
        data["licenses"][0]["source_path"] = None
        errors = check(data)
        self.assertTrue(any("alpha 1.0.0" in e and "MIT" in e for e in errors), errors)

    def test_or_needs_one_part_only(self):
        data = good()
        data["licenses"][0]["used_by"] = [u for u in data["licenses"][0]["used_by"]
                                          if u["crate"]["name"] != "gamma"]
        data["licenses"].append(entry("Apache-2.0", APACHE_TEXT, "/src/gamma/LICENSE-APACHE", [("gamma", "0.3.0")]))
        self.assertEqual(check(data), [])

    def test_or_with_no_own_text_in_any_part_is_an_error(self):
        data = good()
        data["licenses"][0]["used_by"] = [u for u in data["licenses"][0]["used_by"]
                                          if u["crate"]["name"] != "gamma"]
        data["licenses"].append(entry("MIT", "Copyright (c) <year> <copyright holders>", None, [("gamma", "0.3.0")]))
        errors = check(data)
        self.assertTrue(any("gamma 0.3.0" in e for e in errors), errors)

    def test_and_with_one_own_text_only_is_an_error(self):
        data = good()
        # delta has the MIT text from its own source, but the Apache part has none
        data["licenses"][1]["source_path"] = None
        errors = check(data)
        self.assertEqual(len([e for e in errors if "delta 0.1.0" in e]), 1, errors)
        self.assertTrue(any("Apache-2.0" in e for e in errors), errors)

    def test_and_with_a_part_missing_in_the_data_is_an_error(self):
        data = good()
        del data["licenses"][1]
        errors = check(data)
        self.assertTrue(any("delta 0.1.0" in e and "Apache-2.0" in e for e in errors), errors)


class PlaceholderTest(unittest.TestCase):
    def test_placeholders_in_the_file_are_errors(self):
        for placeholder in ("<year>", "<copyright holders>", "<owner>"):
            with self.subTest(placeholder=placeholder):
                data = good()
                data["licenses"][0]["text"] = f"Copyright (c) {placeholder}\n\nPermission is hereby granted"
                errors = check(data)
                self.assertTrue(any(placeholder in e for e in errors), errors)

    def test_the_appendix_of_the_apache_text_is_no_placeholder(self):
        self.assertIn("[yyyy]", APACHE_TEXT)
        self.assertEqual(check(good()), [])


class MplTest(unittest.TestCase):
    def test_an_mpl_crate_without_its_source_line_is_an_error(self):
        data = good()
        notes = notes_for(data).replace("    Source code of this version: https://crates.io/crates/epsilon/0.5.0\n", "")
        errors = check(data, notes=notes)
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("epsilon 0.5.0", errors[0])

    def test_the_mpl_crates_come_from_the_data_not_from_names(self):
        data = good()
        data["crates"].append(krate("eta", "1.1.1", "MPL-2.0"))
        data["licenses"][2]["used_by"].append(
            {"crate": {"name": "eta", "version": "1.1.1", "repository": None}, "path": None})
        errors = check(data, tree=TREE | {("eta", "1.1.1")}, notes=notes_for(data).replace(
            "    Source code of this version: https://crates.io/crates/eta/1.1.1\n", ""))
        self.assertTrue(any("eta 1.1.1" in e for e in errors), errors)


class FileTest(unittest.TestCase):
    def test_a_file_that_does_not_start_with_the_own_licence_is_an_error(self):
        data = good()
        errors = check(data, notes="Something else\n" + notes_for(data))
        self.assertTrue(any("own licence" in e for e in errors), errors)

    def test_a_text_of_the_data_missing_in_the_file_is_an_error(self):
        data = good()
        notes = notes_for(data).replace(MIT_TEXT, "")
        errors = check(data, notes=notes)
        self.assertTrue(any("MIT" in e for e in errors), errors)


class TreeTest(unittest.TestCase):
    def test_the_tree_gives_name_and_version_and_leaves_out_path_crates(self):
        text = (
            "tokentempo-app v0.2.0 (/some/where/app/src-tauri)\n"
            "tauri v2.13.0\n"
            "serde_derive v1.0.200 (proc-macro)\n"
            "serde v1.0.200 (*)\n"
        )
        self.assertEqual(checker.parse_tree(text),
                         {("tauri", "2.13.0"), ("serde_derive", "1.0.200"), ("serde", "1.0.200")})


class ExpressionTest(unittest.TestCase):
    def test_and_binds_tighter_than_or(self):
        satisfied = checker.satisfied
        have = {"MIT"}
        self.assertTrue(satisfied("MIT OR Apache-2.0 AND BSD-3-Clause", have))
        self.assertFalse(satisfied("Apache-2.0 AND BSD-3-Clause OR Zlib", have))
        self.assertTrue(satisfied("(MIT OR Zlib) AND MIT", have))

    def test_legacy_slash_means_or_and_with_exceptions_are_read(self):
        self.assertTrue(checker.satisfied("MIT/Apache-2.0", {"MIT"}))
        self.assertTrue(checker.satisfied("Apache-2.0 WITH LLVM-exception", {"Apache-2.0"}))


class CommandLineTest(unittest.TestCase):
    def run_script(self, data, notes, tree_text, own=OWN):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        (base / "about.json").write_text(json.dumps(data), encoding="utf-8")
        (base / "notes.txt").write_text(notes, encoding="utf-8")
        (base / "tree.txt").write_text(tree_text, encoding="utf-8")
        (base / "LICENSE").write_text(own, encoding="utf-8")
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--about-json", str(base / "about.json"), "--notices",
             str(base / "notes.txt"), "--license", str(base / "LICENSE"), "--tree-file", str(base / "tree.txt")],
            capture_output=True, text=True)

    TREE_TEXT = "tokentempo-app v0.2.0 (/x)\n" + "".join(f"{n} v{v}\n" for n, v in sorted(TREE))

    def test_a_good_input_exits_with_0(self):
        data = good()
        result = self.run_script(data, notes_for(data), self.TREE_TEXT)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_bad_input_exits_with_1_and_names_the_error_on_stderr(self):
        data = good()
        data["licenses"][0]["source_path"] = None
        result = self.run_script(data, notes_for(data), self.TREE_TEXT)
        self.assertEqual(result.returncode, 1)
        self.assertIn("alpha 1.0.0", result.stderr)


if __name__ == "__main__":
    unittest.main()
