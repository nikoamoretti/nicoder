import io
import tempfile
import unittest
from pathlib import Path

from todo import main


def run(folder, *argv):
    out = io.StringIO()
    code = main(["--file", str(Path(folder) / "todo.json"), *argv], out=out)
    return code, out.getvalue()


class TodoTest(unittest.TestCase):
    def test_add_and_list(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(run(folder, "add", "buy milk"), (0, "Added 1\n"))
            self.assertEqual(run(folder, "add", "call Sam"), (0, "Added 2\n"))
            self.assertEqual(run(folder, "list"), (0, "1. [ ] buy milk\n2. [ ] call Sam\n"))


if __name__ == "__main__":
    unittest.main()
