import tempfile
import unittest
from pathlib import Path

from settings import load


def load_text(text):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "settings.toml"
        path.write_text(text)
        return load(path)


class SettingsTest(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(load("/no/such/file.toml")["timeout"], 10)

    def test_file_wins(self):
        self.assertEqual(load_text("timeout = 30")["timeout"], 30)

    def test_bad_timeout(self):
        with self.assertRaises(ValueError):
            load_text("timeout = 0")


if __name__ == "__main__":
    unittest.main()
