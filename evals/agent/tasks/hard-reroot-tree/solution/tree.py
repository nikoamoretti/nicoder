"""Trees for the org chart. A node is {"label": str, "children": [nodes]}; labels are unique in a tree."""
import copy


def _path(node, label):
    """The nodes from `node` down to the one with `label`, or None."""
    if node["label"] == label:
        return [node]
    for child in node["children"]:
        below = _path(child, label)
        if below is not None:
            return [node, *below]
    return None


def from_pov(tree, label):
    """The same tree seen from the node `label`: that node becomes the root and keeps its children; its old
    parent becomes one more child of it, that parent's old parent a child of the parent, and so on up to the old
    root. Everything else stays where it hangs. Returns a new tree (the given one is not changed), or None when
    no node has that label."""
    path = _path(tree, label)
    if path is None:
        return None
    above = None
    for index, node in enumerate(path):
        below = path[index + 1] if index + 1 < len(path) else None
        children = [copy.deepcopy(child) for child in node["children"] if child is not below]
        if above is not None:
            children.append(above)
        above = {"label": node["label"], "children": children}
    return above


def path_between(tree, start, end):
    """The labels on the way from node `start` to node `end`, both included, or None when either is missing."""
    seen_from_start = from_pov(tree, start)
    if seen_from_start is None:
        return None
    path = _path(seen_from_start, end)
    return None if path is None else [node["label"] for node in path]
