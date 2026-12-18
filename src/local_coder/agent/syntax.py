"""A syntax check for the file the agent just wrote: the error comes back with the edit, not three steps later.

JSON and TOML are parsed here. Everything else is parsed by the language's own tool inside the agent's sandbox
(python3, node, esbuild from the project's node_modules, bash, swiftc), read-only and with a short time limit.
The check only ever adds a sentence to the tool result: it never blocks or undoes the edit, and when a checker is
missing, slow or says something this module does not understand, it says nothing rather than guess. It finds
syntax errors only; types and behaviour are still the project's own build and tests.
"""
from __future__ import annotations

import json
import re
import shlex
import tomllib
from collections.abc import Callable
from pathlib import Path

from .sandbox import CommandResult

CHECK_SECONDS = 15.0
MAX_BYTES = 1_500_000
Runner = Callable[[str, float], CommandResult]

_PYTHON = (
    "import ast, sys\n"
    "try:\n"
    "    ast.parse(open(sys.argv[1], 'rb').read())\n"
    "except SyntaxError as e:\n"
    "    print(f'line {e.lineno}: {e.msg}')\n"
    "    sys.exit(3)\n"
)
_JSON_WITH_COMMENTS = re.compile(r"^(?:tsconfig|jsconfig).*\.json$|\.code-workspace$|^\.(?:eslintrc|babelrc|swcrc)")
_JSX = re.compile(r"<[A-Za-z][\w.]*(?:\s[^<>]*)?/?>|<>|@flow|import\s+type\b")
_NODE_AT = re.compile(r":(\d+)\s*$")
_ESBUILD = re.compile(r"\[ERROR\]\s*(.+)\n\s*\n\s*.*?:(\d+):\d+:", re.S)
_BASH = re.compile(r"line (\d+): (.+)")
_SWIFT = re.compile(r":(\d+):\d+: error: (.+)")


def _in_process(path: Path, text: str) -> str | None:
    """JSON and TOML: '' when fine, the error when not, None when this is not such a file."""
    name = path.name.lower()
    if name.endswith(".json"):
        if _JSON_WITH_COMMENTS.search(name) or ".vscode" in path.parts:
            return ""
        try:
            json.loads(text)
        except ValueError as exc:
            line = getattr(exc, "lineno", None)
            message = getattr(exc, "msg", str(exc))
            # Some tools read JSON with comments; a file that has them is not ours to judge.
            return "" if re.search(r"^\s*//|/\*", text, re.M) else f"line {line}: {message}"
        return ""
    if name.endswith(".toml"):
        try:
            tomllib.loads(text)
        except tomllib.TOMLDecodeError as exc:
            return str(exc)[:200]
        return ""
    return None


def _esbuild(path: Path, root: Path | None) -> Path | None:
    """The project's own esbuild (Vite brings one), looked for from the file up to the working copy's root."""
    for folder in path.parents:
        tool = folder / "node_modules" / ".bin" / "esbuild"
        if tool.is_file():
            return tool
        if root is None or folder == root or root not in folder.parents:
            return None
    return None


def _command(path: Path, text: str, root: Path | None) -> tuple[str, str] | None:
    """(kind, command) for the file's checker, or None when there is none."""
    suffix, quoted = path.suffix.lower(), shlex.quote(str(path))
    if suffix in (".py", ".pyi"):
        return "python", f"python3 -c {shlex.quote(_PYTHON)} {quoted}"
    if suffix in (".ts", ".tsx", ".jsx", ".mts", ".cts") or (suffix == ".js" and _JSX.search(text)):
        tool = _esbuild(path, root)
        loader = {".js": "jsx", ".mts": "ts", ".cts": "ts"}.get(suffix, suffix[1:])
        return ("esbuild", f"{shlex.quote(str(tool))} --loader={loader} --log-level=error --color=false "
                           f"< {quoted} > /dev/null") if tool else None
    if suffix in (".js", ".mjs", ".cjs"):
        return "node", f"node --check {quoted}"
    if suffix in (".sh", ".bash") or text.startswith(("#!/bin/bash", "#!/usr/bin/env bash", "#!/bin/sh")):
        return "bash", f"bash -n {quoted}"
    if suffix == ".swift":
        return "swift", f"xcrun swiftc -parse {quoted}"
    return None


def _read(kind: str, result: CommandResult) -> str:
    """The checker's verdict as 'line N: what is wrong', or '' when it passed or its output is not understood."""
    if result.timed_out or result.cancelled or result.exit_code in (None, 0):
        return ""
    output = result.output or ""
    if kind == "python":
        row = output.strip().splitlines()[-1] if output.strip() else ""
        return row if result.exit_code == 3 and row.startswith("line ") else ""
    if kind == "node":
        message = next((row.strip() for row in output.splitlines() if row.startswith("SyntaxError")), "")
        first = output.strip().splitlines()[0] if output.strip() else ""
        at = _NODE_AT.search(first)
        return f"line {at.group(1)}: {message.removeprefix('SyntaxError: ')}" if message and at else ""
    if kind == "esbuild":
        found = _ESBUILD.search(output)
        return f"line {found.group(2)}: {' '.join(found.group(1).split())}" if found else ""
    if kind == "bash":
        found = _BASH.search(output)
        return f"line {found.group(1)}: {found.group(2).strip()}" if found and result.exit_code == 2 else ""
    if kind == "swift":
        found = _SWIFT.search(output)
        return f"line {found.group(1)}: {found.group(2).strip()}" if found else ""
    return ""


def check(path: Path, text: str, *, run: Runner | None, root: Path | None = None) -> str:
    """'' when the file parses (or cannot be judged), else one line naming the first syntax error."""
    if len(text) > MAX_BYTES:
        return ""
    try:
        verdict = _in_process(path, text)
        if verdict is not None:
            return verdict
        planned = _command(path, text, root)
        if planned is None or run is None:
            return ""
        return _read(planned[0], run(planned[1], CHECK_SECONDS))[:300]
    except Exception:  # noqa: BLE001 — a check that breaks says nothing; the edit itself already happened
        return ""
