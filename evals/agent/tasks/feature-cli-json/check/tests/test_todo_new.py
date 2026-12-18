import json
import tempfile
import unittest

from test_todo import run


class NewCommandsTest(unittest.TestCase):
    def test_done_marks_the_item(self):
        with tempfile.TemporaryDirectory() as folder:
            run(folder, "add", "buy milk")
            run(folder, "add", "call Sam")
            self.assertEqual(run(folder, "done", "2"), (0, "Done 2\n"))
            self.assertEqual(run(folder, "list"), (0, "1. [ ] buy milk\n2. [x] call Sam\n"))

    def test_done_with_an_unknown_id(self):
        with tempfile.TemporaryDirectory() as folder:
            run(folder, "add", "buy milk")
            self.assertEqual(run(folder, "done", "7"), (1, "No item 7\n"))
            self.assertEqual(run(folder, "list"), (0, "1. [ ] buy milk\n"))

    def test_list_as_json(self):
        with tempfile.TemporaryDirectory() as folder:
            run(folder, "add", "buy milk")
            run(folder, "add", "call Sam")
            run(folder, "done", "1")
            code, text = run(folder, "list", "--json")
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(text), [
                {"id": 1, "text": "buy milk", "done": True},
                {"id": 2, "text": "call Sam", "done": False},
            ])

    def test_empty_list_as_json(self):
        with tempfile.TemporaryDirectory() as folder:
            code, text = run(folder, "list", "--json")
            self.assertEqual((code, json.loads(text)), (0, []))


if __name__ == "__main__":
    unittest.main()
