"""scripts/check-app-bundle.sh judges a built app bundle: identifier, signature, architectures, version.

The tests build tiny bundles in a temp folder and sign them with `codesign -s -`, like the real build.
They need macOS tools and are skipped without them.
"""

import json
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "check-app-bundle.sh"
IDENTIFIER = "io.github.muellerei.tokentempo"
VERSION = "1.2.3"
NOTICES = "Contents/Resources/LICENSES.txt"

TOOLS = ("codesign", "lipo", "clang")
MISSING = [tool for tool in TOOLS if shutil.which(tool) is None]


sys.path.insert(0, str(ROOT / "src"))

from tokentempo import installer  # noqa: E402


class AppIdentifierTest(unittest.TestCase):
    """The identifier is written down in four places; the Tauri configuration is the source."""

    def test_every_copy_names_the_identifier_of_the_tauri_configuration(self) -> None:
        source = json.loads((ROOT / "app/src-tauri/tauri.conf.json").read_text())["identifier"]
        self.assertEqual(installer.APP_ID, source)
        found = re.search(r'^IDENTIFIER="([^"]+)"', SCRIPT.read_text(), re.MULTILINE)
        self.assertIsNotNone(found)
        self.assertEqual(found.group(1), source)
        self.assertIn(f'application id "{source}"', (ROOT / "app/build.sh").read_text())


def run(*args):
    return subprocess.run([str(SCRIPT), *map(str, args)], capture_output=True, text=True)


@unittest.skipIf(MISSING, f"needs {', '.join(MISSING)}")
class CheckAppBundleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name)
        source = base / "main.c"
        source.write_text("int main(void) { return 0; }\n", encoding="utf-8")
        cls.thin = {}
        for arch in ("arm64", "x86_64"):
            cls.thin[arch] = base / f"prog-{arch}"
            subprocess.run(["clang", "-arch", arch, "-o", str(cls.thin[arch]), str(source)], check=True,
                           capture_output=True)
        cls.universal = base / "prog-universal"
        subprocess.run(["lipo", "-create", str(cls.thin["arm64"]), str(cls.thin["x86_64"]), "-output",
                        str(cls.universal)], check=True, capture_output=True)
        cls.count = 0

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def bundle(self, program=None, version=VERSION, identifier=IDENTIFIER, sign=True, plist_id=None,
               notices="MIT License\n"):
        """A signed mini bundle; `identifier=None` signs without -i
        (codesign then takes the identifier from the plist, so `plist_id` names it), `sign=False` leaves it unsigned.
        `notices` is the text of the licence file in the bundle, `None` leaves the file out. The file goes in before
        signing, like in the real build."""
        type(self).count += 1
        app = Path(self.tmp.name) / f"app{self.count}" / "TokenTempo.app"
        (app / "Contents" / "MacOS").mkdir(parents=True)
        shutil.copy(program or self.universal, app / "Contents" / "MacOS" / "TokenTempo")
        with open(app / "Contents" / "Info.plist", "wb") as handle:
            plistlib.dump({"CFBundleExecutable": "TokenTempo", "CFBundleIdentifier": plist_id or IDENTIFIER,
                           "CFBundleShortVersionString": version, "CFBundlePackageType": "APPL"}, handle)
        if notices is not None:
            (app / NOTICES).parent.mkdir(parents=True)
            (app / NOTICES).write_text(notices, encoding="utf-8")
        if sign:
            command = ["codesign", "--force", "-s", "-"]
            if identifier:
                command += ["-i", identifier]
            subprocess.run(command + [str(app)], check=True, capture_output=True)
        return app

    def test_a_correct_bundle_passes(self):
        result = run(self.bundle(), VERSION)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")

    def test_the_wrong_identifier_fails(self):
        result = run(self.bundle(identifier="com.example.other"), VERSION)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(len(result.stderr.splitlines()), 1)
        self.assertIn(IDENTIFIER, result.stderr)

    def test_no_fixed_identifier_fails(self):
        # signed without -i, codesign takes the identifier from Info.plist, not from our constant
        result = run(self.bundle(identifier=None, plist_id="com.example.fromplist"), VERSION)
        self.assertEqual(result.returncode, 1)
        self.assertIn(IDENTIFIER, result.stderr)

    def test_an_unsigned_bundle_fails(self):
        result = run(self.bundle(sign=False), VERSION)
        self.assertEqual(result.returncode, 1)
        self.assertIn("signature", result.stderr)

    def test_the_wrong_version_fails(self):
        result = run(self.bundle(), "9.9.9")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(len(result.stderr.splitlines()), 1)
        self.assertIn("9.9.9", result.stderr)
        self.assertIn(VERSION, result.stderr)

    def test_one_architecture_fails(self):
        for arch, missing in (("arm64", "x86_64"), ("x86_64", "arm64")):
            with self.subTest(arch=arch):
                result = run(self.bundle(program=self.thin[arch]), VERSION)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(len(result.stderr.splitlines()), 1)
                self.assertIn(missing, result.stderr)

    def test_a_program_changed_after_signing_fails(self):
        app = self.bundle()
        with open(app / "Contents" / "MacOS" / "TokenTempo", "ab") as handle:
            handle.write(b"tampered")
        result = run(app, VERSION)
        self.assertEqual(result.returncode, 1)
        self.assertIn("signature", result.stderr)

    def test_a_missing_bundle_fails(self):
        result = run(Path(self.tmp.name) / "nowhere" / "TokenTempo.app", VERSION)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(len(result.stderr.splitlines()), 1)
        self.assertIn("nowhere", result.stderr)

    def test_a_folder_without_a_program_fails(self):
        app = self.bundle()
        (app / "Contents" / "MacOS" / "TokenTempo").unlink()
        result = run(app, VERSION)
        self.assertEqual(result.returncode, 1)

    def test_every_error_gets_its_own_line(self):
        result = run(self.bundle(identifier="com.example.other", program=self.thin["arm64"], notices=None), "9.9.9")
        self.assertEqual(result.returncode, 1)
        lines = result.stderr.splitlines()
        self.assertEqual(len(lines), 4, result.stderr)
        self.assertTrue(any("LICENSES.txt" in line for line in lines))
        self.assertTrue(any(IDENTIFIER in line for line in lines))
        self.assertTrue(any("x86_64" in line for line in lines))
        self.assertTrue(any("9.9.9" in line for line in lines))

    def test_a_bundle_without_the_licence_notices_fails(self):
        result = run(self.bundle(notices=None), VERSION)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(len(result.stderr.splitlines()), 1)
        self.assertIn("LICENSES.txt", result.stderr)

    def test_an_empty_licence_file_fails(self):
        result = run(self.bundle(notices=""), VERSION)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(len(result.stderr.splitlines()), 1)
        self.assertIn("LICENSES.txt", result.stderr)

    def test_a_licence_file_added_after_signing_fails(self):
        # the file has to be in the bundle before Tauri signs, or the seal breaks
        app = self.bundle(notices=None)
        (app / NOTICES).parent.mkdir(parents=True)
        (app / NOTICES).write_text("MIT License\n", encoding="utf-8")
        result = run(app, VERSION)
        self.assertEqual(result.returncode, 1)
        self.assertIn("signature", result.stderr)

    def test_missing_arguments_fail(self):
        self.assertEqual(run().returncode, 1)
        self.assertEqual(run(self.bundle()).returncode, 1)


if __name__ == "__main__":
    unittest.main()
