"""The shared base of the tests leaves nothing behind for the test after it."""

from __future__ import annotations

import os
import unittest
from unittest import mock

from helpers import TempHomeTestCase
from tokentempo import metering, sessionlogs, usagehours


class TempHomeTests(unittest.TestCase):
    def test_a_test_that_replaces_the_same_name_again_leaves_the_real_one(self) -> None:
        class Inner(TempHomeTestCase):
            def runTest(self) -> None:
                patcher = mock.patch("tokentempo.sessionlogs.log_roots", return_value=["other"])
                patcher.start()
                self.addCleanup(patcher.stop)

        def current() -> tuple:
            return (sessionlogs.log_roots, metering.ANNOUNCED, usagehours._settings_file,
                    os.environ.get("TOKENTEMPO_HOME"))

        before = current()
        result = unittest.TestResult()
        Inner().run(result)
        self.assertTrue(result.wasSuccessful(), result.errors)
        self.assertEqual(current(), before)


if __name__ == "__main__":
    unittest.main()
