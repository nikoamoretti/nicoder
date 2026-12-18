import copy
import unittest

from tree import from_pov, path_between


def node(label, *children):
    return {"label": label, "children": list(children)}


def tidy(tree):
    """Children in label order, so the order they come in does not matter."""
    if tree is None:
        return None
    return {"label": tree["label"], "children": sorted((tidy(c) for c in tree["children"]), key=lambda c: c["label"])}


#        root
#      /  |  \
#     a   b   c
#    / \      |
#   d   e     f
#       |
#       g
TREE = node("root", node("a", node("d"), node("e", node("g"))), node("b"), node("c", node("f")))


class FromPovTest(unittest.TestCase):
    def test_the_root_sees_the_same_tree(self):
        self.assertEqual(tidy(from_pov(TREE, "root")), tidy(TREE))

    def test_a_single_node(self):
        self.assertEqual(from_pov(node("x"), "x"), node("x"))

    def test_a_child_of_the_root(self):
        expected = node("b", node("root", node("a", node("d"), node("e", node("g"))), node("c", node("f"))))
        self.assertEqual(tidy(from_pov(TREE, "b")), tidy(expected))

    def test_a_node_with_children_keeps_them(self):
        expected = node("e", node("g"), node("a", node("d"), node("root", node("b"), node("c", node("f")))))
        self.assertEqual(tidy(from_pov(TREE, "e")), tidy(expected))

    def test_a_deep_leaf(self):
        expected = node("g", node("e", node("a", node("d"), node("root", node("b"), node("c", node("f"))))))
        self.assertEqual(tidy(from_pov(TREE, "g")), tidy(expected))

    def test_missing_label(self):
        self.assertIsNone(from_pov(TREE, "nope"))

    def test_the_given_tree_is_not_changed(self):
        before = copy.deepcopy(TREE)
        result = from_pov(TREE, "g")
        self.assertEqual(TREE, before)
        result["children"][0]["children"].clear()
        self.assertEqual(TREE, before)


class PathBetweenTest(unittest.TestCase):
    def test_to_itself(self):
        self.assertEqual(path_between(TREE, "g", "g"), ["g"])

    def test_down_from_the_root(self):
        self.assertEqual(path_between(TREE, "root", "g"), ["root", "a", "e", "g"])

    def test_up_to_the_root(self):
        self.assertEqual(path_between(TREE, "f", "root"), ["f", "c", "root"])

    def test_siblings(self):
        self.assertEqual(path_between(TREE, "d", "e"), ["d", "a", "e"])

    def test_across_the_root(self):
        self.assertEqual(path_between(TREE, "g", "f"), ["g", "e", "a", "root", "c", "f"])

    def test_missing_start_or_end(self):
        self.assertIsNone(path_between(TREE, "nope", "a"))
        self.assertIsNone(path_between(TREE, "a", "nope"))


if __name__ == "__main__":
    unittest.main()
