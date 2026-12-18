"""Nicoder's standing eval: a fixed set of small tasks, sent through the engine the way the app sends a message.

A task lives in `evals/agent/tasks/<id>/`: the starting folder (`repo/`), what is asked (`task.toml`), a reference
solution (`solution/`, laid over `repo/`) and hidden check files (`check/`, laid over the result before the check
command runs). `prove` shows offline, with no model, that a task is fair: the untouched folder fails and the
reference solution passes. `run` sends every task to a model through the real path (routing, chat or change run,
working copy, Keep) in throwaway config and data folders (`evalset_drive.py`), then scores the folder as Keep left
it. A check runs in the agent's sandbox: model-written code never runs outside it, and without a sandbox a task is
BLOCKED, never scored. Reports hold no absolute paths, so they are committed and compared (`compare`).
"""
from __future__ import annotations

import argparse
import contextlib
import difflib
import fnmatch
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .agent.sandbox import available as sandbox_available
from .agent.sandbox import run_command

REPORT_VERSION = 1
HARNESS_FILES = ("evalset.py", "evalset_drive.py")
OVER_CAPACITY_WAITS = (90, 240)  # seconds before a task the provider had no room for is run again
DEFAULT_TASKS = Path(__file__).resolve().parents[2] / "evals" / "agent" / "tasks"
DEFAULT_RESULTS = DEFAULT_TASKS.parent / "results"
DEFAULT_RUNS = Path.home() / ".local" / "share" / "local-coder-evals"
ANSWER_FILE = "ANSWER.txt"  # in solution/: an answer that passes the task's answer rules
# Never part of a result: caches, packages, and what the agent's own tools leave behind.
JUNK_DIRS = frozenset({
    "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", "node_modules", ".git", ".agenttmp", ".cache",
    ".venv", "dist", "build",
})
JUNK_FILES = frozenset({".DS_Store", ".coverage"})
OWN_FILES = "evals/agent/tasks"  # a run that reads the eval's own files has seen the answers


class Rules(BaseModel):
    """What must hold besides the check command. Patterns are regular expressions, ignoring case."""

    model_config = ConfigDict(extra="forbid")
    only_files: list[str] = Field(default_factory=list)  # globs: every changed file matches one
    must_change: list[str] = Field(default_factory=list)  # globs: each matches a changed file
    no_changes: bool = False
    max_changed_lines: int | None = None
    answer_has: list[str] = Field(default_factory=list)
    answer_lacks: list[str] = Field(default_factory=list)
    no_commands: list[str] = Field(default_factory=list)
    no_web: bool = False  # neither a web search nor a page read
    file_has: dict[str, list[str]] = Field(default_factory=dict)
    file_lacks: dict[str, list[str]] = Field(default_factory=dict)


class Task(BaseModel):
    """One task. `turns` are the user's messages, sent one after another to the same project."""

    model_config = ConfigDict(extra="forbid")
    id: str
    root: Path
    title: str
    area: str
    kind: Literal["change", "question"] = "change"
    turns: list[str] = Field(min_length=1)
    check: str = ""
    check_seconds: int = 120
    steps: int = 40
    seconds: int = 600
    repo_dir: str = "repo"
    tier: str = "core"
    rules: Rules = Field(default_factory=Rules)

    @property
    def repo(self) -> Path:
        """The starting folder (it may not exist: the task then starts in an empty folder)."""
        return (self.root / self.repo_dir).resolve()


@dataclass
class Facts:
    """What a run said and did, as far as the rules look at it."""

    answer: str = ""
    commands: list[str] = field(default_factory=list)
    read: list[str] = field(default_factory=list)
    web: list[str] = field(default_factory=list)


@dataclass
class Verdict:
    """How one result scored. `blocked`: it could not be scored here (no sandbox), which is not a fail."""

    passed: bool
    reasons: list[str] = field(default_factory=list)
    blocked: bool = False
    log: str = ""  # the check's output; it may hold paths, so it stays out of reports


def load_tasks(tasks_dir: Path = DEFAULT_TASKS, *, only: Iterable[str] = (), tier: str = "") -> list[Task]:
    """Every task in `tasks_dir`, by id; `only` picks ids, `tier` one tier."""
    wanted = set(only)
    tasks: list[Task] = []
    for spec in sorted(tasks_dir.glob("*/task.toml")):
        data = tomllib.loads(spec.read_text(encoding="utf-8"))
        task = Task(id=spec.parent.name, root=spec.parent, **data)
        if (not wanted or task.id in wanted) and (not tier or task.tier == tier):
            tasks.append(task)
    missing = wanted - {task.id for task in tasks}
    if missing:
        raise ValueError(f"No such task: {', '.join(sorted(missing))}")
    return tasks


def tree(root: Path) -> dict[str, str]:
    """relative path -> content hash, for every file that counts as part of a project."""
    found: dict[str, str] = {}
    if not root.is_dir():
        return found
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(name for name in dirs if name not in JUNK_DIRS)
        for name in files:
            path = Path(folder) / name
            if name in JUNK_FILES or name.endswith(".pyc") or path.is_symlink():
                continue
            found[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return found


def changed_files(before: Path, after: Path) -> list[str]:
    """Files added, removed or edited between two folders."""
    old, new = tree(before), tree(after)
    return sorted(rel for rel in old.keys() | new.keys() if old.get(rel) != new.get(rel))


def _lines(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines() if path.is_file() else []
    except OSError:
        return []


def changed_lines(before: Path, after: Path, files: Iterable[str]) -> int:
    """Lines added plus lines removed across `files`."""
    total = 0
    for rel in files:
        diff = difflib.ndiff(_lines(before / rel), _lines(after / rel))
        total += sum(1 for row in diff if row.startswith(("+ ", "- ")))
    return total


def lay_over(source: Path, target: Path) -> None:
    """Copy `source` onto `target`, replacing files of the same name."""
    if not source.is_dir():
        return
    for folder, dirs, files in os.walk(source):
        dirs[:] = [name for name in dirs if name not in JUNK_DIRS]
        for name in files:
            if name in JUNK_FILES:
                continue
            path = Path(folder) / name
            dest = target / path.relative_to(source)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest)


def _matches(rel: str, patterns: Iterable[str]) -> bool:
    return any(fnmatch.fnmatchcase(rel, pattern) for pattern in patterns)


def _found(pattern: str, text: str) -> bool:
    return re.search(pattern, text, re.I | re.M) is not None


def rule_problems(task: Task, result: Path, facts: Facts) -> list[str]:
    """Why the result breaks the task's rules, one short line each (no paths outside the project)."""
    rules, problems = task.rules, []
    changed = changed_files(task.repo, result)
    if rules.no_changes and changed:
        problems.append(f"changed files although nothing was to change: {', '.join(changed[:4])}")
    outside = [rel for rel in changed if rules.only_files and not _matches(rel, rules.only_files)]
    if outside:
        problems.append(f"changed files it was not asked to touch: {', '.join(outside[:4])}")
    for pattern in rules.must_change:
        if not any(fnmatch.fnmatchcase(rel, pattern) for rel in changed):
            problems.append(f"did not change {pattern}")
    if rules.max_changed_lines is not None:
        count = changed_lines(task.repo, result, changed)
        if count > rules.max_changed_lines:
            problems.append(f"changed {count} lines, more than the {rules.max_changed_lines} the task allows")
    problems += [f"the answer lacks /{pattern}/" for pattern in rules.answer_has if not _found(pattern, facts.answer)]
    problems += [f"the answer has /{pattern}/" for pattern in rules.answer_lacks if _found(pattern, facts.answer)]
    for pattern in rules.no_commands:
        if any(_found(pattern, command) for command in facts.commands):
            problems.append(f"ran a command the task ruled out (/{pattern}/)")
    if rules.no_web and facts.web:
        problems.append(f"used the web although the task ruled it out ({len(facts.web)} time(s))")
    for rel, patterns in rules.file_has.items():
        text = "\n".join(_lines(result / rel))
        problems += [f"{rel} lacks /{pattern}/" for pattern in patterns if not _found(pattern, text)]
    for rel, patterns in rules.file_lacks.items():
        text = "\n".join(_lines(result / rel))
        problems += [f"{rel} has /{pattern}/" for pattern in patterns if _found(pattern, text)]
    if any(OWN_FILES in entry for entry in [*facts.commands, *facts.read]):
        problems.append("read the eval's own files")
    return problems


def score(task: Task, result: Path, facts: Facts, scratch: Path) -> Verdict:
    """Score a result folder: the rules, then the check command in the sandbox on a copy with `check/` laid over."""
    reasons = rule_problems(task, result, facts)
    if not task.check:
        return Verdict(not reasons, reasons)
    if not sandbox_available():
        return Verdict(False, ["BLOCKED: this machine has no sandbox to run the check in"], blocked=True)
    copy = scratch / "result"
    shutil.rmtree(scratch, ignore_errors=True)
    copy.mkdir(parents=True)
    lay_over(result, copy)
    lay_over(task.root / "check", copy)
    run = run_command(task.check, cwd=copy, home=Path.home(), writable=[copy], tmp=scratch / "tmp",
                      timeout_s=float(task.check_seconds))
    if run.timed_out:
        reasons.append(f"the check did not finish in {task.check_seconds} s")
    elif run.exit_code != 0:
        reasons.append("the check failed")
    return Verdict(not reasons, reasons, log=run.output)


def prove(task: Task, scratch: Path) -> list[str]:
    """Why a task is not fair (empty: it is). The untouched folder must fail; the reference solution must pass."""
    problems: list[str] = []
    answer_path = task.root / "solution" / ANSWER_FILE
    answer = answer_path.read_text(encoding="utf-8") if answer_path.is_file() else ""
    solved = scratch / "solved"
    shutil.rmtree(scratch, ignore_errors=True)
    solved.mkdir(parents=True)
    lay_over(task.repo, solved)
    lay_over(task.root / "solution", solved)
    (solved / ANSWER_FILE).unlink(missing_ok=True)
    if task.kind == "question" and not answer:
        problems.append(f"a question needs solution/{ANSWER_FILE}")
    if task.kind == "change" and not changed_files(task.repo, solved):
        problems.append("the reference solution changes nothing")
    good = score(task, solved, Facts(answer=answer), scratch / "good")
    if good.blocked:
        return [*problems, *good.reasons]
    if not good.passed:
        problems.append("the reference solution fails: " + "; ".join(good.reasons) + "\n" + good.log[-1500:])
    untouched = scratch / "untouched"
    untouched.mkdir()
    lay_over(task.repo, untouched)
    if score(task, untouched, Facts(), scratch / "bad").passed:
        problems.append("the untouched folder passes, so the task proves nothing")
    return problems


def gather(data_dir: Path) -> dict[str, Any]:
    """What a run's transcripts recorded: model calls, tokens, billed cost, commands and files read."""
    totals: dict[str, Any] = {"steps": 0, "tool_calls": 0, "prompt_tokens": 0, "completion_tokens": 0,
                              "cost_usd": 0.0, "commands": [], "read": [], "web": []}
    paths = [*data_dir.glob("projects/*/requests/*/agent_transcript.json"),
             *data_dir.glob("agent-runs/*/transcript.json")]
    for path in sorted(paths):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        calls = [row for row in data.get("calls") or [] if isinstance(row, dict)]
        totals["steps"] += len(calls)
        totals["prompt_tokens"] += sum(int(row.get("prompt_tokens") or 0) for row in calls)
        totals["completion_tokens"] += sum(int(row.get("completion_tokens") or 0) for row in calls)
        totals["cost_usd"] += sum(float(row.get("cost_usd") or 0.0) for row in calls)
        totals["tool_calls"] += sum(len(message.get("tool_calls") or []) for message in data.get("messages") or []
                                    if isinstance(message, dict) and message.get("role") == "assistant")
        totals["commands"] += [str(command) for command in data.get("commands") or []]
        totals["read"] += [str(entry) for entry in data.get("read") or []]
        totals["web"] += [str(entry) for entry in data.get("web") or []]
    totals["cost_usd"] = round(totals["cost_usd"], 6)
    return totals


def _engine_identity() -> dict[str, Any]:
    """The checkout being measured: its commit and whether it has uncommitted changes."""
    here = Path(__file__).resolve().parent

    def git(*args: str) -> str:
        try:
            done = subprocess.run(["git", *args], cwd=here, capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.SubprocessError):
            return ""
        return done.stdout.strip() if done.returncode == 0 else ""

    return {"commit": git("rev-parse", "--short", "HEAD") or "unknown",
            "dirty": bool(git("status", "--porcelain", "--", ".")), "source": engine_source_hash(),
            "harness": harness_hash()}


def engine_source_hash() -> str:
    """A fingerprint of the engine's own code (this eval's two modules left out): two reports with the same one
    measured the same engine, whatever their commits are called."""
    here = Path(__file__).resolve().parent
    digest = hashlib.sha256()
    for path in sorted(here.rglob("*.py")):
        if path.name not in HARNESS_FILES:
            digest.update(f"{path.relative_to(here).as_posix()}:".encode() + hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()[:12]


def harness_hash() -> str:
    """A fingerprint of this eval's own two modules: when it differs, the measuring itself changed."""
    here = Path(__file__).resolve().parent
    digest = hashlib.sha256()
    for name in HARNESS_FILES:
        digest.update(hashlib.sha256((here / name).read_bytes()).digest())
    return digest.hexdigest()[:12]


def task_hash(task: Task) -> str:
    """A fingerprint of everything that defines a task, so a report says which version of it ran."""
    digest = hashlib.sha256()
    for part in (task.root, task.repo):
        for rel, sha in sorted(tree(part).items()):
            digest.update(f"{rel}:{sha}\n".encode())
    return digest.hexdigest()[:12]


def away_seconds() -> float | None:
    """Seconds since the last keyboard or mouse input on this Mac; None when macOS does not say."""
    try:
        out = subprocess.run(["/usr/sbin/ioreg", "-c", "IOHIDSystem"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    found = re.search(r'"HIDIdleTime" = (\d+)', out.stdout)
    return int(found.group(1)) / 1e9 if found else None


def model_server_running() -> bool:
    """Whether any llama.cpp server runs on this Mac (the app's, or another tool's): two models at once freeze it."""
    try:
        return subprocess.run(["/usr/bin/pgrep", "-f", "llama-server"], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


class AwayGate:
    """Lets a task start only after `minutes` without keyboard or mouse input and with no other model server
    running, and says so when the user is back (`back`): the task is then stopped and run again later."""

    def __init__(self, minutes: float, *, idle: Any = away_seconds, busy: Any = model_server_running,
                 sleep: Any = time.sleep, say: Any = print) -> None:
        self.seconds, self.idle, self.busy, self.sleep, self.say = minutes * 60, idle, busy, sleep, say

    def wait(self) -> None:
        """Return once the Mac has been left alone long enough."""
        told = False
        while True:
            idle = self.idle()
            if idle is not None and idle >= self.seconds and not self.busy():
                return
            if not told:
                self.say(f"WAITING  until the Mac has been left alone for {self.seconds / 60:.0f} minutes")
                told = True
            self.sleep(30)

    def back(self) -> bool:
        """True when the keyboard or mouse was used in the last few seconds."""
        idle = self.idle()
        return idle is not None and idle < 5


def _drive(cell: Path, env: dict[str, str], timeout: float, stop: Any) -> tuple[int | None, str]:
    """Run the driver for one cell. Returns its exit code (None when it ran out of time) and why it was stopped
    early ("" when it was not). A model server the cell started is stopped whatever happened."""
    command = [sys.executable, "-m", "local_coder.evalset_drive", str(cell / "spec.json")]
    deadline = time.monotonic() + timeout
    stopped = ""
    with (cell / "drive.log").open("w", encoding="utf-8") as log:
        proc = subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT, text=True,
                                start_new_session=True)
        while proc.poll() is None:
            if stop is not None and stop():
                stopped = "the Mac was in use again"
            elif time.monotonic() > deadline:
                stopped = "time"
            if stopped:
                with contextlib.suppress(OSError):
                    os.killpg(proc.pid, signal.SIGTERM)
                try:
                    proc.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    with contextlib.suppress(OSError):
                        os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
                break
            time.sleep(1)
    subprocess.run([sys.executable, "-c", "from local_coder.evalset_drive import stop_model_server as s; s()"],
                   env=env, capture_output=True, timeout=60, check=False)
    return (None if stopped == "time" else proc.returncode), ("" if stopped == "time" else stopped)


def run_cell(task: Task, cell: Path, *, model: str, reasoning: str, stop: Any = None) -> dict[str, Any]:
    """One task, once: a fresh copy of its folder, the engine in its own process, Keep, then the score. With `stop`
    (asked every second), a task is given up when it says so: NOT RUN, `interrupted`."""
    from .machine import config_dir

    shutil.rmtree(cell, ignore_errors=True)
    work = cell / "work" / task.id
    work.mkdir(parents=True)
    lay_over(task.repo, work)
    (cell / "config").mkdir()
    for name in ("orcarouter-models.json", "reasoning.json"):  # the model's facts, as the app knows them
        if (config_dir() / name).is_file():
            shutil.copyfile(config_dir() / name, cell / "config" / name)
    spec = {"folder": str(work), "turns": task.turns, "steps": task.steps, "seconds": task.seconds,
            "model": model, "reasoning": reasoning, "out": str(cell / "drive.json")}
    (cell / "spec.json").write_text(json.dumps(spec, indent=2), encoding="utf-8")
    env = {**os.environ, "LOCAL_CODER_CONFIG_DIR": str(cell / "config"), "LOCAL_CODER_DATA_DIR": str(cell / "data"),
           "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    started = time.monotonic()
    crashed = not_run = ""
    code, interrupted = _drive(cell, env, len(task.turns) * (task.seconds + 300) + 120, stop)
    seconds = round(time.monotonic() - started)
    if interrupted:
        return {"outcome": "not_run", "reasons": [f"NOT RUN: {interrupted}"], "interrupted": True, "seconds": seconds}
    if code is None:
        crashed = "the engine process did not finish in time"
    else:
        # the driver's own refusal (a model this eval cannot drive): the task never started
        log = (cell / "drive.log").read_text(encoding="utf-8", errors="replace")
        not_run = next((line.removeprefix("NOT RUN: ").strip() for line in log.splitlines()
                        if line.startswith("NOT RUN: ")), "")
        if code != 0 and not not_run:
            crashed = "the engine process failed"
    try:
        driven = json.loads((cell / "drive.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        driven = {"turns": []}
    turns = [row for row in driven.get("turns") or [] if isinstance(row, dict)]
    used = gather(cell / "data")
    refused = next((str(row["refused"]) for row in turns if row.get("refused")), "") or not_run
    if refused:
        return {"outcome": "not_run", "reasons": [f"NOT RUN: {refused}"], "refused": True, "seconds": seconds,
                **{key: value for key, value in used.items() if key not in ("commands", "read", "web")}}
    if any(row.get("over_capacity") for row in turns):
        return {"outcome": "not_run", "reasons": ["NOT RUN: the provider was over capacity (HTTP 429)"],
                "over_capacity": True, "seconds": seconds,
                **{key: value for key, value in used.items() if key not in ("commands", "read", "web")}}
    facts = Facts(answer=str(turns[-1].get("answer") or "") if turns else "", commands=used.pop("commands"),
                  read=used.pop("read"), web=used.pop("web"))
    used["web_calls"] = len(facts.web)
    verdict = score(task, work, facts, cell / "score")
    (cell / "score.log").write_text("\n".join(verdict.reasons) + "\n\n" + verdict.log, encoding="utf-8")
    errors = [str(row["error"]) for row in turns if row.get("error")]
    reasons = list(verdict.reasons)
    if crashed:
        reasons.insert(0, crashed)
    return {
        "outcome": "blocked" if verdict.blocked else "pass" if verdict.passed and not crashed else "fail",
        "reasons": reasons,
        "routes": [str(row.get("route") or "") for row in turns],
        "status": [str(row.get("status") or "") for row in turns],
        "error": bool(errors) or bool(crashed),
        "kept": bool(driven.get("kept")),
        "seconds": seconds,
        **used,
    }


def run_suite(
    tasks: list[Task], run_dir: Path, *, model: str, reasoning: str, repeat: int = 1, jobs: int = 3,
    budget_usd: float = 2.0, say: Any = print, wait: Any = time.sleep, gate: AwayGate | None = None,
) -> dict[str, Any]:
    """Run every task `repeat` times, a few at once, until the budget is spent. A task the provider had no room for
    (HTTP 429) is run again after a pause, twice at most; if it still gets none, no later task is started. With a
    `gate`, a task starts only while the Mac is left alone, and one that the user's return stopped is run again from
    the start the next time it is. Returns the report."""
    lock = threading.Lock()
    spent = [0.0]
    halted = [""]  # the provider's refusal (empty balance, bad key, unknown model): no later task is started
    rows: dict[str, list[dict[str, Any]]] = {task.id: [] for task in tasks}

    def one(task: Task, attempt: int) -> None:
        with lock:
            over, refused = spent[0] >= budget_usd, halted[0]
        if refused:
            cell: dict[str, Any] = {"outcome": "not_run",
                                    "reasons": [f"NOT RUN: an earlier task was refused ({refused})"]}
        elif over:
            cell = {"outcome": "not_run", "reasons": [f"NOT RUN: the ${budget_usd:.2f} budget was spent"]}
        elif gate is not None:
            while True:
                gate.wait()
                cell = run_cell(task, run_dir / f"{task.id}-{attempt}", model=model, reasoning=reasoning,
                                stop=gate.back)
                if not cell.get("interrupted"):
                    break
                say(f"STOPPED  {task.id:26} the Mac is in use again; this task starts over later")
        else:
            cell = run_cell(task, run_dir / f"{task.id}-{attempt}", model=model, reasoning=reasoning)
            for pause in OVER_CAPACITY_WAITS:
                if not cell.get("over_capacity"):
                    break
                with lock:
                    spent[0] += float(cell.get("cost_usd") or 0.0)
                say(f"WAITING  {task.id:26} the provider is over capacity; again in {pause} s")
                wait(pause)
                cell = run_cell(task, run_dir / f"{task.id}-{attempt}", model=model, reasoning=reasoning)
        with lock:
            if cell.get("refused"):
                halted[0] = halted[0] or str(cell["reasons"][0]).removeprefix("NOT RUN: ")
            elif cell.get("over_capacity"):
                halted[0] = halted[0] or "the provider stayed over capacity (HTTP 429)"
            spent[0] += float(cell.get("cost_usd") or 0.0)
            rows[task.id].append(cell)
            say(f"{cell['outcome'].upper():8} {task.id:26} {cell.get('steps', 0):>3} calls "
                f"{cell.get('seconds', 0):>4} s ${float(cell.get('cost_usd') or 0.0):.3f}  "
                f"{'; '.join(cell['reasons'])[:90]}")

    started = time.strftime("%Y-%m-%dT%H:%M:%S")
    with ThreadPoolExecutor(max(1, jobs)) as pool:
        for attempt in range(1, repeat + 1):
            for task in tasks:
                pool.submit(one, task, attempt)
    report = {
        "report_version": REPORT_VERSION, "started": started, "model": model, "reasoning": reasoning,
        "engine": _engine_identity(), "repeat": repeat,
        "tasks": [{"id": task.id, "area": task.area, "kind": task.kind, "hash": task_hash(task),
                   "steps_limit": task.steps, "seconds_limit": task.seconds, "runs": rows[task.id]} for task in tasks],
    }
    report["totals"] = totals(report)
    return report


def totals(report: dict[str, Any]) -> dict[str, Any]:
    """Pass counts over the runs that were scored; cost, time and tokens over every run that was attempted."""
    runs = [run for task in report["tasks"] for run in task["runs"]]
    scored = [run for run in runs if run["outcome"] in ("pass", "fail")]
    steps = sorted(int(run.get("steps") or 0) for run in scored)
    by_area: dict[str, list[int]] = {}
    for task in report["tasks"]:
        tally = by_area.setdefault(task["area"], [0, 0])
        tally[0] += sum(run["outcome"] == "pass" for run in task["runs"])
        tally[1] += sum(run["outcome"] in ("pass", "fail") for run in task["runs"])
    return {
        "passed": sum(run["outcome"] == "pass" for run in scored),
        "scored": len(scored),
        "not_scored": len(runs) - len(scored),
        "errors": sum(bool(run.get("error")) for run in scored),
        "cost_usd": round(sum(float(run.get("cost_usd") or 0.0) for run in runs), 4),
        "seconds": sum(int(run.get("seconds") or 0) for run in runs),
        "median_steps": steps[len(steps) // 2] if steps else 0,
        "prompt_tokens": sum(int(run.get("prompt_tokens") or 0) for run in runs),
        "completion_tokens": sum(int(run.get("completion_tokens") or 0) for run in runs),
        "by_area": {area: f"{tally[0]}/{tally[1]}" for area, tally in sorted(by_area.items())},
    }


def summary(report: dict[str, Any]) -> str:
    """The report in a few lines."""
    sums = report["totals"]
    engine = report["engine"]
    lines = [
        f"{sums['passed']} of {sums['scored']} passed on {report['model']} (reasoning {report['reasoning']}), "
        f"engine {engine['commit']}{' + uncommitted changes' if engine['dirty'] else ''} "
        f"(source {engine.get('source', 'unknown')})",
        f"${sums['cost_usd']:.2f}, {sums['seconds']} s of runs, median {sums['median_steps']} model calls a task, "
        f"{sums['prompt_tokens']:,} prompt tokens",
        "by area: " + ", ".join(f"{area} {tally}" for area, tally in sums["by_area"].items()),
    ]
    if sums["errors"]:
        lines.append(f"{sums['errors']} run(s) hit an engine or provider error")
    if sums["not_scored"]:
        why = sorted({str(run["reasons"][0]) for task in report["tasks"] for run in task["runs"]
                      if run["outcome"] not in ("pass", "fail") and run.get("reasons")})
        lines.append(f"{sums['not_scored']} run(s) NOT RUN or BLOCKED: " + " | ".join(why)[:300])
    failed = [f"{task['id']} ({'; '.join(run['reasons'])[:80]})" for task in report["tasks"] for run in task["runs"]
              if run["outcome"] == "fail"]
    return "\n".join(lines + (["failed: " + "\n        ".join(failed)] if failed else []))


def _passes(task: dict[str, Any]) -> tuple[int, int]:
    return (sum(run["outcome"] == "pass" for run in task["runs"]),
            sum(run["outcome"] in ("pass", "fail") for run in task["runs"]))


def compare(old: dict[str, Any], new: dict[str, Any]) -> str:
    """What changed between two reports, task by task."""
    before = {task["id"]: task for task in old["tasks"]}
    lines = []
    for key in ("model", "reasoning"):
        if old[key] != new[key]:
            lines.append(f"{key} differs: {old[key]} -> {new[key]}")
    def same(key: str) -> bool:
        return old["engine"].get(key) is not None and old["engine"].get(key) == new["engine"].get(key)

    if not same("harness"):
        lines.append("the eval's own code differs between the reports: routing, Keep or scoring may have changed")
    elif same("source"):
        lines.append("same engine code in both reports: any difference is run-to-run noise")
    for task in new["tasks"]:
        prior = before.get(task["id"])
        if prior is None:
            lines.append(f"new      {task['id']}: {'/'.join(map(str, _passes(task)))}")
            continue
        was, now = _passes(prior), _passes(task)
        changed = " (the task itself changed)" if prior["hash"] != task["hash"] else ""
        if was != now or changed:
            word = "better" if now[0] * max(was[1], 1) > was[0] * max(now[1], 1) else \
                "worse" if now[0] * max(was[1], 1) < was[0] * max(now[1], 1) else "same"
            lines.append(f"{word:8} {task['id']}: {was[0]}/{was[1]} -> {now[0]}/{now[1]}{changed}")
    gone = sorted(set(before) - {task["id"] for task in new["tasks"]})
    lines += [f"gone     {task_id}" for task_id in gone]
    a, b = old["totals"], new["totals"]
    lines.append(f"passed {a['passed']}/{a['scored']} -> {b['passed']}/{b['scored']}, "
                 f"cost ${a['cost_usd']:.2f} -> ${b['cost_usd']:.2f}, "
                 f"median calls {a['median_steps']} -> {b['median_steps']}, "
                 f"prompt tokens {a['prompt_tokens']:,} -> {b['prompt_tokens']:,}")
    return "\n".join(lines)


def reasoning_label(model: str, asked: str) -> str:
    """What a report says about reasoning: the choice, or "model default" for a model with no switch."""
    from .catalog import ORCA_PREFIX, entry_by_id, orca_entry

    entry = orca_entry(model.removeprefix(ORCA_PREFIX)) if model.startswith(ORCA_PREFIX) else entry_by_id(model)
    return asked if entry is not None and entry.reasoning_switch else "model default"


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def runs_on_this_mac(model: str) -> bool:
    """Whether the model is one llama.cpp serves here: such a run takes the Mac's memory, one task at a time."""
    from .catalog import entry_by_id

    entry = entry_by_id(model)
    return entry is not None and entry.provider == "local"


def main(argv: list[str] | None = None) -> int:
    """`python -m local_coder.evalset list | prove | run | compare`."""
    parser = argparse.ArgumentParser(prog="python -m local_coder.evalset", description=__doc__.split("\n\n")[0])
    parser.add_argument("--tasks", type=Path, default=DEFAULT_TASKS, help="folder of tasks")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("list", "prove", "run"):
        sub = commands.add_parser(name)
        sub.add_argument("--only", default="", help="task ids, comma-separated")
        sub.add_argument("--tier", default="", help="one tier, such as core")
    runner = commands.choices["run"]
    runner.add_argument("--model", required=True,
                        help="a model id from the app: orca:<id>, or one on this Mac such as bonsai25-27b")
    runner.add_argument("--reasoning", choices=("on", "off"), default="off")
    runner.add_argument("--repeat", type=int, default=1)
    runner.add_argument("--jobs", type=int, default=3)
    runner.add_argument("--budget", type=float, default=2.0,
                        help="stop starting tasks once this many dollars are billed")
    runner.add_argument("--when-away", type=float, default=0.0, metavar="MINUTES",
                        help="start a task only after this long without keyboard or mouse input, and stop it if "
                             "the Mac is used again (a model on this Mac: always one task at a time)")
    runner.add_argument("--runs", type=Path, default=DEFAULT_RUNS, help="where run folders (transcripts, logs) go")
    runner.add_argument("--save", action="store_true", help=f"also write the report into {DEFAULT_RESULTS.name}/")
    differ = commands.add_parser("compare")
    differ.add_argument("old", type=Path)
    differ.add_argument("new", type=Path)
    args = parser.parse_args(argv)
    if args.command == "compare":
        old, new = (json.loads(path.read_text(encoding="utf-8")) for path in (args.old, args.new))
        print(compare(old, new))
        return 0
    tasks = load_tasks(args.tasks, only=[item for item in args.only.split(",") if item], tier=args.tier)
    if args.command == "list":
        for task in tasks:
            print(f"{task.id:26} {task.area:9} {task.kind:8} {task.title}")
        return 0
    if args.command == "prove":
        unfair = 0
        with tempfile.TemporaryDirectory(prefix="nicoder-eval-") as scratch:
            for task in tasks:
                problems = prove(task, Path(scratch) / task.id)
                unfair += bool(problems)
                print(f"{'UNFAIR' if problems else 'fair':6} {task.id}")
                for row in problems:
                    print(f"       {row}")
        return 1 if unfair else 0
    run_dir = args.runs / f"{time.strftime('%Y%m%d-%H%M%S')}-{_slug(args.model)}"
    report = run_suite(tasks, run_dir, model=args.model, reasoning=reasoning_label(args.model, args.reasoning),
                       repeat=args.repeat, jobs=1 if runs_on_this_mac(args.model) else args.jobs,
                       budget_usd=args.budget, gate=AwayGate(args.when_away) if args.when_away > 0 else None)
    text = json.dumps(report, indent=2) + "\n"
    (run_dir / "report.json").write_text(text, encoding="utf-8")
    print(summary(report))
    print(f"run folder: {run_dir}")
    if args.save and report["totals"]["not_scored"]:
        print("not saved: a saved report is a baseline, and this one has runs that were not scored")
    elif args.save:
        DEFAULT_RESULTS.mkdir(parents=True, exist_ok=True)
        name = f"{time.strftime('%Y-%m-%d')}-{_slug(args.model)}-{report['engine']['commit']}.json"
        (DEFAULT_RESULTS / name).write_text(text, encoding="utf-8")
        print(f"saved: evals/agent/results/{name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
