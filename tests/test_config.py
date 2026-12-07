import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from tokentempo import config as config_module
from tokentempo.config import Config


class DefaultSharedCachesTests(unittest.TestCase):
    """No path from the author's machine ships as a default."""

    def test_default_shared_caches_is_empty(self) -> None:
        self.assertEqual(tuple(config_module.DEFAULT_SHARED_CACHES), ())

    def test_fresh_config_has_no_shared_caches(self) -> None:
        self.assertEqual(Config().shared_caches, [])


if __name__ == "__main__":
    unittest.main()
