"""Trusted coordinator: snapshots, local apply, review, Keep/Discard.

UI state stays here. The model writes file bodies; this module applies them
onto a disposable copy. The original tree changes only on Keep.
"""
from __future__ import annotations

import functools
import hashlib
import json
import shutil
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any, ParamSpec, TypeVar

from local_coder.engines.model_identity import ModelIdentityError, assert_identity, resolve_model_id
from local_coder.engines.opencode_client import OpenCodeError
from local_coder.engines.opencode_config import data_root
from local_coder.engines.opencode_pin import pin_record
from local_coder.engines.opencode_server import client_from_record, read_record, stop_owned
from local_coder.errorlog import record_error
from local_coder.general.budgets import RequestBudget, budget_for
from local_coder.general.candidate_check import (
    check_candidate,
    empty_app_reason,
    run_project_build,
    write_verification,
)
from local_coder.general.direct_write import (
    BudgetExhausted,
    CompletionResult,
    PromptTooLarge,
    ReplyOutcome,
    complete_files,
    fallback_explanation,
    local_complete,
    reply_prose,
)
from local_coder.general.inspect import classify_request, folder_problem, inspect_project
from local_coder.general.notebook import update_notebook
from local_coder.general.preview import check_preview_health, start_preview, stop_preview, write_preview_record
from local_coder.general.repair_context import (
    FileView,
    RepairState,
    build_repair_state,
    diagnostic_lines,
    error_keys,
    invalidate_views,
    write_repair_state,
)
from local_coder.general.request_state import (
    BUILT_ON,
    DISCARDED,
    DROPPED,
    KEPT,
    KEPT_WITH,
    UNDONE_BY,
    UNDONE_SENTENCE,
    WAITING,
    built_on,
    dropped_files,
    replaced_sentence,
    request_outcome,
    request_state,
    waiting_on_top,
    was_undone,
)
from local_coder.general.snapshot import (
    EMPTY_RESULT_SENTENCE,
    Delta,
    TreeIndex,
    apply_delta,
    compute_delta,
    conflict_sentence,
    copy_snapshot,
    index_tree,
    read_index,
    sync_source_tree,
    unified_diff,
    would_empty_project,
    write_index,
)
from local_coder.general.source_check import parse_retry_message
from local_coder.general.starter import lay_starter, starter_root
from local_coder.general.toolchain import ensure_ts_preview
from local_coder.hosted import provider_place
from local_coder.machine import is_hosted, load_machine_config
from local_coder.persistence import new_episode_id
from local_coder.server import ServerError, server_status

EventListener = Callable[[dict[str, Any]], None]
AgentChat = Callable[[list[dict[str, Any]], list[dict[str, Any]]], dict[str, Any]]
MAX_CHECK_REPAIRS = 8
AGENT_REPAIR_ROUNDS = 2
# A run that ran out of time or steps but changed files in that stretch carries on by itself, half an hour at a time,
# up to two hours in all (Nico, 2026-10-27: "after 30 minutes of working I ran out of time… Say continue").
AGENT_MORE_S = 1800
AGENT_MAX_WALL_S = 7200
# Carrying on resends a growing conversation each step (his 130-step half hour cost $2.46): it stops at this spend.
AGENT_KEEP_GOING_MAX_USD = 3.0
_KEEP_GOING = (
    "Keep going: carry on from where you are (don't start over) until the work is done, then run the project's "
    "checks and reply as asked."
)
AGENT_MAX_STEPS = 150  # was 80: a real spec (Nico's crime-data pipeline) ran out of steps before its page
_VITE_CONFIGS = ("vite.config.ts", "vite.config.js", "vite.config.mjs", "vite.config.mts")
# What makes a change a web change: Nicoder's checks (source scan, build, preview, empty page) look at these.
_WEB_SUFFIXES = (".tsx", ".ts", ".jsx", ".js", ".mjs", ".cjs", ".mts", ".cts", ".css", ".scss", ".sass", ".less",
                 ".html", ".vue", ".svelte")
_WEB_FOLDERS = ("src", "public")
_NO_WEB_FILES = ("This change touched no web files, so Nicoder's web checks (build, preview, page) did not run.")


class _GenerationLedger:
    """Count live completions against the current request budget."""

    def __init__(
        self,
        budget: RequestBudget,
        generation_limit: int | None = None,
        wall_seconds: int | None = None,
    ) -> None:
        self.budget = budget
        self.started = time.time()
        self.count = 0
        self.max_generations = (
            int(generation_limit) if generation_limit is not None else int(budget.max_generations)
        )
        self.wall_seconds = int(wall_seconds) if wall_seconds is not None else int(budget.wall_seconds)
        # A caller that set its own limits (a delegated draft, a test) gets exactly those: no carrying on.
        self.fixed = generation_limit is not None or wall_seconds is not None
        self.longest_generation_s = 0.0
        self.longest_check_s = 0.0

    def remaining_s(self) -> float:
        return max(0.0, float(self.wall_seconds) - (time.time() - self.started))

    def reserve_s(self) -> float:
        """Time one more model call plus its check is expected to need."""
        return max(8.0, self.longest_generation_s + self.longest_check_s)

    def can_generate(self) -> bool:
        return self.count < self.max_generations and self.remaining_s() > self.reserve_s()

    def stop_reason(self) -> str:
        if self.count >= self.max_generations:
            return "generation_limit"
        if self.remaining_s() <= self.reserve_s():
            return "wall_budget"
        return ""

    def note_generation(self, seconds: float) -> None:
        self.longest_generation_s = max(self.longest_generation_s, seconds)

    def extend(self, seconds: int, generations: int) -> None:
        """More time and model calls for a run that is still making progress."""
        self.wall_seconds += int(seconds)
        self.max_generations += int(generations)

    def elapsed_s(self) -> float:
        return time.time() - self.started

    def note_check(self, seconds: float) -> None:
        self.longest_check_s = max(self.longest_check_s, seconds)

    def snapshot(self) -> dict[str, Any]:
        return {
            "generations": self.count,
            "elapsed_s": round(time.time() - self.started, 2),
            "remaining_s": round(self.remaining_s(), 2),
            "max_generations": self.max_generations,
            "wall_seconds": self.wall_seconds,
            "longest_generation_s": round(self.longest_generation_s, 2),
            "longest_check_s": round(self.longest_check_s, 2),
        }


class GeneralError(Exception):
    def __init__(self, detail: str, code: str = "refused") -> None:
        super().__init__(detail)
        self.detail = detail
        self.code = code


_Params = ParamSpec("_Params")
_Result = TypeVar("_Result")
_RUNNING: dict[str, list[str]] = {}
_RUNNING_LOCK = threading.Lock()


@contextmanager
def _request_running(project_id: str, request_id: str = "") -> Iterator[None]:
    """Mark a request as in flight in its project.

    Discard never rewrites the working copy under it, and Keep never puts an older result into the folder
    under a request that is built on it.
    """
    with _RUNNING_LOCK:
        _RUNNING.setdefault(project_id, []).append(request_id)
    try:
        yield
    finally:
        with _RUNNING_LOCK:
            flights = _RUNNING.get(project_id, [])
            if request_id in flights:
                flights.remove(request_id)
            if not flights:
                _RUNNING.pop(project_id, None)


def _request_in_flight(project_id: str) -> bool:
    with _RUNNING_LOCK:
        return project_id in _RUNNING


def change_running_elsewhere(folder: str | Path) -> bool:
    """Whether a change is being made in another project right now (its checks may be using the one preview).

    A request this project reads as a question runs inside its own marker: that one does not count.
    """
    here = project_id_for(Path(folder).expanduser())
    with _RUNNING_LOCK:
        return any(project != here for project in _RUNNING)


def _requests_in_flight(project_id: str) -> set[str]:
    """The ids of the requests running in a project right now."""
    with _RUNNING_LOCK:
        return set(_RUNNING.get(project_id, ()))


def _tracks_running(function: Callable[_Params, _Result]) -> Callable[_Params, _Result]:
    """Wrap run_general_request: its first argument is the project folder.

    The request gets its id here when the caller gave none, so the marker names it from the start.
    """

    @functools.wraps(function)
    def wrapper(*args: _Params.args, **kwargs: _Params.kwargs) -> _Result:
        folder = args[0] if args else kwargs["user_path"]
        if not kwargs.get("request_id"):
            kwargs["request_id"] = new_episode_id()
        with _request_running(project_id_for(Path(str(folder)).expanduser()), str(kwargs["request_id"])):
            return function(*args, **kwargs)

    return wrapper


def project_id_for(path: Path) -> str:
    digest = hashlib.sha256(str(path.resolve()).encode("utf-8")).hexdigest()[:12]
    return f"{path.resolve().name}-{digest}"


def project_dir(project_id: str) -> Path:
    """The project's folder under the data root. Creates nothing: reading must not leave folders behind."""
    return data_root() / "projects" / project_id


def work_root(project_id: str) -> Path:
    path = project_dir(project_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def request_dir(project_id: str, request_id: str) -> Path:
    path = work_root(project_id) / "requests" / request_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def request_meta_path(project_id: str, request_id: str) -> Path:
    """Where a request's meta.json is, or would be. Creates nothing."""
    return project_dir(project_id) / "requests" / request_id / "meta.json"


def _emit(listener: EventListener | None, event_type: str, data: dict[str, Any] | None = None) -> None:
    if listener is None:
        return
    listener({"type": event_type, "data": data or {}, "phrase": _phrase(event_type, data or {})})


def _phrase(event_type: str, data: dict[str, Any]) -> str:
    mapping = {
        "preparing": "Making a working copy of the project.",
        "model_starting": "Loading the local model. This can take a minute.",
        "engine_starting": (
            str(data.get("detail") or "").strip()
            or ("Reusing the coding engine." if data.get("reused") else "Starting the coding engine.")
        ),
        "prompt_sent": (
            "The local model is writing code. Large models can sit here for several "
            "minutes while they read the project."
        ),
        "tool": str(data.get("detail") or f"Using {data.get('tool') or 'a tool'}."),
        "activity": str(data.get("detail") or "The model is working."),
        "working": (
            f"Still working — {data.get('elapsed_s', 0)} seconds so far. "
            f"{data.get('last') or 'Waiting for the next update.'}"
        ),
        "file_changed": f"Changed {data.get('path') or 'a file'}.",
        "check": "Checking the result.",
        "preview": "Opening a preview.",
        "budget": "Reached the time or step limit for this request.",
        "stopped": "Stopped.",
        "done": "Finished this attempt. Review the result.",
        "error": data.get("detail") or "Something went wrong.",
    }
    return str(mapping.get(event_type) or data.get("phrase") or event_type)


def live_dir(project_id: str) -> Path:
    """Sticky working copy reused across requests for the same project."""
    path = work_root(project_id) / "live"
    path.mkdir(parents=True, exist_ok=True)
    return path


def prepare_workspace(
    user_path: Path, request_id: str, *, allow_starter: bool, carry: bool = True,
) -> dict[str, Any]:
    """Snapshot the current user tree, including uncommitted work.

    The folder must already exist: a request never creates it. Only New Project and the welcome
    chat make folders. A request never writes into it either: its baseline is the folder as it is, and on an
    empty folder (when `allow_starter`) the blank starter is laid into the sticky working copy (`live/candidate`)
    and nowhere else, so the review lists the starter's files as the request's own new files and only a Keep
    writes them. A request built on a result that still waits (`_open_request_in`, which passes over
    discarded requests and requests that ended with no files of their own) takes that
    result's baseline as its own instead: its diff and its Keep are then measured from one starting
    point, so what was changed in the folder meanwhile is neither shown as the model's work nor
    reverted by Keep; it also takes that result's working copy as it is and never lays the starter again, which
    would overwrite the earlier request's edits. `carry=False` starts from the folder as it is now, whatever
    result still waits: a continuation does, which brings its own copy and inherits no baseline.
    """
    user_path = user_path.expanduser().resolve()
    problem = folder_problem(user_path)
    if problem:
        raise GeneralError(problem["summary"], code=problem["verdict"])
    pid = project_id_for(user_path)
    root = request_dir(pid, request_id)
    baseline = root / "baseline"
    candidate = root / "candidate"
    live_candidate = live_dir(pid) / "candidate"
    carried = _open_request_in(pid, request_id, live_candidate) if carry else None
    empty = not any(user_path.iterdir())
    inherited = carried is not None and _inherit_baseline(pid, carried, baseline, root / "baseline.json")
    if not inherited:
        # Nothing waits, or not all of its baseline is there: start from the folder as it is now.
        carried = None
        write_index(root / "baseline.json", copy_snapshot(user_path, baseline))
    # Real copies, not hardlinks: the engine writes the live tree, and a
    # shared inode would also mutate the frozen baseline.
    copy_snapshot(baseline, candidate)
    if not live_candidate.is_dir():
        copy_snapshot(baseline, live_candidate)
    elif carried is None:
        # Not built on a waiting result: start from the folder as it is now, whatever Keep, Discard or a
        # run that never finished left in the sticky copy (else the diff would undo what was kept).
        sync_source_tree(baseline, live_candidate)
    # The starter is part of this request's working copy, not of its baseline: Keep writes what the copy has beyond the
    # baseline, so a starter in the baseline would be one Keep never wrote. A request built on a waiting result has
    # its starter already. One that found a waiting result but could not use its baseline starts from the folder
    # without the starter (rare: the evidence was damaged; the starter-fresh-start later cut lays it there too).
    starter_used = bool(empty and allow_starter and carried is None)
    if starter_used:
        lay_starter(live_candidate)
    # Candidate-only: Keep can persist SWC so Bonsai TypeScript compiles next time.
    ensure_ts_preview(candidate)
    ensure_ts_preview(live_candidate)
    meta = {
        "request_id": request_id,
        "project_id": pid,
        "user_path": str(user_path),
        "baseline": str(baseline),
        "candidate": str(candidate),
        "engine_cwd": str(live_candidate),
        "starter_used": starter_used,
        "created_ts": time.time(),
        "engine": "local",
        "pin": pin_record(),
    }
    if carried:
        meta[BUILT_ON] = carried
    (root / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return meta


def _inherit_baseline(project_id: str, older_id: str, baseline: Path, frozen: Path) -> bool:
    """Copy the baseline of the waiting request this one is built on; False when it is not all there.

    The copy counts only if the older `baseline/` holds exactly the files its `baseline.json` lists:
    `copy_snapshot` of a missing or emptied folder copies nothing and raises nothing, and an empty baseline
    would list every file as added and make Keep refuse for nothing. The frozen index is copied as it is, so
    both requests start from byte-identical records. Nothing here may fail the request: a record that
    cannot be read just means the caller starts from the folder instead.
    """
    older = request_dir(project_id, older_id)
    try:
        listed = read_index(older / "baseline.json")
        copied = copy_snapshot(older / "baseline", baseline)
        if _identity(copied) != _identity(listed):
            return False
        shutil.copy2(older / "baseline.json", frozen)
    except (OSError, ValueError):
        return False
    return True


def prepare_recovery_workspace(historical_root: Path | str, request_id: str) -> dict[str, Any]:
    """Copy a failed candidate into a new request without mutating the original."""
    historical_root = Path(historical_root).expanduser().resolve()
    hist_meta = json.loads((historical_root / "meta.json").read_text(encoding="utf-8"))
    sentinel = (historical_root / "candidate" / "src" / "App.tsx").read_bytes()
    hist_meta_bytes = (historical_root / "meta.json").read_bytes()
    user_path = Path(str(hist_meta["user_path"]))
    pid = str(hist_meta["project_id"])
    root = request_dir(pid, request_id)
    copy_snapshot(historical_root / "baseline", root / "baseline")
    copy_snapshot(historical_root / "candidate", root / "candidate")
    write_index(root / "baseline.json", index_tree(root / "baseline"))
    write_index(root / "recovery_start.json", index_tree(root / "candidate"))
    meta = {
        "request_id": request_id,
        "project_id": pid,
        "user_path": str(user_path),
        "baseline": str(root / "baseline"),
        "candidate": str(root / "candidate"),
        "starter_used": False,
        "recovered_from": str(historical_root),
        "created_ts": time.time(),
        "engine": "local",
        "pin": pin_record(),
    }
    (root / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    if (historical_root / "meta.json").read_bytes() != hist_meta_bytes:
        raise GeneralError("historical meta.json changed during recovery copy", code="evidence")
    if (historical_root / "candidate" / "src" / "App.tsx").read_bytes() != sentinel:
        raise GeneralError("historical candidate changed during recovery copy", code="evidence")
    return meta


def _identity(index: TreeIndex) -> dict[str, str]:
    """The files a tree index lists, with the content identity of each."""
    return {rel: entry.sha256 for rel, entry in index.files.items()}


def _tree_hashes(root: Path) -> dict[str, str]:
    """Content identity of every snapshotted source file (node_modules and build output excluded)."""
    return _identity(index_tree(root))


def _src_hashes(root: Path) -> dict[str, str]:
    """SHA-256 of candidate web sources. Used to protect continuation identity."""
    hashes: dict[str, str] = {}
    src = root / "src"
    if not src.is_dir():
        return hashes
    for path in sorted(src.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in {".tsx", ".ts", ".css", ".js", ".jsx"}:
            continue
        rel = path.relative_to(root).as_posix()
        try:
            hashes[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            continue
    return hashes


def _align_continuation(meta: dict[str, Any], continue_from: str) -> None:
    """Reuse the historical candidate. Do not restart from the unchanged user folder."""
    hist = request_dir(str(meta["project_id"]), continue_from)
    if not hist.is_dir() or not (hist / "candidate").is_dir():
        raise GeneralError(
            f"cannot continue: {continue_from} has no candidate",
            code="evidence",
        )
    hist_cand = hist / "candidate"
    live = Path(meta.get("engine_cwd") or meta["candidate"])
    candidate = Path(meta["candidate"])
    hist_tree = _tree_hashes(hist_cand)
    live_before = _tree_hashes(live) if live.is_dir() else {}
    restored = False
    if hist_tree != live_before:
        copy_snapshot(hist_cand, live)
        restored = True
    if _tree_hashes(live) != hist_tree:
        raise GeneralError(f"cannot continue: working copy does not match {continue_from}", code="evidence")
    _publish_candidate(live, candidate)
    candidate_tree = _tree_hashes(candidate)
    if candidate_tree != hist_tree:
        raise GeneralError(f"cannot continue: candidate does not match {continue_from}", code="evidence")
    hist_hashes = _src_hashes(hist_cand)
    after_hashes = _src_hashes(live)
    record: dict[str, Any] = {
        "continued_from": continue_from,
        "historical_hashes": hist_hashes,
        "historical_tree": hist_tree,
        "live_hashes_before": live_before,
        "restored_live_from_historical": restored,
        "live_hashes_after": after_hashes,
        "candidate_hashes": _src_hashes(candidate),
        "candidate_tree_matches": True,
    }
    request_root = Path(meta["baseline"]).parent
    (request_root / "continuation.json").write_text(
        json.dumps(record, indent=2) + "\n", encoding="utf-8",
    )
    write_index(request_root / "recovery_start.json", index_tree(Path(meta["candidate"])))
    meta["continued_from"] = continue_from
    meta[BUILT_ON] = continue_from
    meta["continuation"] = {
        "continued_from": continue_from,
        "restored_live_from_historical": restored,
        "historical_app": hist_hashes.get("src/App.tsx"),
        "live_app": after_hashes.get("src/App.tsx"),
    }
    _save_meta(meta)


def load_meta(project_id: str, request_id: str) -> dict[str, Any]:
    return json.loads(request_meta_path(project_id, request_id).read_text(encoding="utf-8"))


def _project_metas(project_id: str) -> dict[str, dict[str, Any]]:
    """The readable request records of a project, by request id. Reads only; a damaged record is skipped."""
    metas: dict[str, dict[str, Any]] = {}
    folder = project_dir(project_id) / "requests"
    if not folder.is_dir():
        return metas
    for entry in folder.iterdir():
        try:
            meta = json.loads((entry / "meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(meta, dict):
            metas[entry.name] = meta
    return metas


def _result_indexes(meta: dict[str, Any]) -> tuple[TreeIndex, TreeIndex] | None:
    """A request's frozen baseline and its candidate, indexed; None when either is gone or cannot be read."""
    try:
        baseline = Path(str(meta["baseline"]))
        candidate = Path(str(meta["candidate"]))
        frozen = baseline.parent / "baseline.json"
        if not candidate.is_dir() or not (frozen.is_file() or baseline.is_dir()):
            return None
        before = read_index(frozen) if frozen.is_file() else index_tree(baseline)
        return before, index_tree(candidate)
    except (KeyError, OSError, ValueError):
        return None


def request_delta(meta: dict[str, Any]) -> Delta | None:
    """What a request changed: its frozen baseline against its candidate (meta.json keeps no file list).

    None when either is gone or cannot be read.
    """
    indexes = _result_indexes(meta)
    return compute_delta(*indexes) if indexes else None


def _created(meta: dict[str, Any]) -> float:
    try:
        return float(meta.get("created_ts") or 0)
    except (TypeError, ValueError):
        return 0.0


def _open_request_in(project_id: str, request_id: str, live: Path) -> str | None:
    """The waiting request whose result the project's working copy holds right now, or None.

    A request that starts from the working copy is built on it. The copy is sticky, so the newest request
    that counts decides, and only while it waits and has files: Keep puts a result in the project, so a kept
    request is never built on. Two kinds of request are passed over because they left the copy as the request
    before them had it: a discarded one, and a waiting one built on a result that ended with no files of its own
    (failed, stopped, answered, changed nothing; a continuation is never one). A running request is never
    passed over.

    Nothing passed over: the copy must hold every file that request changed, as it left them. Something passed
    over: the whole source tree of the copy must equal that request's result, or the stray file of a run that
    crashed would become part of the new request.
    """
    if not live.is_dir():
        return None
    metas = {rid: meta for rid, meta in _project_metas(project_id).items() if rid != request_id}
    running = _requests_in_flight(project_id)
    passed_over = False
    for rid in sorted(metas, key=lambda other: (_created(metas[other]), other), reverse=True):
        meta = metas[rid]
        state = request_state(meta)
        delta = request_delta(meta) if state == WAITING else None
        if rid not in running:
            if state == DISCARDED:
                passed_over = True
                continue
            if delta is not None and not delta.touched() and meta.get(BUILT_ON) and not meta.get("continued_from"):
                passed_over = True
                continue
        if delta is None or not delta.touched():
            return None
        result = Path(str(meta["candidate"]))
        if passed_over:
            return rid if _tree_hashes(live) == _tree_hashes(result) else None
        held, now = index_tree(result), index_tree(live)
        return rid if all(now.sha_of(rel) == held.sha_of(rel) for rel in delta.touched()) else None
    return None


def _newest(metas: dict[str, dict[str, Any]], request_ids: list[str]) -> str | None:
    """The most recently started of these requests, or None. In a stack that is the one to decide first."""
    return max(request_ids, key=lambda rid: (_created(metas[rid]), rid), default=None)


def _newer_request_to_decide(metas: dict[str, dict[str, Any]], request_id: str) -> str | None:
    """The newest request built on this one that still has changes to Keep or Discard, or None.

    Keeping that one puts this one's changes into the project too, so this one can not be decided alone.
    A newer request with no files has nothing to keep and does not count: it failed, was stopped or changed nothing
    (one that undid this one and ended normally has closed it instead, `_close_what_was_undone`).
    """
    deciding: list[str] = []
    for other in waiting_on_top(metas, request_id):
        delta = request_delta(metas[other])
        if delta is not None and delta.touched():
            deciding.append(other)
    return _newest(metas, deciding)


def _newer_request_running(project_id: str, metas: dict[str, dict[str, Any]], request_id: str) -> str | None:
    """The newest request built on this one that is running right now, or None.

    Keeping this one meanwhile would put its changes into the project under that request, which could then
    no longer be kept.
    """
    running = _requests_in_flight(project_id)
    return _newest(metas, [other for other in waiting_on_top(metas, request_id) if other in running])


def _carried_chain(
    metas: dict[str, dict[str, Any]], request_id: str,
) -> Iterator[tuple[str, dict[str, Any], set[str] | None]]:
    """The requests this one was built on, nearest first, each with the files it changed (None: that cannot be read).

    The result of each one is the base of the one after it, so a Keep of this request carries them all into the
    project. The walk stops at the first request that changed nothing: it published its starting copy as its
    result, so a request that continues it does not carry what lies below it (R1 adds a file, R2 on R1 is idle,
    R3 continues R2). A record that is gone ends the chain, as in `built_on`.

    A result that lists no files while its baseline lists some (`would_empty_project`) is either a request that deleted
    every file or a folder that was emptied or made unreadable, and the two look alike. Its files cannot be told, so it
    gives an empty set: it is closed as carried, and its baseline's files are not read as taken back by a later Keep.
    """
    for older_id in built_on(metas, request_id):
        older = metas.get(older_id)
        if older is None:
            continue
        indexes = _result_indexes(older)
        if indexes is None:
            yield older_id, older, None
            continue
        files = compute_delta(*indexes).touched()
        if not files:
            return
        yield older_id, older, set() if would_empty_project(*indexes) else files


def _close_what_went_in(metas: dict[str, dict[str, Any]], request_id: str, applied: list[str]) -> list[str]:
    """Close every waiting request this Keep carried into the project; returns their ids, nearest first.

    A request the kept one was built on is carried by definition: its result is the base of the kept one's. What
    the Keep did not write of it, the kept request took back, so that is recorded as the closed request's
    `dropped` list: its files minus `applied`. Per file, never by what the text says (a file the kept request
    changed again counts as carried). A result that lists no files has none to name (`_carried_chain`): it is
    closed with an empty `dropped` and reads "went in". A record that cannot be read is skipped; one that cannot be
    saved stays as it was: the Keep has happened and must not fail now, and the readers read it as closed all the same.
    """
    written = set(applied)
    closed: list[str] = []
    for older_id, older, files in _carried_chain(metas, request_id):
        if request_state(older) != WAITING or files is None:
            continue
        record = {**older, "kept": True, KEPT_WITH: request_id}
        dropped = sorted(files - written)
        if dropped:
            record[DROPPED] = dropped
        try:
            _save_meta(record)
        except (KeyError, OSError):
            continue
        older.update(record)
        closed.append(older_id)
    return closed


def _ended_normally(meta: dict[str, Any], cancel: threading.Event) -> bool:
    """True when the run finished the way a run does: not stopped, not cut short and not failed.

    Read from the run's own record, never from a model's words: Stop was not pressed, `stop_reason` is empty or
    `checks_passed`, `stopped_incomplete` is unset, and for the hosted agent its last status is `answered` (not
    `stopped`, `error`, `step_limit` or `time_limit`).
    """
    if cancel.is_set() or meta.get("stopped_incomplete") or meta.get("stop_reason") not in (None, "", "checks_passed"):
        return False
    if meta.get("engine") == "agent":
        agent = meta.get("agent")
        return isinstance(agent, dict) and agent.get("status") == "answered"
    return True


def _undid_the_stack(meta: dict[str, Any]) -> bool:
    """True when the request has no files of its own and its working copy is exactly the start of the stack.

    No files alone is not enough: an idle follow-up (a failure, an answer without edits) lists none either, because it
    publishes its baseline, but its copy is the result it was built on. So the copy is read too: it must list exactly
    the files the frozen baseline lists, with the same content. Anything that cannot be read is "no".
    """
    indexes = _result_indexes(meta)
    if indexes is None or compute_delta(*indexes).touched():
        return False
    live = Path(str(meta.get("engine_cwd") or meta["candidate"]))
    return live.is_dir() and _tree_hashes(live) == _identity(indexes[0])


def _close_what_was_undone(meta: dict[str, Any], cancel: threading.Event) -> list[str]:
    """Close every waiting request this one undid, nearest first; returns their ids. Called once, at the end of a run.

    A request built on a waiting result that ended normally with no files of its own, because its working copy is
    exactly the start of the stack, took every change of that stack back out. None of those files went into the
    project and a Keep of them would put back what he asked to remove, so each one is closed as discarded with
    `undone_by` naming this request: never as kept, since nothing went in. The walk is a Keep's (`_carried_chain`):
    nearest first, and it stops at the first request with no files. A request that is not waiting keeps its own words
    and a result that cannot be read is left as it was. A record that cannot be saved is left as it was too, and the
    walk ends there: no older request is closed over it, because the newer one stays keepable and its Keep carries the
    older one's files into the project, which the older one would then say were never added. Nothing here may fail the
    run. Only request records are written: never the folder, never the working copy, never this request's own record.

    A run that was stopped, failed or cut short closes nothing: Stop is "not that", a dropped stream is not a decision,
    a run that stopped halfway may have done only the first half of what he asked, and the older result is intact on
    disk, so its Keep still means what its card says (the copy is then at the start of the stack, so the next request is
    not built on it: the `undo-stopped` cut).
    """
    if not meta.get(BUILT_ON) or not _ended_normally(meta, cancel):
        return []
    closed: list[str] = []
    try:
        if not _undid_the_stack(meta):
            return []
        request_id = str(meta["request_id"])
        metas = {**_project_metas(str(meta["project_id"])), request_id: meta}
        for older_id, older, files in _carried_chain(metas, request_id):
            if request_state(older) != WAITING or files is None:
                continue
            record = {**older, "discarded": True, UNDONE_BY: request_id}
            _save_meta(record)  # one that cannot be saved raises into the guard below: the walk ends there
            older.update(record)
            closed.append(older_id)
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        pass  # a record or result that cannot be read leaves the rest as it was, and must never fail the run
    return closed


def _kept_requests_built_on(metas: dict[str, dict[str, Any]]) -> dict[str, list[str]]:
    """For each request, the kept requests that were built on it (through others too), newest first."""
    found: dict[str, list[str]] = {}
    for kept_id, meta in metas.items():
        if request_state(meta) == KEPT:
            for older_id in built_on(metas, kept_id):
                found.setdefault(older_id, []).append(kept_id)
    for kept_ids in found.values():
        kept_ids.sort(key=lambda rid: (_created(metas[rid]), rid), reverse=True)
    return found


def _read_as_closed(metas: dict[str, dict[str, Any]], request_id: str, kept_ids: list[str]) -> dict[str, Any] | None:
    """A copy of this still-open record as it reads when the newest kept request that carried it closed it, or None.

    The same fields and words as if the Keep had closed it at the time: `dropped` is its files minus the files the
    kept request changed (which that Keep wrote). None when no kept request carried it (the walk stops at a request
    with no files) or when a record or result needed to say what happened cannot be read: it then stays as it is.
    """
    for kept_id in kept_ids:
        for older_id, older, files in _carried_chain(metas, kept_id):
            if older_id != request_id:
                continue
            kept_delta = request_delta(metas[kept_id])
            if files is None or kept_delta is None:
                break
            record = {**older, "kept": True, KEPT_WITH: kept_id}
            dropped = sorted(files - kept_delta.touched())
            if dropped:
                record[DROPPED] = dropped
            return record
    return None


def records_as_read(metas: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The project's request records as every reader must read them (the snapshot, Keep, Discard, History, a question).

    A request that is still open in its record although a kept request was built on it (the Keep of an older build
    left it open, or its record could not be saved) reads as closed, from the kept request's record. Copies; nothing is
    written, by a read or by a refusal.
    """
    reading = dict(metas)
    for request_id, kept_ids in _kept_requests_built_on(metas).items():
        meta = metas.get(request_id)
        if meta is None or request_state(meta) != WAITING:
            continue
        try:
            reading[request_id] = _read_as_closed(metas, request_id, kept_ids) or meta
        except (AttributeError, KeyError, OSError, TypeError, ValueError):
            continue  # a result that cannot be read leaves the record as it is, and must never fail a read
    return reading


def ensure_model_server() -> dict[str, Any]:
    """Start the owned llama-server with tool-calling flags if needed. A hosted model needs none."""
    from local_coder.server import server_start as _start

    cfg = load_machine_config()
    if is_hosted(cfg):
        return {"ok": True, "started": False, "hosted": True}
    status = server_status(cfg)
    if status["healthy"] and status["owned"]:
        return {"ok": True, "started": False, "status": status}
    if status["healthy"] and not status["owned"]:
        raise GeneralError(
            f"A model server is already running at {cfg.endpoint} but Nicoder "
            "did not start it. Stop that server, or the app will not take it over.",
            code="foreign_server",
        )
    try:
        result = _start(cfg, wait_s=180)
    except ServerError as exc:
        raise GeneralError(str(exc), code="server") from exc
    return {"ok": True, "started": True, "status": server_status(cfg), "start": result}


@_tracks_running
def run_general_request(
    user_path: str | Path,
    text: str,
    *,
    request_id: str | None = None,
    kind: str = "create",
    listener: EventListener | None = None,
    cancel_event: threading.Event | None = None,
    model_id: str | None = None,
    fake_engine: Callable[[Path, str, threading.Event | None], None] | None = None,
    fake_complete: Callable[[str], str | CompletionResult] | None = None,
    start_preview_after: bool = True,
    generation_limit: int | None = None,
    continue_from: str | None = None,
    wall_seconds: int | None = None,
    agent_chat: AgentChat | None = None,
    attachments: Any = None,
    handoff: bool = False,
) -> dict[str, Any]:
    """Snapshot, ask the model for files, apply them, then review.

    A message that reads as a question is answered in the chat instead, unless the app's chat handed it over
    (`handoff`): its model already found that the message needs work.

    With an agent-capable model (or `agent_chat` in tests), Nicoder's own
    agent edits the working copy with tools instead of the file-block path.

    A request that ends normally with the working copy exactly as the stack it was built on started has undone that
    stack: the waiting requests it was built on are closed before the review is made (`_close_what_was_undone`).
    """
    from local_coder import attachments as attached

    folder = Path(user_path).expanduser().resolve()
    problem = folder_problem(folder)
    if problem:
        raise GeneralError(problem["summary"], code=problem["verdict"])
    files = attached.parse(attachments)
    inspection = inspect_project(folder)
    classified = (classify_request(text, inspection, chat_first=False) if text.strip() or not files
                  else {"kind": "code"})
    if classified["kind"] == "empty":
        raise GeneralError(classified["summary"], code="empty")
    if handoff:
        classified = {"kind": "code"}
    if classified["kind"] == "explain":
        from local_coder.app_service import explain_request

        return {"kind": "explain", **explain_request(folder, text)}
    if classified["kind"] == "chat":
        from local_coder.app_service import chat_request

        # The project reads it as a question: answered here, its steps shown and Stop honoured like a run's.
        return chat_request(folder, text, listener=listener, cancel=cancel_event)
    request_id = request_id or new_episode_id()
    ledger = _GenerationLedger(budget_for(kind), generation_limit=generation_limit, wall_seconds=wall_seconds)
    try:
        model = resolve_model_id(model_id)
    except ModelIdentityError as exc:
        raise GeneralError(exc.detail, code=exc.code) from exc
    _emit(listener, "preparing", {"request_id": request_id})
    # The engine is decided once. Every engine builds on the result that still waits in the working copy, the
    # hosted agent included; only a continuation does not (it brings its own copy and inherits no baseline).
    use_agent = fake_engine is None and (agent_chat is not None or (fake_complete is None and _agent_capable()))
    meta = prepare_workspace(folder, request_id, allow_starter=True, carry=not continue_from)
    meta["title"] = _title_line(text)
    _emit(listener, "activity", {"detail": "Working copy is ready."})
    candidate = Path(meta["candidate"])
    engine_cwd = Path(meta.get("engine_cwd") or candidate)
    if continue_from:
        _align_continuation(meta, continue_from)
        candidate = Path(meta["candidate"])
        engine_cwd = Path(meta.get("engine_cwd") or candidate)
        _emit(listener, "activity", {
            "detail": f"Continuing from {continue_from} without restarting the original folder.",
        })
    update_notebook(request_dir(meta["project_id"], request_id), goal=text.strip())
    cancel = cancel_event or threading.Event()
    if fake_engine is not None:
        fake_engine(engine_cwd, text, cancel)
        idle = _publish_candidate(engine_cwd, candidate, meta)
        if not idle and not cancel.is_set():
            _verify_and_repair(
                meta, candidate, engine_cwd, text, inspection, listener, cancel, ledger,
                complete=None, conversation="", start_preview_after=start_preview_after,
                allow_repair=False,
            )
    elif use_agent:
        from local_coder.agent.runner import context_chars_for, hosted_tool_chat

        cfg = load_machine_config()
        if agent_chat is None:
            if not is_hosted(cfg):
                _emit(listener, "model_starting", {})
                ensure_model_server()
            _emit(listener, "activity", {"detail": f"Using {model} on {provider_place(cfg)}."})
        meta["model_id"] = model
        meta["engine"] = "agent"
        meta["provider"] = cfg.provider
        _save_meta(meta)
        _run_agent_request(
            meta, folder, candidate, engine_cwd, text, inspection, listener, cancel, ledger, files=files,
            chat=agent_chat or hosted_tool_chat(
                cfg, cancel=cancel, on_wait=lambda line: _emit(listener, "activity", {"detail": line}),
            ),
            context_chars=context_chars_for(cfg),
            fresh=not continue_from,
            start_preview_after=start_preview_after,
        )
    else:
        cfg = load_machine_config()
        if fake_complete is None:
            if is_hosted(cfg):
                _emit(listener, "activity", {"detail": f"Using {model} on {provider_place(cfg)}."})
            else:
                _emit(listener, "model_starting", {})
            ensure_model_server()
            try:
                assert_identity(model)
            except ModelIdentityError as exc:
                raise GeneralError(exc.detail, code=exc.code) from exc
        meta["model_id"] = model
        meta["engine"] = "local"
        meta["provider"] = cfg.provider
        (Path(meta["baseline"]).parent / "meta.json").write_text(
            json.dumps(meta, indent=2) + "\n", encoding="utf-8",
        )
        from local_coder.general.chat_log import conversation_excerpt

        conversation = conversation_excerpt(folder)
        generate = _bound_complete(fake_complete or local_complete, ledger, cancel)
        if continue_from:
            _publish_candidate(engine_cwd, candidate)
            if not cancel.is_set():
                _verify_and_repair(
                    meta, candidate, engine_cwd, text, inspection, listener, cancel, ledger,
                    complete=generate, conversation=conversation,
                    start_preview_after=start_preview_after, allow_repair=True,
                )
        else:
            written, raw, problems, _outcome = _apply_direct(
                engine_cwd, text, inspection, meta, listener, complete=generate,
                conversation=conversation, cancel=cancel,
            )
            truncated = any(item.startswith("truncated") for item in problems)
            if not written and not cancel.is_set() and ledger.can_generate() and not truncated:
                reason = parse_retry_message(problems) if problems else None
                written, raw, problems, _outcome = _apply_direct(
                    engine_cwd, text, inspection, meta, listener,
                    complete=generate, previous=raw, conversation=conversation,
                    retry_reason=reason, cancel=cancel,
                )
                truncated = any(item.startswith("truncated") for item in problems)
            if not written:
                if cancel.is_set():
                    meta["model_commentary"] = "Stopped before files were applied."
                    meta["stopped_incomplete"] = True
                elif truncated:
                    meta["model_commentary"] = (
                        "The model reply was cut off at the output limit and was not applied. "
                        "Prefer a smaller focused edit. The original project is unchanged."
                    )
                    meta["stopped_incomplete"] = True
                    meta["truncated"] = True
                elif problems:
                    meta["model_commentary"] = (
                        "The model wrote files the preview cannot compile, so they were not applied. "
                        + problems[0]
                    )
                else:
                    meta["model_commentary"] = (
                        "The model was asked twice for files and did not return any."
                    )
                _save_meta(meta)
            idle = _publish_candidate(engine_cwd, candidate, meta)  # idle: nothing of its own to check or preview
            if written and not idle and not cancel.is_set():
                _verify_and_repair(
                    meta, candidate, engine_cwd, text, inspection, listener, cancel, ledger,
                    complete=generate, conversation=conversation,
                    start_preview_after=start_preview_after, allow_repair=True,
                )
            elif start_preview_after and not idle:
                _maybe_attach_preview(meta, candidate, listener, start_preview_after=start_preview_after)
    stopped = cancel.is_set()
    if stopped:
        meta["stop_reason"] = "cancelled"
        meta["stopped_incomplete"] = True
        meta["model_commentary"] = stopped_text(_has_file_changes(Path(meta["baseline"]), candidate))
    meta["generation_ledger"] = ledger.snapshot()
    _save_meta(meta)
    _close_what_was_undone(meta, cancel)
    review = review_payload(meta["project_id"], request_id)
    from local_coder.general.chat_log import append_turn, load_chat

    append_turn(folder, "user", attached.turn_text(text, files))
    note = str(review.get("model_commentary") or review.get("summary") or "").strip()
    if note:
        append_turn(folder, "assistant", note)
    review["turns"] = load_chat(folder)["turns"]
    # A Stop is not a finished attempt: say "Stopped" and let the app show what was (not) written.
    _emit(listener, "stopped" if stopped else "done", {"request_id": request_id})
    return review


def _agent_capable() -> bool:
    from local_coder.agent.runner import agent_capable

    return agent_capable(load_machine_config())


def _touches_web(files: Iterable[str]) -> bool:
    """True when a change touched the web app: its sources, its page, or its package and build config."""
    for rel in files:
        path = Path(rel)
        if path.parts and path.parts[0] in _WEB_FOLDERS:
            return True
        if path.suffix.lower() in _WEB_SUFFIXES or path.name == "package.json" or path.name.startswith("tsconfig"):
            return True
    return False


def _changed_beyond_starter(meta: dict[str, Any], candidate: Path) -> list[str]:
    """What the change touched, leaving out files that are only the blank starter.

    A request on an empty folder gets the starter in its working copy (and so does one built on it); those files
    on their own are not a change the web checks should judge.
    """
    tree = index_tree(candidate)
    starter = index_tree(starter_root()).files
    return sorted(
        rel for rel in compute_delta(_frozen_baseline(Path(meta["baseline"])), tree).touched()
        if not (rel in starter and rel in tree.files and tree.files[rel].sha256 == starter[rel].sha256)
    )


def _skip_web_checks(meta: dict[str, Any], candidate: Path) -> bool:
    """True when the change has files of its own and none of them is a web file (an empty change is not one)."""
    changed = _changed_beyond_starter(meta, candidate)
    return bool(changed) and not _touches_web(changed)


def _is_vite_app(root: Path) -> bool:
    """Nicoder's own checks (source scan, build, preview) are built for Vite web apps."""
    return (
        (root / "package.json").is_file()
        and (root / "src").is_dir()
        and any((root / name).is_file() for name in _VITE_CONFIGS)
    )


def _counted_chat(chat: AgentChat, ledger: _GenerationLedger) -> AgentChat:
    """Count each agent model call against the request budget."""

    def counted(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        ledger.count += 1
        started = time.perf_counter()
        try:
            return chat(messages, tools)
        finally:
            ledger.note_generation(time.perf_counter() - started)

    return counted


def _agent_steps(ledger: _GenerationLedger) -> int:
    return max(1, min(AGENT_MAX_STEPS, ledger.max_generations - ledger.count))


def _keep_going(
    session: Any,
    run: Any,
    ledger: _GenerationLedger,
    workdir: Path,
    window: Any,
    listener: EventListener | None,
    cancel: threading.Event,
) -> Any:
    """Carry on, half an hour at a time, while the run changes files, instead of asking for "continue".

    `window` is the working copy's index when this stretch began. A stretch that changed nothing ends the run with
    the agent's own account; so do two hours in all, AGENT_KEEP_GOING_MAX_USD spent, or Stop.
    """
    while run.status in ("step_limit", "time_limit") and not cancel.is_set() and not ledger.fixed:
        left = AGENT_MAX_WALL_S - ledger.elapsed_s()
        spent = float(getattr(session, "cost_usd", None) or 0.0)
        if left < 120 or spent >= AGENT_KEEP_GOING_MAX_USD:
            break
        now = index_tree(workdir)
        if not compute_delta(window, now).touched():
            break
        window = now
        ledger.extend(max(0, min(AGENT_MORE_S, int(left)) - int(ledger.remaining_s())), AGENT_MAX_STEPS)
        minutes = round(ledger.elapsed_s() / 60)
        cost = f", ${spent:.2f}" if spent else ""
        _emit(listener, "activity",
              {"detail": f"Still working ({minutes} minutes so far{cost}): carrying on by itself."})
        run = session.ask(_KEEP_GOING, max_steps=_agent_steps(ledger), deadline=time.monotonic() + ledger.remaining_s())
    return run


def _check_feedback(meta: dict[str, Any]) -> str:
    """Nicoder's latest failed check, phrased for the agent's next turn."""
    checks = meta.get("checks") or []
    errors = [str(row) for row in (checks[-1].get("errors") or [])] if checks else []
    health = meta.get("preview_health") if isinstance(meta.get("preview_health"), dict) else {}
    detail = "\n".join(errors[:40]) or str((health or {}).get("detail") or "the check failed without details")
    return (
        "Nicoder checked the working copy (source check, build and preview) and it failed:\n"
        f"{detail[:6000]}\n"
        "Fix these problems in the working copy, run the build again, then reply."
    )


def _run_agent_request(
    meta: dict[str, Any],
    folder: Path,
    candidate: Path,
    engine_cwd: Path,
    text: str,
    inspection: dict[str, Any],
    listener: EventListener | None,
    cancel: threading.Event,
    ledger: _GenerationLedger,
    *,
    chat: AgentChat,
    context_chars: int,
    fresh: bool,
    start_preview_after: bool,
    files: list[Any] | None = None,
) -> None:
    """Nicoder's own agent edits the working copy; Nicoder checks what it wrote. `files` are the attachments."""
    from local_coder.agent.runner import build_session
    from local_coder.general.chat_log import recent_messages

    request_root = Path(meta["baseline"]).parent
    baseline = Path(meta["baseline"])
    if fresh:
        # Start in the project as this request is measured from it, whatever the workspace left in the copy: the
        # result this request is built on (copied, never linked: the agent writes into this copy and that
        # result's candidate is evidence), else the folder as it is now, with the blank starter laid over it when
        # the folder was empty (the baseline is empty then, and syncing from it alone would delete the starter the
        # agent is meant to edit). Never skipped: the workspace has just rewritten the copy for Nicoder's
        # preview (SWC), and that must not reach the review or Keep. node_modules in the live copy stay.
        sync_source_tree(_agent_start_tree(meta, baseline), engine_cwd)
        if _lays_starter(meta):
            lay_starter(engine_cwd)
    session = build_session(
        project=folder,
        workdir=engine_cwd,
        run_tmp=request_root / "agent-tmp",
        chat=_counted_chat(chat, ledger),
        context_chars=context_chars,
        history=recent_messages(folder, limit=10, max_chars=1500),
        cancel=cancel,
        on_step=lambda step: _emit(listener, "activity", step),
        use_helper=is_hosted(load_machine_config()),
        mac_access=load_machine_config().mac_access,
    )
    from local_coder import attachments as attached

    cfg = load_machine_config()
    shows = bool(files) and attached.sees_images(cfg.model_alias, cfg.provider)
    asked = text.strip() or "Use the attached files."
    if files:
        asked = f"{asked}\n\n{attached.note(files, shown=shows)}"
    window = index_tree(engine_cwd)
    run = session.ask(asked, max_steps=_agent_steps(ledger), deadline=time.monotonic() + ledger.remaining_s(),
                      look_first=True, images=attached.image_urls(files) if shows and files else None)
    run = _keep_going(session, run, ledger, engine_cwd, window, listener, cancel)
    web_app = _is_vite_app(engine_cwd)
    rounds = 0
    try:
        while True:
            _publish_candidate(engine_cwd, candidate, meta)  # idle: no files, so the break below skips the checks
            meta["model_commentary"] = run.answer
            if cancel.is_set() or run.status == "stopped":
                meta["model_commentary"] = stopped_text(_has_file_changes(baseline, candidate))
                _stop(meta, "cancelled")
                break
            if not _has_file_changes(baseline, candidate):
                break
            if run.status in ("step_limit", "time_limit"):
                # Unfinished work is not judged as finished: no checks, the agent's own account of what it did, and
                # one plain line on how to go on. The checks' "preview does not run" used to replace all of it.
                meta["model_commentary"] = unfinished_text(run.answer, run.status)
                meta["verification"] = {"local_checks": "not_run",
                                        "detail": "The work stopped before it was finished, so the checks did not run."}
                _stop(meta, run.status)
                break
            if not web_app or _skip_web_checks(meta, candidate):
                meta["verification"] = {
                    "local_checks": "not_run",
                    "detail": (_NO_WEB_FILES if web_app else "Nicoder's own checks cover Vite web apps.")
                    + " The agent ran the project's commands.",
                    "agent_commands": session.toolbox.commands[-20:],
                }
                break
            for key in ("stopped_incomplete", "stop_reason", "preview_health"):
                meta.pop(key, None)
            _verify_and_repair(
                meta, candidate, engine_cwd, text, inspection, listener, cancel, ledger,
                complete=None, conversation="", start_preview_after=start_preview_after, allow_repair=False,
            )
            if meta.get("stop_reason") == "checks_passed" or cancel.is_set():
                break
            if rounds >= AGENT_REPAIR_ROUNDS or run.status != "answered" or not ledger.can_generate():
                break
            rounds += 1
            _emit(listener, "activity", {"detail": "Sending Nicoder's check results back to the model."})
            window = index_tree(engine_cwd)
            run = session.ask(
                _check_feedback(meta), max_steps=_agent_steps(ledger), deadline=time.monotonic() + ledger.remaining_s(),
            )
            run = _keep_going(session, run, ledger, engine_cwd, window, listener, cancel)
    finally:
        meta["agent"] = {
            "status": run.status,
            "steps": run.steps,
            "tool_calls": run.tool_calls,
            "repair_rounds": rounds,
            "read": session.toolbox.read_paths[:100],
            "changed": session.toolbox.changed_paths,
            "commands": session.toolbox.commands[:50],
            "transcript": "agent_transcript.json",
            "cost_usd": session.cost_usd,
        }
        session.save(request_root / "agent_transcript.json", status=run.status)
        shutil.rmtree(request_root / "agent-tmp", ignore_errors=True)
        _save_meta(meta)


def _lays_starter(meta: dict[str, Any]) -> bool:
    """True for a request that started from an empty folder: its working copy began as the blank starter.

    Not for one built on a waiting result (its copy already is that result, starter included) and not for a
    continuation, which brings its own copy.
    """
    return bool(meta.get("starter_used")) and not meta.get(BUILT_ON)


def _agent_start_tree(meta: dict[str, Any], baseline: Path) -> Path:
    """The tree the agent's working copy starts from: the candidate of the waiting result this request is built on,
    else the baseline (a request on an empty folder then gets the starter laid over it, `_lays_starter`). A missing
    candidate stops the run: syncing from nothing would empty the working copy."""
    older = meta.get(BUILT_ON)
    if not older:
        return baseline
    candidate = request_dir(str(meta["project_id"]), str(older)) / "candidate"
    if not candidate.is_dir():
        raise RuntimeError(f"the result this request is built on is gone: {candidate}")
    return candidate


def _bound_complete(
    generate: Callable[[str], str | CompletionResult],
    ledger: _GenerationLedger,
    cancel: threading.Event,
) -> Callable[[str], str | CompletionResult]:
    """Count each model call against the request budget."""

    def wrapped(prompt: str) -> str | CompletionResult:
        if cancel.is_set():
            raise RuntimeError("cancelled")
        if not ledger.can_generate():
            raise BudgetExhausted(ledger.stop_reason() or "generation budget exhausted")
        ledger.count += 1
        started = time.perf_counter()
        try:
            return generate(prompt)
        except PromptTooLarge:
            ledger.count -= 1
            raise
        finally:
            ledger.note_generation(time.perf_counter() - started)

    return wrapped


_STOP_TEXT = {
    "same_diagnostic": "Stopped: the same diagnostic survived two applied repairs.",
    "no_progress": "Stopped: two model replies in a row made no progress.",
    "max_repairs": "Stopped after the repair limit.",
    "generation_limit": "Stopped at the generation limit.",
    "wall_budget": "Stopped: not enough time left for another model call and check.",
}


def _verify_and_repair(
    meta: dict[str, Any],
    candidate: Path,
    engine_cwd: Path,
    text: str,
    inspection: dict[str, Any],
    listener: EventListener | None,
    cancel: threading.Event,
    ledger: _GenerationLedger,
    *,
    complete: Callable[[str], str | CompletionResult] | None,
    conversation: str,
    start_preview_after: bool,
    allow_repair: bool,
) -> None:
    """Check the candidate and, if needed, ask the model to fix it in this request."""
    if _skip_web_checks(meta, candidate):
        # Nothing the web checks look at changed: no check, no repair round, no "empty page" for a Python file.
        meta["verification"] = {"local_checks": "not_run", "detail": _NO_WEB_FILES}
        _save_meta(meta)
        return
    repairs = 0
    same = 0
    stalled = 0
    last_keys: frozenset[str] | None = None
    last_outcome: ReplyOutcome | None = None
    last_raw = ""
    views: dict[str, FileView] = {}
    previous_repair: RepairState | None = None
    repair: RepairState | None = None
    verification: dict[str, Any] = {}
    needs_check = True
    while True:
        if cancel.is_set():
            _stop(meta, "cancelled")
            return
        if needs_check or repair is None:
            check_started = time.perf_counter()
            verification = _record_verification(meta, candidate, listener, start_preview_after)
            check_s = round(time.perf_counter() - check_started, 3)
            ledger.note_check(check_s)
            meta.setdefault("timings", []).append({"check_s": check_s})
            _record_check(meta, verification, check_s)
            if verification.get("ok"):
                meta.pop("repair_state", None)
                meta["stop_reason"] = "checks_passed"
                _save_meta(meta)
                return
            repair = build_repair_state(text, verification, candidate, previous=previous_repair)
            previous_repair = repair
            write_repair_state(Path(meta["baseline"]).parent, repair)
            keys = error_keys(repair)
            if last_outcome is not None and last_outcome.kind == "applied":
                same = same + 1 if keys == last_keys else 0
            last_keys = keys
            meta["repair_state"] = {
                "check": repair.check,
                "fingerprint": repair.fingerprint(),
                "error_count": len(keys),
                "hits": [{"rel": hit.rel, "line": hit.line} for hit in repair.hits],
                "active": [
                    {"rel": hit.rel, "line": hit.line, "code": hit.code, "message": hit.message[:200]}
                    for hit in repair.active
                ],
                "remaining_count": len(diagnostic_lines(repair.diagnostic)),
                "candidate_id": repair.candidate_id,
            }
            needs_check = False
        if not allow_repair or complete is None:
            _stop(meta, "not_repaired")
            return
        reason = ""
        if same >= 2:
            reason = "same_diagnostic"
        elif stalled >= 2:
            reason = "no_progress"
        elif repairs >= MAX_CHECK_REPAIRS:
            reason = "max_repairs"
        elif not ledger.can_generate():
            reason = ledger.stop_reason() or "generation_limit"
        if reason:
            verification["stopped_incomplete"] = True
            meta["verification"] = verification
            write_verification(Path(meta["baseline"]).parent, verification)
            _stop(meta, reason)
            _emit(listener, "budget", {"detail": f"{_STOP_TEXT[reason]} The original project is unchanged."})
            return
        _emit(listener, "activity", {"detail": "Sending the check error back to the model."})
        written, last_raw, _problems, outcome = _apply_direct(
            engine_cwd, text, inspection, meta, listener, complete=complete,
            conversation=conversation, previous=last_raw or None,
            repair=repair, cancel=cancel, views=views, previous_outcome=last_outcome,
        )
        last_outcome = outcome
        if cancel.is_set() or outcome.kind == "cancelled":
            _stop(meta, "cancelled")
            return
        if outcome.kind == "applied" and written:
            invalidate_views(views, written)
            if _publish_candidate(engine_cwd, candidate, meta):
                return  # the repair put the copy back exactly as the result this was built on: nothing left to check
            repairs += 1
            stalled = 0
            needs_check = True
            continue
        if outcome.kind == "budget":
            reason = ledger.stop_reason() or "generation_limit"
            _stop(meta, reason)
            _emit(listener, "budget", {"detail": f"{_STOP_TEXT[reason]} The original project is unchanged."})
            return
        if outcome.kind != "read":
            stalled += 1


def _stop(meta: dict[str, Any], reason: str) -> None:
    meta["stopped_incomplete"] = True
    meta["stop_reason"] = reason
    _save_meta(meta)


def _record_check(meta: dict[str, Any], verification: dict[str, Any], check_s: float) -> None:
    """Keep every check, not only the last one, with the preview it looked at."""
    from local_coder.general.preview import read_preview

    preview = read_preview() or {}
    meta.setdefault("checks", []).append({
        "at_s": round(time.time() - float(meta.get("created_ts") or time.time()), 2),
        "check_s": check_s,
        "ok": verification.get("ok"),
        "build": verification.get("build"),
        "preview": verification.get("preview"),
        "page_mounted": verification.get("page_mounted"),
        "preview_url": preview.get("url"),
        "preview_dir": preview.get("dir"),
        "preview_pid": preview.get("pid"),
        "errors": diagnostic_lines(str(verification.get("detail") or ""))[:40],
    })
    _save_meta(meta)


def _record_verification(
    meta: dict[str, Any],
    candidate: Path,
    listener: EventListener | None,
    start_preview_after: bool,
) -> dict[str, Any]:
    """Run source/build/preview checks and persist evidence."""
    _emit(listener, "check", {})
    if start_preview_after:
        _ensure_packages(meta, candidate)
    checks = check_candidate(candidate)
    files = sorted(compute_delta(_frozen_baseline(Path(meta["baseline"])), index_tree(candidate)).touched())
    preview_status = "not_run"
    page_mounted = False
    health: dict[str, Any] | None = None
    needs_preview = bool(start_preview_after and (candidate / "package.json").exists() and files)
    if not checks["source_ok"]:
        health = {"ok": False, "code": "source_check", "detail": checks.get("detail") or "source check failed"}
        preview_status = "failed"
        meta["preview_health"] = health
        meta["model_claim"] = meta.get("model_commentary")
        meta["model_commentary"] = _preview_failed_summary(str(health["detail"]), files or ["the candidate"])
    elif checks.get("empty_page"):
        health = {"ok": False, "code": "empty_page", "detail": checks["empty_page"]}
        preview_status = "failed"
        meta["preview_health"] = health
        meta["model_claim"] = meta.get("model_commentary")
        meta["model_commentary"] = _preview_failed_summary(str(checks["empty_page"]), files or ["the candidate"])
    elif needs_preview:
        _maybe_attach_preview(meta, candidate, listener, start_preview_after=True)
        stored = meta.get("preview_health") if isinstance(meta.get("preview_health"), dict) else None
        health = stored
        empty = empty_app_reason(candidate)
        if stored and stored.get("ok") and empty:
            health = {"ok": False, "code": "empty_page", "detail": empty}
            meta["preview_health"] = health
            meta["model_claim"] = meta.get("model_commentary")
            meta["model_commentary"] = _preview_failed_summary(empty, files or ["the candidate"])
            stored = health
        if stored and stored.get("ok"):
            preview_status = "ok"
            page_mounted = True
        elif stored:
            preview_status = "failed"
            health = stored
        if (candidate / "node_modules").is_dir() and not (checks.get("build") or {}).get("ran"):
            checks["build"] = run_project_build(candidate)
    if checks.get("build", {}).get("ran") and not checks.get("build", {}).get("ok"):
        if health is None or health.get("ok"):
            health = {"ok": False, "code": "build_failed", "detail": checks["build"].get("detail")}
            preview_status = "failed"
            meta["preview_health"] = health
            meta["model_claim"] = meta.get("model_commentary")
            meta["model_commentary"] = _preview_failed_summary(str(health["detail"]), files or ["the candidate"])
    build_status = "not_run"
    if checks.get("build", {}).get("ran"):
        build_status = "pass" if checks["build"].get("ok") else "fail"
    ok = bool(
        checks["source_ok"]
        and not checks.get("empty_page")
        and (not needs_preview or page_mounted)
        and (build_status != "fail")
    )
    verification = {
        "ok": ok,
        "files_written": bool(files),
        "build": build_status,
        "typecheck": "pass" if checks["source_ok"] else "fail",
        "tests": "not_run",
        "browser": "not_run",
        "preview": preview_status,
        "page_mounted": page_mounted,
        "behavior_verified": False,
        "stopped_incomplete": False,
        "detail": (health or {}).get("detail") or checks.get("detail") or "",
        "source_problems": checks.get("source_problems") or [],
        "build_detail": checks.get("build"),
        "preview_health": health,
    }
    meta["verification"] = verification
    _save_meta(meta)
    write_verification(Path(meta["baseline"]).parent, verification)
    return verification


def _ensure_packages(meta: dict[str, Any], candidate: Path) -> None:
    """Give a web candidate its packages before the checks, so the project's own build can judge it.

    Without them the build was skipped ("node_modules is not installed yet"), only the quick scan judged the code,
    and its false alarms kept the preview from ever starting (Nico's French app, 2026-10-25). Packages come the way
    the preview gets them: a clone from another working copy, else npm install. Any failure leaves the build
    "not run", as before.
    """
    if not (candidate / "package.json").is_file() or (candidate / "node_modules").is_dir():
        return
    from local_coder.general import preview as preview_module

    npm = preview_module._which("npm")
    if npm is None:
        return
    log = data_root() / "logs" / f"preview-{meta['project_id']}.log"
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        preview_module._provide_packages(npm, candidate, str(meta["project_id"]), log)
    except Exception:  # noqa: BLE001 - packages are a head start for the checks, never a reason to fail them
        pass


def _result_it_was_built_on(meta: dict[str, Any]) -> Path | None:
    """The candidate folder of the waiting result this request is built on, or None.

    None for a continuation, a link that points at nothing, a result that was decided since, a record that
    cannot be read and a candidate that is gone: the callers then work from the request's own baseline.
    """
    older = meta.get(BUILT_ON)
    if not older or meta.get("continued_from"):
        return None
    folder = project_dir(str(meta["project_id"])) / "requests" / str(older)
    try:
        older_meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if request_state(older_meta) != WAITING or not (folder / "candidate").is_dir():
        return None
    return folder / "candidate"


def _idle_baseline(engine_cwd: Path, meta: dict[str, Any]) -> Path | None:
    """The request's baseline when its working copy is exactly where the request started, else None.

    Where it started is the result it was built on, or, for a request on an empty folder, the blank starter. A copy
    that is still exactly that is no result of its own. Decided from the two trees, never from the model's words or
    `meta["agent"]["status"]`. None too when the baseline is not all there: `baseline/` must hold exactly the files its
    `baseline.json` lists, or an empty copy of it would list every file as deleted.
    """
    result = _result_it_was_built_on(meta)
    if result is None:
        return _baseline_at_the_starter(engine_cwd, meta)
    try:
        baseline = Path(str(meta["baseline"]))
        if _tree_hashes(engine_cwd) != _tree_hashes(result):
            return None
        whole = _identity(index_tree(baseline)) == _identity(read_index(baseline.parent / "baseline.json"))
    except (KeyError, OSError, ValueError):
        return None
    return baseline if whole else None


def _baseline_at_the_starter(engine_cwd: Path, meta: dict[str, Any]) -> Path | None:
    """The baseline of a request on an empty folder whose working copy is still exactly the blank starter, else None.

    Offering Keep for a page that says "New app" would be a fake result, and the hosted agent would be sent back to
    repair it with a second paid model call. Same rule as `_idle_baseline`: the two trees are read, never the model's
    words.
    """
    if not _lays_starter(meta):
        return None
    try:
        baseline = Path(str(meta["baseline"]))
        whole = _identity(index_tree(baseline)) == _identity(read_index(baseline.parent / "baseline.json"))
        at_the_starter = _tree_hashes(engine_cwd) == _tree_hashes(starter_root())
    except (KeyError, OSError, ValueError):
        return None
    return baseline if whole and at_the_starter else None


def _forget_checks(meta: dict[str, Any]) -> None:
    """Drop the check results of a request that has no result of its own: they describe a state it no longer has."""
    stale = [key for key in ("verification", "preview_health") if key in meta]
    for key in stale:
        del meta[key]
    if stale:
        _save_meta(meta)


def _publish_candidate(engine_cwd: Path, candidate: Path, meta: dict[str, Any] | None = None) -> bool:
    """Copy live source onto the review candidate without wiping node_modules; True when the request is idle.

    A request built on a result that still waits (`meta` given, not a continuation) whose working copy is exactly
    that result has no result of its own: it publishes its baseline instead, so its review lists no files, offers
    neither Keep nor Discard, holds the older request back no longer and runs no check (the callers skip them).
    So has a request on an empty folder whose working copy is still exactly the blank starter. Its record loses the
    check results of earlier states of the copy. The History word stays: `error`, `stopped` or `review` are what
    happened, not what was changed.
    """
    if engine_cwd.resolve() == candidate.resolve():
        return False
    baseline = _idle_baseline(engine_cwd, meta) if meta is not None else None
    source = baseline or engine_cwd
    if candidate.exists() and (candidate / "node_modules").is_dir():
        sync_source_tree(source, candidate)
    else:
        copy_snapshot(source, candidate)
    if baseline is None or meta is None:
        return False
    _forget_checks(meta)
    return True


def _title_line(text: str) -> str:
    """The first non-empty line of a request, for lists."""
    line = next((row.strip() for row in text.splitlines() if row.strip()), "")
    return line[:160]


def _title_from_transcript(request_root: Path) -> str:
    """A title for requests saved before titles were kept: the user message that started the agent."""
    try:
        data = json.loads((request_root / "agent_transcript.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    messages = data.get("messages") if isinstance(data, dict) else None
    if not isinstance(messages, list):
        return ""
    request = ""
    for message in messages:
        if not isinstance(message, dict):
            continue
        if message.get("role") == "assistant" and message.get("tool_calls"):
            break
        if message.get("role") == "user":
            request = str(message.get("content") or "")
    return _title_line(request)


def _save_meta(meta: dict[str, Any]) -> None:
    (Path(meta["baseline"]).parent / "meta.json").write_text(
        json.dumps(meta, indent=2) + "\n", encoding="utf-8",
    )


def _write_last_reply(request_root: Path, raw: str) -> None:
    """Keep the latest model reply on disk, including truncated output."""
    (request_root / "last_reply.txt").write_text(raw or "", encoding="utf-8")


def _apply_direct(
    engine_cwd: Path,
    text: str,
    inspection: dict[str, Any],
    meta: dict[str, Any],
    listener: EventListener | None,
    *,
    complete: Callable[[str], str | CompletionResult] | None = None,
    previous: str | None = None,
    conversation: str = "",
    retry_reason: str | None = None,
    repair: RepairState | None = None,
    cancel: threading.Event | None = None,
    views: dict[str, FileView] | None = None,
    previous_outcome: ReplyOutcome | None = None,
) -> tuple[list[str], str, list[str], ReplyOutcome]:
    """Write model file bodies onto the working copy and record what happened to each reply."""
    _emit(listener, "activity", {"detail": "Asking the model to write the files now."})
    apply_started = time.perf_counter()
    request_root = Path(meta["baseline"]).parent
    outcomes: list[ReplyOutcome] = []
    turns: list[int] = []

    def on_event(kind: str, detail: str) -> None:
        if kind == "read":
            _emit(listener, "activity", {"detail": f"Reading {detail}."})
        elif kind == "edit":
            _emit(listener, "activity", {"detail": f"Edited {detail}."})
        elif kind == "completion":
            meta.setdefault("completions", []).append(detail)
        elif kind == "prompt":
            turns.append(_write_turn(request_root, meta, "prompt", detail, advance=True))
        elif kind == "reply":
            _write_turn(request_root, meta, "reply", detail, advance=False)

    try:
        written, raw, problems = complete_files(
            engine_cwd, text, inspection, complete=complete, previous=previous,
            conversation=conversation, retry_reason=retry_reason, repair=repair,
            on_event=on_event, cancel=cancel, outcomes=outcomes, views=views,
            previous_outcome=previous_outcome,
        )
    except (RuntimeError, OSError) as exc:
        failed = ReplyOutcome("error", problems=[str(exc)])
        _record_replies(meta, [failed], turns)
        _save_meta(meta)
        _emit(listener, "activity", {"detail": f"The model call failed: {exc}"})
        return [], "", [str(exc)], failed
    _write_last_reply(request_root, raw)
    _record_replies(meta, outcomes, turns)
    meta.setdefault("timings", []).append({
        "apply_s": round(time.perf_counter() - apply_started, 3),
        "written": written,
    })
    outcome = outcomes[-1] if outcomes else ReplyOutcome("no_action")
    if outcome.kind == "applied" and written:
        meta["model_commentary"] = reply_prose(raw) or fallback_explanation(written)
        _save_meta(meta)
        _emit(listener, "activity", {"detail": f"Wrote {written[0]}."})
        return written, raw, [], outcome
    _save_meta(meta)
    _emit(listener, "activity", {"detail": _OUTCOME_TEXT.get(outcome.kind, "The model reply was not applied.")})
    return [], raw, problems, outcome


_OUTCOME_TEXT = {
    "truncated": "The model reply was cut off at the output limit and was not applied.",
    "rejected": "The model's change did not apply to the current files, so nothing changed.",
    "repeat_read": "The model asked for files already accounted for in this request.",
    "read": "Read the requested files for the model.",
    "no_action": "The model replied without file blocks.",
    "budget": "No generation budget left for another model call.",
    "cancelled": "Stopped before files were applied.",
    "error": "The model call failed.",
}


def _write_turn(request_root: Path, meta: dict[str, Any], kind: str, text: str, *, advance: bool) -> int:
    """Store each prompt and raw reply of this request under turns/, numbered by model call."""
    if advance:
        meta["turn_seq"] = int(meta.get("turn_seq") or 0) + 1
    seq = int(meta.get("turn_seq") or 0)
    folder = request_root / "turns"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{seq:02d}-{kind}.txt").write_text(text or "", encoding="utf-8")
    return seq


def _record_replies(meta: dict[str, Any], outcomes: list[ReplyOutcome], turns: list[int]) -> None:
    pending = list(turns)
    rows = meta.setdefault("replies", [])
    for outcome in outcomes:
        row = asdict(outcome)
        row["turn"] = pending.pop(0) if outcome.completion and pending else None
        rows.append(row)


def _preview_failed_summary(detail: str, files: list[str]) -> str:
    excerpt = " ".join((detail or "").split())[:400].rstrip()
    if excerpt:
        excerpt = excerpt[0].upper() + excerpt[1:]
        if not excerpt.endswith((".", "!", "?")):
            excerpt += "."
    count = len(files)
    noun = "file" if count == 1 else "files"
    return (
        f"I wrote {count} {noun}, but the app does not show it yet. {excerpt} "
        "Your project is unchanged: keep these files or discard them."
    ).replace("  ", " ")


def unfinished_text(answer: str, status: str) -> str:
    """The agent's own account of unfinished work, then how to go on, in plain words."""
    why = "ran out of steps" if status == "step_limit" else "ran out of time"
    tail = f"I {why} before finishing. Say \"continue\" and I'll pick up where I left off."
    account = (answer or "").strip()
    return f"{account}\n\n{tail}" if account else tail


def _maybe_attach_preview(
    meta: dict[str, Any],
    candidate: Path,
    listener: EventListener | None,
    *,
    start_preview_after: bool,
) -> None:
    """Start preview after apply, then record an honest compile check."""
    if not start_preview_after or not (candidate / "package.json").exists():
        return
    if not _has_file_changes(Path(meta["baseline"]), candidate):
        return
    _emit(listener, "preview", {})
    preview = start_preview(candidate, str(meta["project_id"]))
    url = str(preview.get("url") or "").strip()
    if preview.get("ok") and url:
        health = check_preview_health(url, candidate)
    else:
        health = {
            "ok": False,
            "code": preview.get("code") or "preview_failed",
            "detail": preview.get("detail") or "The preview did not start.",
        }
    if preview.get("ok") and not health.get("ok"):
        preview = {
            **preview,
            "ok": False,
            "code": health.get("code") or "vite_overlay",
            "detail": health.get("detail") or "The preview does not run.",
        }
        if preview.get("pid"):
            write_preview_record(preview)
        _emit(listener, "activity", {
            "detail": "The preview does not run. Files were written, but this is not a finished UI.",
        })
    meta["preview_health"] = {
        "ok": bool(health.get("ok")),
        "code": health.get("code"),
        "detail": health.get("detail"),
    }
    if not health.get("ok"):
        files = sorted(compute_delta(_frozen_baseline(Path(meta["baseline"])), index_tree(candidate)).touched())
        meta["model_claim"] = meta.get("model_commentary")
        meta["model_commentary"] = _preview_failed_summary(str(health.get("detail") or ""), files or ["the candidate"])
    _save_meta(meta)


def _frozen_baseline(before: Path) -> TreeIndex:
    frozen = before.parent / "baseline.json"
    if frozen.is_file():
        return read_index(frozen)
    return index_tree(before)


def _has_file_changes(before: Path, after: Path) -> bool:
    """True when the working copy differs from the request baseline."""
    if not after.is_dir():
        return False
    if not before.is_dir() and not (before.parent / "baseline.json").is_file():
        return False
    return bool(compute_delta(_frozen_baseline(before), index_tree(after)).touched())


DISCARDED_SUMMARY = "Discarded. These changes were not added to your project."
DISCARDED_KEEP = "This request was discarded, so there is nothing to keep."
ALREADY_DISCARDED = "Already discarded."
KEPT_SUMMARY = "These changes are in your project."
KEPT_WITH_SUMMARY = "These changes went in with a later request you kept."
ALREADY_KEPT = "These changes are already in your project."
ALREADY_KEPT_DISCARD = "These changes are already in your project, so they cannot be discarded."
NOTHING_TO_KEEP = "This request changed nothing, so there is nothing to keep."
NEWER_FIRST = "A newer request in this project builds on this one, so Keep or Discard the newer one first."
NEWER_RUNNING = (
    "A newer request in this project builds on this one and is still running, so let it finish or stop it first."
)
STOPPED_NOTHING = "Stopped. Nothing was changed."
STOPPED_WITH_FILES = "Stopped. Review what changed so far, or discard it."


def _closed_words(meta: dict[str, Any], otherwise: str) -> str:
    """What the card, Keep and Discard say of a closed request: `otherwise`, or that a later Keep took files back."""
    dropped = dropped_files(meta)
    return replaced_sentence(dropped) if dropped else otherwise


def stopped_text(has_files: bool) -> str:
    """What a Stop says: whether anything was written decides the second sentence."""
    return STOPPED_WITH_FILES if has_files else STOPPED_NOTHING


def _discarded_payload(meta: dict[str, Any], project_id: str, request_id: str) -> dict[str, Any]:
    """A discarded request is closed: nothing to keep or discard, no files and no diff. Its evidence stays on disk."""
    engine = str(meta.get("engine") or "local")
    agent = meta.get("agent")
    return {
        "kind": "code",
        "engine": engine,
        "request_id": request_id,
        "episode_id": request_id,
        "preview": {},
        "project_id": project_id,
        "repo_path": meta["user_path"],
        "summary": UNDONE_SENTENCE if was_undone(meta) else DISCARDED_SUMMARY,
        "diff": "",
        "outcome": DISCARDED,
        "facts": {
            "files": [],
            "delta": Delta(added=[], modified=[], deleted=[], renamed=[]).as_dict(),
            "complete": False,
            "engine": engine,
            "model_id": meta.get("model_id"),
            "provider": meta.get("provider") or "local",
            "pin": meta.get("pin") or pin_record(),
            "outcome": DISCARDED,
        },
        "can_keep": False,
        "can_discard": False,
        "verification": {
            "build": "not_run",
            "typecheck": "not_run",
            "tests": "not_run",
            "browser": "not_run",
            "preview": "not_run",
            "page_mounted": False,
            "behavior_verified": False,
            "stopped_incomplete": False,
            "files_written": False,
        },
        "model_commentary": None,
        "accept_requires_confirmation": True,
        "cost_usd": agent.get("cost_usd") if isinstance(agent, dict) else None,
    }


def review_payload(project_id: str, request_id: str) -> dict[str, Any]:
    meta = load_meta(project_id, request_id)
    metas: dict[str, dict[str, Any]] = {}
    if request_state(meta) == WAITING:
        metas = records_as_read({**_project_metas(project_id), request_id: meta})
        meta = metas[request_id]
    state = request_state(meta)
    if state == DISCARDED:
        return _discarded_payload(meta, project_id, request_id)
    baseline = Path(meta["baseline"])
    candidate = Path(meta["candidate"])
    frozen = baseline.parent / "baseline.json"
    before = read_index(frozen) if frozen.is_file() else index_tree(baseline)
    after = index_tree(candidate)
    delta = compute_delta(before, after)
    diff = unified_diff(baseline, candidate)
    files = sorted(delta.touched())
    commentary = str(meta.get("model_commentary") or "").strip() or None
    from local_coder.general.preview import read_preview

    preview: dict[str, Any] = {}
    current = read_preview() or {}
    if files and current.get("project_id") == project_id and current.get("dir") == str(candidate):
        preview = dict(current)
    health = meta.get("preview_health") if isinstance(meta.get("preview_health"), dict) else None
    if health and health.get("ok"):
        preview_status = "ok"
        if preview:
            preview["ok"] = True
    elif health:
        preview_status = "failed"
        preview = {
            "ok": False,
            "code": health.get("code") or "preview_failed",
            "detail": health.get("detail") or "The preview does not run.",
        }
        commentary = _preview_failed_summary(str(health.get("detail") or ""), files)
    elif not files:
        preview_status = "not_run"
    elif preview.get("ok"):
        preview_status = "ok"
    else:
        preview_status = "not_run"
    if files and preview_status == "failed":
        summary = commentary or _preview_failed_summary("", files)
    elif files:
        summary = commentary or (
            f"I changed {len(files)} file(s). Review the preview, then Keep or Discard."
        )
    elif commentary and meta.get("engine") == "agent":
        summary = commentary
    elif commentary:
        summary = (
            "The model stopped after planning and did not write files. "
            "The original project was not modified. Send the request again, "
            "or ask for a smaller first step such as “Create src/App.tsx with a task list.”"
        )
    else:
        summary = "No file changes were recorded. The original project was not modified."
    stored: dict[str, Any] = {}
    raw_verification = meta.get("verification")
    if isinstance(raw_verification, dict):
        stored = raw_verification
    if stored.get("preview") in {"ok", "failed", "not_run"}:
        preview_status = str(stored.get("preview") or preview_status)
    if meta.get("stop_reason") == "cancelled":
        # A Stop stays a Stop, whatever the model or a half-run check said before it.
        commentary = stopped_text(bool(files))
        summary = commentary
    kept_with = meta.get(KEPT_WITH) if state == KEPT else None
    if state == KEPT:
        # What the model said before Keep ("the original project is unchanged...") is no longer true.
        summary = _closed_words(meta, KEPT_WITH_SUMMARY if kept_with else KEPT_SUMMARY)
        commentary = None
    blocked_by, blocked_text = None, ""
    if state == WAITING and files:
        running = _newer_request_running(project_id, metas, request_id)
        blocked_by = running or _newer_request_to_decide(metas, request_id)
        blocked_text = NEWER_RUNNING if running else NEWER_FIRST
    if blocked_by:
        # Keep and Discard would both be refused, so the review offers neither and says what to do instead.
        summary, commentary = blocked_text, None
    # A result with no files left (its folder is gone or empty, or it deleted everything): Keep would be refused, so
    # the review offers Discard only and says why. The files and the diff stay, else the app says nothing changed.
    nothing_left = state == WAITING and not blocked_by and would_empty_project(before, after)
    if nothing_left:
        summary, commentary = EMPTY_RESULT_SENTENCE, None
    engine = str(meta.get("engine") or "local")
    return {
        "kind": "code",
        "engine": engine,
        "request_id": request_id,
        "episode_id": request_id,
        "preview": preview,
        "project_id": project_id,
        "repo_path": meta["user_path"],
        "summary": summary,
        "diff": diff,
        "facts": {
            "files": files,
            "delta": delta.as_dict(),
            "complete": False,
            "engine": engine,
            "model_id": meta.get("model_id"),
            "provider": meta.get("provider") or "local",
            "pin": meta.get("pin") or pin_record(),
            "outcome": request_outcome(meta),
        },
        "can_keep": state == WAITING and bool(files) and not blocked_by and not nothing_left,
        "can_discard": state == WAITING and bool(files) and not blocked_by,
        "outcome": request_outcome(meta),
        "kept_with": kept_with,
        "dropped": dropped_files(meta) if state == KEPT else [],
        "blocked_by": blocked_by,
        "verification": {
            "build": stored.get("build") or "not_run",
            "typecheck": stored.get("typecheck") or "not_run",
            "tests": stored.get("tests") or "not_run",
            "browser": stored.get("browser") or "not_run",
            "preview": preview_status,
            "page_mounted": bool(stored.get("page_mounted")),
            "behavior_verified": False,
            "stopped_incomplete": bool(meta.get("stopped_incomplete") or stored.get("stopped_incomplete")),
            "files_written": bool(files),
        },
        "model_commentary": commentary,
        "accept_requires_confirmation": True,
        "cost_usd": (meta.get("agent") or {}).get("cost_usd") if isinstance(meta.get("agent"), dict) else None,
    }


def keep_request(project_id: str, request_id: str, user_path: str | Path) -> dict[str, Any]:
    """Apply B→C onto the current user tree. Not an OpenCode revert.

    A request with no files of its own (it ended with the working copy as the result it was built on, or changed
    nothing) is refused before anything is closed or written: its Keep would only close the requests it was built on.
    """
    meta = load_meta(project_id, request_id)
    records = {**_project_metas(project_id), request_id: meta}
    metas = records_as_read(records)
    state = request_state(metas[request_id])
    if state == DISCARDED:
        raise GeneralError(UNDONE_SENTENCE if was_undone(metas[request_id]) else DISCARDED_KEEP, code="discarded")
    if state == KEPT:
        raise GeneralError(_closed_words(metas[request_id], ALREADY_KEPT), code="kept")
    own = request_delta(meta)
    if own is not None and not own.touched():
        raise GeneralError(NOTHING_TO_KEEP, code="nothing_to_keep")
    if _newer_request_running(project_id, metas, request_id):
        raise GeneralError(NEWER_RUNNING, code="busy")
    if _newer_request_to_decide(metas, request_id):
        raise GeneralError(NEWER_FIRST, code="newer_waiting")
    problem = folder_problem(user_path)
    if problem:
        # Keep must never make the folder again, and must not blame "changed files" for a missing one.
        name = Path(user_path).expanduser().resolve().name
        if problem["verdict"] == "missing":
            raise GeneralError(
                f"The folder “{name}” is gone, so there is nowhere to keep these changes.",
                code="folder_gone",
            )
        if problem["verdict"] == "not_a_folder":
            raise GeneralError(
                f"“{name}” is a file, not a folder, so there is nowhere to keep these changes.",
                code="not_a_folder",
            )
        raise GeneralError(
            f"Nicoder cannot read the folder “{name}”, so there is nowhere to keep these changes.",
            code=problem["verdict"],
        )
    result = apply_delta(Path(user_path), Path(meta["baseline"]), Path(meta["candidate"]))
    if not result.get("ok"):
        code = str(result.get("code") or "accept")
        if code == "apply_failed":
            # The detail is the operating system's own text; the app gets a sentence, the log gets the text.
            record_error("keep: could not write the changes", str(result.get("detail") or ""))
            raise GeneralError(
                "Nicoder could not write these changes into your project. "
                "Check that its folder and files can be changed, then try Keep again.",
                code=code,
            )
        if code == "conflict":
            # The sentence names the files and what happened to each, built from the list apply_delta returns.
            # apply_delta's own detail stays as it is: the MCP apply prints it with that list.
            rows = result.get("conflicts")
            raise GeneralError(conflict_sentence(rows if isinstance(rows, list) else []), code=code)
        raise GeneralError(str(result.get("detail") or "Keep failed."), code=code)
    stop_owned()
    meta["kept"] = True
    _save_meta(meta)
    applied = result.get("applied")
    names = [str(rel) for rel in applied] if isinstance(applied, list) else []
    also_kept = _close_what_went_in(records, request_id, names)
    return {
        "ok": True, **result, "request_id": request_id, "repo": str(Path(user_path).resolve()),
        "also_kept": also_kept,
    }


def _reset_live_copy(meta: dict[str, Any]) -> None:
    """Put the project's sticky working copy back to where this request started.

    That is the result it was built on while that still waits (copied, never linked: it is evidence), else its
    own baseline, which is the start of a stack and lacks that result. A request with no files of its own leaves
    the copy as it is: the copy then holds a newer result, and putting it back would wipe that. Without this the
    next request would start from the discarded work, and its diff would show it again. Only source files are
    touched: node_modules and other excluded folders stay.
    """
    delta = request_delta(meta)
    if delta is not None and not delta.touched():
        return
    live = Path(meta.get("engine_cwd") or project_dir(str(meta["project_id"])) / "live" / "candidate")
    start = _result_it_was_built_on(meta) or Path(meta["baseline"])
    if live.is_dir() and start.is_dir():
        sync_source_tree(start, live)


def discard_request(project_id: str, request_id: str) -> dict[str, Any]:
    """Close the request without keeping it. Evidence (meta.json, candidate/) stays on disk."""
    meta = load_meta(project_id, request_id)
    metas: dict[str, dict[str, Any]] = {}
    if request_state(meta) == WAITING:
        metas = records_as_read({**_project_metas(project_id), request_id: meta})
        meta = metas[request_id]
    state = request_state(meta)
    if state == KEPT:
        raise GeneralError(_closed_words(meta, ALREADY_KEPT_DISCARD), code="kept")
    if state == DISCARDED:
        said = UNDONE_SENTENCE if was_undone(meta) else ALREADY_DISCARDED
        return {"ok": True, "discarded": True, "request_id": request_id, "detail": said}
    if _request_in_flight(project_id):
        raise GeneralError(
            "A request is still running in this project. Wait for it to finish, or stop it, then discard.",
            code="busy",
        )
    if _newer_request_to_decide(metas, request_id):
        # Its Keep would put this request's changes into the project after all.
        raise GeneralError(NEWER_FIRST, code="newer_waiting")
    try:
        _reset_live_copy(meta)
    except OSError as exc:
        raise GeneralError(
            "Nicoder could not clear this request's working copy, so it was not discarded. Try again.",
            code="discard_failed",
        ) from exc
    stop_owned()
    stop_preview()
    meta["discarded"] = True
    _save_meta(meta)
    return {
        "ok": True,
        "discarded": True,
        "request_id": request_id,
        "detail": "Discarded. Your project was not changed.",
    }


def cancel_active() -> dict[str, Any]:
    record = read_record()
    if record and record.get("session_id"):
        try:
            client_from_record(record).abort(str(record["session_id"]))
        except (OpenCodeError, Exception):
            pass
    stop_owned()
    return {"ok": True, "detail": "Stop requested."}


def list_requests(user_path: str | Path) -> list[dict[str, Any]]:
    pid = project_id_for(Path(user_path))
    root = project_dir(pid) / "requests"
    rows: list[dict[str, Any]] = []
    if not root.exists():
        return rows
    for entry_name, meta in records_as_read(_project_metas(pid)).items():
        rows.append({
            "episode_id": meta.get("request_id") or entry_name,
            "request_id": meta.get("request_id") or entry_name,
            "outcome": request_outcome(meta),
            "request": (meta.get("title") or _title_from_transcript(root / entry_name))[:160],
            "updated_ts": meta.get("created_ts"),
            "created_ts": meta.get("created_ts"),
            "complete": False,
        })
    rows.sort(key=lambda row: row.get("created_ts") or 0, reverse=True)
    return rows
