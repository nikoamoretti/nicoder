import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "rotate.sh"


def run(names, keep):
    """Make the files oldest first, run the script, return (exit code, what is left)."""
    with tempfile.TemporaryDirectory() as folder:
        for age, name in enumerate(names):
            path = Path(folder) / name
            path.write_text("x")
            os.utime(path, (1_700_000_000 + age * 60, 1_700_000_000 + age * 60))
        done = subprocess.run(["bash", str(SCRIPT), folder, str(keep)], capture_output=True, text=True)
        return done.returncode, sorted(os.listdir(folder))


class RotateTest(unittest.TestCase):
    def test_keeps_the_newest(self):
        code, left = run(["a.bak", "b.bak", "c.bak", "d.bak"], 2)
        self.assertEqual((code, left), (0, ["c.bak", "d.bak"]))

    def test_keep_one(self):
        code, left = run(["a.bak", "b.bak", "c.bak"], 1)
        self.assertEqual((code, left), (0, ["c.bak"]))

    def test_fewer_files_than_keep(self):
        code, left = run(["a.bak", "b.bak"], 5)
        self.assertEqual((code, left), (0, ["a.bak", "b.bak"]))

    def test_names_with_spaces(self):
        code, left = run(["old one.bak", "mid one.bak", "new one.bak"], 1)
        self.assertEqual((code, left), (0, ["new one.bak"]))

    def test_other_files_stay(self):
        code, left = run(["notes.txt", "a.bak", "b.bak", "c.bak"], 1)
        self.assertEqual((code, left), (0, ["c.bak", "notes.txt"]))

    def test_no_backups_is_fine(self):
        code, left = run(["notes.txt"], 2)
        self.assertEqual((code, left), (0, ["notes.txt"]))


if __name__ == "__main__":
    unittest.main()
