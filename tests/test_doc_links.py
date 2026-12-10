"""Every relative Markdown link in the documentation must resolve, anchors included.

Checked files: README.md, everything tracked under docs/, the skill, SECURITY.md and CONTRIBUTING.md
(a file that does not exist yet is skipped). The target must be a tracked file or a folder with tracked
files, so a link to an ignored file fails here as it would on GitHub. Anchors are compared with the
headings of the target and with explicit `<a id="…">` or `<a name="…">` targets (the glossary uses them) by GitHub's rule: lower case, punctuation except `-` and `_` removed, spaces
become `-`, duplicates get `-1`, `-2`. Links inside code blocks and inline code do not count.
"""

import posixpath
import re
import subprocess
import unittest
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent

CHECKED = ["README.md", "skills/tokentempo/SKILL.md", "SECURITY.md", "CONTRIBUTING.md"]

FENCE = re.compile(r"^\s*(```|~~~)")
INLINE_CODE = re.compile(r"`+[^`\n]*`+")
LINK = re.compile(r"!?\[[^\]\n]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
REFERENCE = re.compile(r"^\s{0,3}\[[^\]\n]+\]:\s*<?(\S+?)>?(?:\s+\"[^\"]*\")?\s*$")
HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$")
EXPLICIT_ANCHOR = re.compile(r"<a\s+(?:id|name)=[\"']([^\"']+)[\"']\s*>", re.IGNORECASE)


def tracked():
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, check=True, capture_output=True, text=True).stdout
    return set(out.splitlines())


def lines_outside_code(text):
    """Yield (line number, line) without fenced code blocks; inline code is blanked out."""
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        match = FENCE.match(line)
        if match:
            if fence is None:
                fence = match.group(1)
            elif match.group(1) == fence:
                fence = None
            continue
        if fence is None:
            yield number, INLINE_CODE.sub("", line)


def slug(heading):
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", heading)  # link text only
    text = text.replace("`", "").replace("*", "")
    text = text.strip().lower()
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def anchors(text):
    seen = {}
    found = set()
    # headings are read from the raw text: inline code in a heading stays part of its slug
    fence = None
    for line in text.splitlines():
        match = FENCE.match(line)
        if match:
            fence = match.group(1) if fence is None else (None if match.group(1) == fence else fence)
            continue
        if fence is not None:
            continue
        found.update(EXPLICIT_ANCHOR.findall(INLINE_CODE.sub("", line)))
        heading = HEADING.match(line)
        if heading:
            base = slug(heading.group(1))
            count = seen.get(base, 0)
            found.add(base if count == 0 else f"{base}-{count}")
            seen[base] = count + 1
    return found


def checked_files(files):
    docs = sorted(f for f in files if f.startswith("docs/") and f.endswith(".md"))
    return docs + [f for f in CHECKED if f in files]


def links(path):
    text = (ROOT / path).read_text(encoding="utf-8")
    for number, line in lines_outside_code(text):
        for match in LINK.finditer(line):
            yield number, match.group(1)
        reference = REFERENCE.match(line)
        if reference:
            yield number, reference.group(1)


def resolve(source, target, files):
    """Return a problem text, or None when the link is fine."""
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target):  # https:, mailto:
        return None
    path, _, anchor = target.partition("#")
    path, anchor = unquote(path), unquote(anchor)
    if path == "":
        dest = source
    else:
        dest = posixpath.normpath(posixpath.join(posixpath.dirname(source), path))
        if dest in files:
            pass
        elif any(f.startswith(dest.rstrip("/") + "/") for f in files):
            return None if anchor == "" else f"anchor on folder {dest}"
        else:
            return f"missing target {dest}"
    if anchor and dest.endswith(".md"):
        text = (ROOT / dest).read_text(encoding="utf-8")
        if anchor.lower() not in anchors(text):
            return f"no heading for #{anchor} in {dest}"
    return None


class SlugTest(unittest.TestCase):
    def test_github_rule(self):
        self.assertEqual(slug("`budget --json`: contract for agents"), "budget---json-contract-for-agents")
        self.assertEqual(slug("Wie die Prognose, für Agenten (v2)"), "wie-die-prognose-für-agenten-v2")
        self.assertEqual(slug("Snake_case and [a link](x.md)"), "snake_case-and-a-link")

    def test_duplicates_get_a_counter(self):
        self.assertEqual(anchors("# A\n## A\n### A\n"), {"a", "a-1", "a-2"})

    def test_explicit_targets_count_as_anchors(self):
        text = '<a id="fair-pace"></a>**fair pace**:\nText <a name="old-name"></a>\n`<a id="in-code"></a>`\n'
        self.assertEqual(anchors(text), {"fair-pace", "old-name"})

    def test_a_wrong_glossary_slug_is_a_problem(self):
        files = tracked()
        self.assertIsNone(resolve("README.md", "GLOSSARY.md#fair-pace", files))
        self.assertIn("no heading", resolve("README.md", "GLOSSARY.md#fair-pacee", files) or "")

    def test_code_blocks_hide_links_and_headings(self):
        text = "[ok](a.md)\n```\n[dead](b.md)\n# not a heading\n```\n`[dead](c.md)`\n"
        self.assertEqual([t for _, line in lines_outside_code(text) for t in LINK.findall(line)], ["a.md"])
        self.assertEqual(anchors(text), set())


class DocLinksTest(unittest.TestCase):
    def test_every_relative_link_resolves(self):
        files = tracked()
        problems = []
        for source in checked_files(files):
            for number, target in links(source):
                problem = resolve(source, target, files)
                if problem:
                    problems.append(f"{source}:{number}: {target}: {problem}")
        self.assertEqual(problems, [], "dead link or dead anchor")

    def test_docs_index_lists_every_doc(self):
        files = tracked()
        listed = {posixpath.normpath(posixpath.join("docs", target.partition("#")[0]))
                  for _, target in links("docs/README.md")}
        docs = {f for f in files if f.startswith("docs/") and f != "docs/README.md"}
        # a folder such as adr/ is listed once by its folder link
        unlisted = sorted(f for f in docs if f not in listed and not any(f.startswith(l + "/") for l in listed))
        self.assertEqual(unlisted, [], "docs/README.md lists every file under docs/ (the links themselves are resolved above)")

    def test_the_skill_has_no_relative_link(self):
        # The skill is read through a link into the installed copy, which holds only src/ and skills/:
        # a relative link to a file elsewhere in the repo points into nothing there.
        relative = [f"{number}: {target}" for number, target in links("skills/tokentempo/SKILL.md")
                    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target) and not target.startswith("#")]
        self.assertEqual(relative, [], "use an absolute link in the skill")


if __name__ == "__main__":
    unittest.main()
