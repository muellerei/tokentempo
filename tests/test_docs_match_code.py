"""The docs name exactly what the code does: the calls the Mac app may start and the files in the data folder.

Both directions: something the code has and a doc leaves out fails, and so does something a doc names that the code
does not have. The code is read as text (Rust) or parsed (Python), never copied into this file.
"""

import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ROOT / "src" / "tokentempo"

# What the parse cannot derive: the file a suffix is put beside arrives as a parameter or a local of another
# function. Each entry: (module, suffix) -> (files in the data folder, reason). A new suffix in the code fails the
# test until it has an entry here, and so does an entry whose suffix is gone.
SUFFIXES = {
    ("guard.py", ".lock"): (("guard-log.jsonl",), "`log` is guard_log_file()"),
    ("guard.py", ".pruned"): (("guard-log.jsonl",), "`_prune` gets the log as a parameter"),
    ("guard.py", ".tmp"): (("guard-log.jsonl",), "`_prune` gets the log as a parameter"),
    ("historycopy.py", ".new"): (("history.sqlite3", "history-copy.sqlite3", "history-damaged.sqlite3"),
                                 "each of the three is replaced through such a file"),
    ("historycopy.py", ".empty"): (("history.sqlite3",), "stands in for a copy when there is none to restore from"),
    ("historycopy.py", "-journal"): (("history.sqlite3", "history-copy.sqlite3", "history-damaged.sqlite3"),
                                     "the SQLite journal beside each of the three"),
    ("installer.py", ".new-*"): (("app",), "`replace_tree` gets the folder as a parameter (the app bundle too)"),
    ("installer.py", ".old-*"): (("app",), "`replace_tree` gets the folder as a parameter (the app bundle too)"),
}
# Suffixes put beside files outside the data folder.
ELSEWHERE = {
    ("claude_config.py", ".bak-tokentempo"): "backup of Claude Code's settings.json",
    ("costs.py", ".meta.json"): "beside a session log of Claude Code",
    ("guard.py", ".jsonl"): "beside a meta.json of Claude Code",
}


# ---------------------------------------------------------------- the code

def allowed_calls() -> "list[tuple[str, ...]]":
    """The entries of `ALLOWED` in the shell."""
    text = (ROOT / "app" / "src-tauri" / "src" / "core.rs").read_text(encoding="utf-8")
    block = re.search(r"const ALLOWED: &\[&\[&str\]\] = &\[(.*?)\n\];", text, re.S).group(1)
    return [tuple(re.findall(r'"([^"]*)"', entry)) for entry in re.findall(r"&\[(.*?)\]", block)]


def _name(node: ast.AST) -> str:
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""


def _is_data_folder(node: ast.AST, aliases: "set[str]") -> bool:
    if isinstance(node, ast.Call):
        return _name(node.func) in ("data_dir", "data_path")
    if isinstance(node, ast.Attribute):
        return node.attr == "data"
    return isinstance(node, ast.Name) and node.id in aliases


def _text(node: ast.AST) -> "str | None":
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _parts(node: ast.AST, aliases: "set[str]") -> "list[str | None] | None":
    """The names below the data folder that `node` joins, None if `node` is no path below it."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        left, added = node.left, [_text(node.right)]
    elif isinstance(node, ast.Call) and _name(node.func) == "joinpath" and isinstance(node.func, ast.Attribute):
        left, added = node.func.value, [_text(arg) for arg in node.args]
    else:
        return None
    if _is_data_folder(left, aliases):
        return added
    before = _parts(left, aliases)
    return None if before is None else before + added


def _suffix(node: ast.Call) -> "str | None":
    """The suffix a call puts beside a file: `_beside(path, s)`, `path.with_name(path.name + s)` or an f-string."""
    if _name(node.func) == "_beside":
        return _text(node.args[1])
    if _name(node.func) != "with_name" or not node.args:
        return None
    arg = node.args[0]
    if isinstance(arg, ast.BinOp) and isinstance(arg.op, ast.Add):
        return _text(arg.right)
    if isinstance(arg, ast.JoinedStr):  # f"{target.name}.new-{os.getpid()}"
        fixed = [_text(part) for part in arg.values if _text(part) is not None]
        return "".join(fixed) + "*" if fixed else None
    return None


def parse_sources() -> "tuple[set[str], set[tuple[str, str]], list[str]]":
    """Names joined to the data folder, (module, suffix) of files put beside another, and what cannot be read."""
    names: "set[str]" = set()
    suffixes: "set[tuple[str, str]]" = set()
    unknown: "list[str]" = []
    for path in sorted(SOURCES.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        aliases = {target.id for node in ast.walk(tree) if isinstance(node, ast.Assign)
                   and _is_data_folder(node.value, set()) for target in node.targets if isinstance(target, ast.Name)}
        inner = set()  # the left side of a longer chain: `data / "logs"` within `data / "logs" / "collector.log"`
        for node in ast.walk(tree):  # breadth first: the whole chain comes before its parts
            if isinstance(node, ast.Call):
                suffix = _suffix(node)
                if suffix is not None:
                    suffixes.add((path.name, suffix))
            parts = _parts(node, aliases)
            if parts is None or id(node) in inner:
                continue
            inner.update(id(child) for child in ast.walk(node) if child is not node)
            if None in parts:
                unknown.append(f"{path.name}:{node.lineno}")
            else:
                names.add("/".join(parts))
    return names, suffixes, unknown


def temp_pattern() -> str:
    tree = ast.parse((SOURCES / "jsonio.py").read_text(encoding="utf-8"))
    return next(_text(node.value) for node in tree.body
                if isinstance(node, ast.Assign) and _name(node.targets[0]) == "TEMP_PREFIX") + "*"


def data_files() -> "set[str]":
    names, suffixes, _ = parse_sources()
    for site in suffixes:
        bases, _reason = SUFFIXES.get(site, ((), ""))
        names.update(base + site[1] for base in bases)
    names.add(temp_pattern())
    return names


# ---------------------------------------------------------------- the docs

def doc(name: str) -> str:
    return (ROOT / "docs" / name).read_text(encoding="utf-8")


def spans(text: str) -> "list[str]":
    return re.findall(r"`([^`]+)`", text)


def between(text: str, start: str, end: str) -> str:
    return text.split(start, 1)[1].split(end, 1)[0]


def table_names(text: str, header: str) -> "list[str]":
    """The code spans of the first column of the table that starts with `header`."""
    rows = text.split(header, 1)[1].split("\n")[2:]
    found = []
    for row in rows:
        if not row.startswith("|"):
            break
        found += spans(row.split("|")[1])
    return found


def expanded(entry: str) -> "list[str]":
    """``config api_fallback on|off`` as the two calls it stands for."""
    head, _, last = entry.rpartition(" ")
    return [f"{head} {value}".strip() for value in last.split("|")]


class CallsOfTheAppTest(unittest.TestCase):
    def setUp(self) -> None:
        self.calls = {" ".join(call) for call in allowed_calls()}
        self.keys = {call.split()[1] for call in self.calls if call.startswith("config ")}
        self.plain = {call for call in self.calls if not call.startswith("config ")}

    def assert_same(self, where: str, documented: "set[str]", expected: "set[str]") -> None:
        self.assertEqual((sorted(expected - documented), sorted(documented - expected)), ([], []),
                         f"{where}: (missing there, named there but not in ALLOWED of core.rs)")

    def test_the_shell_has_a_list_to_compare_with(self) -> None:
        self.assertIn("json", self.calls)
        self.assertTrue(self.keys)

    def test_the_table_of_the_cli_reference_lists_every_call_with_its_value(self) -> None:
        text = doc("cli.md").split("The app starts only these calls", 1)[1]
        self.assert_same("docs/cli.md", set(table_names(text, "| Call | Meaning |")), self.calls)

    def assert_list(self, where: str, entries: "list[str]") -> None:
        """A sentence names each call without a setting, and each setting with all its values or none."""
        plain = {e for e in entries if not e.startswith("config ")}
        self.assert_same(where, plain, self.plain)
        config = [e.split(" ") for e in entries if e.startswith("config ")]
        self.assert_same(f"{where} (keys of config)", {words[1] for words in config}, self.keys)
        with_values = {words[1] for words in config if len(words) > 2}
        documented = {call for words in config if len(words) > 2 for call in expanded(" ".join(words))}
        expected = {call for call in self.calls - self.plain if call.split()[1] in with_values}
        self.assert_same(f"{where} (values of config)", documented, expected)

    def test_the_privacy_notes_list_every_call(self) -> None:
        text = between(doc("privacy.md"), "It starts only the fixed list of core calls (", ")")
        self.assert_list("docs/privacy.md", spans(text))

    def test_the_architecture_text_lists_every_call(self) -> None:
        text = between(doc("architecture.md"), "The shell calls the core from a fixed\n  list (", ")")
        self.assert_list("docs/architecture.md", spans(text))

    def test_the_architecture_diagram_lists_every_call(self) -> None:
        box = between(doc("architecture.md"), "calls the core only from a", "• menu bar")
        text = " ".join(part.strip(" •") for line in box.split("\n") for part in line.split("│")[1:2])
        calls, keys = between(text + "$", "fixed list:", "$").split(" and config for ")
        entries = [c.strip() for c in calls.split(",")] + [f"config {k.strip()}" for k in keys.split(",")]
        self.assert_list("docs/architecture.md (box MAC APP)", entries)

    def test_the_installation_guide_names_the_commands_of_the_app(self) -> None:
        text = between(doc("installation.md"), "calls it only through ", ". With Homebrew")
        documented = {span.replace("tokentempo ", "") for span in spans(text)}
        expected = {call for call in self.calls if call.startswith("collect ")} | {"json", "config"}
        self.assert_same("docs/installation.md", documented, expected)


class DataFolderTest(unittest.TestCase):
    TABLES = (("privacy.md", "| File | Contents |"), ("architecture.md", "| File in the data folder | Contents |"))

    def test_every_path_below_the_data_folder_can_be_read_from_the_code(self) -> None:
        names, _, unknown = parse_sources()
        self.assertEqual(unknown, [], "a name below the data folder that is no plain text: the docs cannot be checked")
        self.assertIn("history.sqlite3", names)

    def test_every_suffix_of_the_code_is_explained_here(self) -> None:
        _, suffixes, _ = parse_sources()
        explained = set(SUFFIXES) | set(ELSEWHERE)
        self.assertEqual((sorted(suffixes - explained), sorted(explained - suffixes)), ([], []),
                         "(suffix in the code without an entry, entry without a suffix in the code)")

    def test_the_tables_list_every_file_and_no_other(self) -> None:
        files = data_files()
        for name, header in self.TABLES:
            with self.subTest(name):
                listed = set(table_names(doc(name), header))
                # "logs/" stands for what lies in it, "logs/collector.log" also for the folder.
                missing = {f for f in files - listed
                           if not any(e.endswith("/") and f"{f}/".startswith(e) for e in listed)
                           and not any(e.startswith(f"{f}/") for e in listed)}
                unfounded = {e for e in listed - files
                             if not (e.endswith("/") and any(f == e[:-1] or f.startswith(e) for f in files))}
                self.assertEqual((sorted(missing), sorted(unfounded)), ([], []),
                                 f"docs/{name}: (file of the code that is missing, entry the code does not have)")


if __name__ == "__main__":
    unittest.main()
