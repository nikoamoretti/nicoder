"""Trees for the org chart. A node is {"label": str, "children": [nodes]}; labels are unique in a tree."""


def from_pov(tree, label):
    """The same tree seen from the node `label`: that node becomes the root and keeps its children; its old
    parent becomes one more child of it, that parent's old parent a child of the parent, and so on up to the old
    root. Everything else stays where it hangs. Returns a new tree (the given one is not changed), or None when
    no node has that label."""
    raise NotImplementedError


def path_between(tree, start, end):
    """The labels on the way from node `start` to node `end`, both included, or None when either is missing."""
    raise NotImplementedError
