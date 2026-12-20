#!/usr/bin/env python3
"""Judges the file of licence notices that goes into the Mac app.

Usage: check-licence-notices.py --about-json FILE --notices FILE --license FILE
                                (--manifest-path Cargo.toml | --tree-file FILE ...)

  --about-json    output of `cargo about generate --format json`
  --notices       the file made from it with the template (the file that ships)
  --license       LICENSE of the repository, the file has to start with it
  --manifest-path runs `cargo tree` for both macOS targets to get the crates that are built
  --tree-file     output of `cargo tree --prefix none --format '{p}'` instead (tests); repeatable

Exit 0 when everything holds. Otherwise exit 1 with one line per error on stderr.
`cargo about --fail` stops at a licence that is not allowed or not found, but it lets pass a licence whose text
it could not find in the source of the crate: it then writes the model text with `<year>` and
`<copyright holders>`. This script is the check for that.
"""

import argparse
import json
import re
import subprocess
import sys
from typing import Dict, List, Set, Tuple

TARGETS = ("aarch64-apple-darwin", "x86_64-apple-darwin")
PLACEHOLDERS = ("<year>", "<copyright holders>", "<owner>")
MPL = "MPL-2.0"
# The line the template writes under each crate of an MPL licence: MPL-2.0 section 3.2 asks to tell the
# recipient where the source of the covered code is.
SOURCE_LINE = "Source code of this version: https://crates.io/crates/{name}/{version}"

Crate = Tuple[str, str]


def parse_tree(text: str) -> Set[Crate]:
    """Name and version of every crate in `cargo tree` output, without our own (a path crate)."""
    found = set()
    for line in text.splitlines():
        if re.search(r" \(/", line):
            continue
        match = re.match(r"(\S+) v(\S+)", line)
        if match:
            found.add((match.group(1), match.group(2)))
    return found


def satisfied(expression: str, have: Set[str]) -> bool:
    """Whether the licences in `have` cover an SPDX expression: one part of `OR`, every part of `AND`."""
    tokens = re.findall(r"\(|\)|[^\s()/]+|/", expression)
    position = 0

    def peek():
        return tokens[position] if position < len(tokens) else None

    def take():
        nonlocal position
        position += 1
        return tokens[position - 1]

    def parse_or() -> bool:
        result = parse_and()
        while peek() is not None and (peek().upper() == "OR" or peek() == "/"):
            take()
            right = parse_and()
            result = result or right
        return result

    def parse_and() -> bool:
        result = parse_atom()
        while peek() is not None and peek().upper() == "AND":
            take()
            right = parse_atom()
            result = result and right
        return result

    def parse_atom() -> bool:
        token = take()
        if token == "(":
            result = parse_or()
            if peek() == ")":
                take()
            return result
        if peek() is not None and peek().upper() == "WITH":
            take()
            take()
        return token.rstrip("+") in have

    return parse_or()


def check(data: dict, notices: str, tree: Set[Crate], own_license: str) -> List[str]:
    errors = []
    expressions = {(c["package"]["name"], c["package"]["version"]): c["license"] for c in data["crates"]}
    listed = set(re.findall(r"^\s*\* (\S+) (\S+)(?: |$)", notices, re.MULTILINE))

    own_text = {}  # type: Dict[Crate, Set[str]]
    mpl_crates = set()
    for lic in data["licenses"]:
        for user in lic["used_by"]:
            key = (user["crate"]["name"], user["crate"]["version"])
            if lic["source_path"] is not None:
                own_text.setdefault(key, set()).add(lic["id"])
            if lic["id"] == MPL:
                mpl_crates.add(key)
        if lic["text"].strip() not in notices:
            errors.append("the text of %s is in the output of cargo-about but not in the notices" % lic["id"])

    if not notices.lstrip().startswith(own_license.strip()):
        errors.append("the notices do not start with the own licence")

    for placeholder in PLACEHOLDERS:
        if placeholder in notices:
            errors.append("the notices contain the placeholder %s" % placeholder)

    for name, version in sorted(tree):
        key = (name, version)
        label = "%s %s" % key
        if key not in expressions:
            errors.append("%s is built but missing in the output of cargo-about" % label)
            continue
        if key not in listed:
            errors.append("%s is built but missing in the notices" % label)
        have = own_text.get(key, set())
        if not satisfied(expressions[key], have):
            errors.append("%s has no licence text from its own source for '%s' (has: %s)"
                          % (label, expressions[key], ", ".join(sorted(have)) or "none"))

    for name, version in sorted(mpl_crates):
        line = SOURCE_LINE.format(name=name, version=version)
        if line not in notices:
            errors.append("%s %s is under %s and has no source line in the notices" % (name, version, MPL))

    return errors


def tree_of(manifest_path: str) -> Set[Crate]:
    crates = set()  # type: Set[Crate]
    for target in TARGETS:
        result = subprocess.run(
            ["cargo", "tree", "--locked", "-e", "normal,build", "--target", target, "--prefix", "none",
             "--format", "{p}", "--manifest-path", manifest_path],
            capture_output=True, text=True)
        if result.returncode != 0:
            raise SystemExit("cargo tree failed for %s: %s" % (target, result.stderr.strip()))
        crates |= parse_tree(result.stdout)
    return crates


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--about-json", required=True)
    parser.add_argument("--notices", required=True)
    parser.add_argument("--license", required=True)
    parser.add_argument("--manifest-path")
    parser.add_argument("--tree-file", action="append", default=[])
    args = parser.parse_args(argv)
    if not args.manifest_path and not args.tree_file:
        parser.error("one of --manifest-path and --tree-file is required")

    with open(args.about_json, encoding="utf-8") as handle:
        data = json.load(handle)
    with open(args.notices, encoding="utf-8") as handle:
        notices = handle.read()
    with open(args.license, encoding="utf-8") as handle:
        own_license = handle.read()
    if args.tree_file:
        tree = set()  # type: Set[Crate]
        for path in args.tree_file:
            with open(path, encoding="utf-8") as handle:
                tree |= parse_tree(handle.read())
    else:
        tree = tree_of(args.manifest_path)

    errors = check(data, notices, tree, own_license)
    for error in errors:
        print("check-licence-notices: %s" % error, file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
