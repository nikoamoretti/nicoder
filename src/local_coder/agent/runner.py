"""Run the agent for the app: questions (read-only) and change requests (working copy).

Only models that return native tool calls use the agent: the hosted models
(Nemotron 3.5 Super 120B on NVIDIA, and OrcaRouter's models). Local llama.cpp
models keep their own paths.
"""
from __future__ import annotations

import secrets
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from local_coder.hosted import hosted_chat
from local_coder.machine import MachineConfig, is_hosted

from . import web
from .access import AccessPolicy
from .loop import AgentRun, AgentSession, ChatFn
from .prompts import ask_prompt, build_prompt, helper_prompt
from .tools import ToolBox, ToolResult

ASK_STEPS = 40
ASK_SECONDS = 480
LOCAL_ASK_STEPS = 60
LOCAL_ASK_SECONDS = 1800
ASK_MAX_SECONDS = 7200
ASK_KEEP_GOING_MAX_USD = 3.0
_ASK_KEEP_GOING = (
    "Keep going from where you are (don't start over) until you have finished checking everything needed "
    "to answer completely. Do not ask whether to continue — keep using your tools until you have the full answer."
)
# Questions keep a smaller working context: NVIDIA answers ~80K-token prompts slowly and fails them more often.
ASK_CONTEXT_CHARS = 100_000
# A helper answers one side question: fewer steps and less time than a question of the user's own.
HELPER_STEPS = 20
HELPER_SECONDS = 240
HELPER_CONTEXT_CHARS = 100_000
_OUTPUT_TOKENS = 16_384
_BYTES_PER_TOKEN = 2


_LOCAL_AGENT_MODELS = ("Bonsai-2.5", "Nanbeige4.3")


def agent_capable(cfg: MachineConfig) -> bool:
    """Whether the selected model drives Nicoder's agent (it must return native tool calls)."""
    if is_hosted(cfg):
        return True
    alias = cfg.model_alias or ""
    return cfg.provider == "local" and any(tag in alias for tag in _LOCAL_AGENT_MODELS)


def hosted_tool_chat(
    cfg: MachineConfig,
    cancel: threading.Event | None = None,
    on_wait: Callable[[str], None] | None = None,
) -> ChatFn:
    """Chat function for the loop: the hosted model, tools offered, reasoning as selected (on by default).

    OrcaRouter models keep their provider's own sampling defaults (several reasoning
    models refuse a temperature), and each run is one OrcaRouter session. `on_wait` hears when a call waits for
    the connection.
    """
    max_tokens = min(_OUTPUT_TOKENS, int(cfg.max_tokens or _OUTPUT_TOKENS))
    session = f"local-coder-{secrets.token_hex(6)}"

    def chat(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        body: dict[str, Any] = {"model": cfg.model_alias, "messages": messages, "max_tokens": max_tokens}
        if cfg.provider != "orcarouter" or cfg.temperature:
            body["temperature"] = cfg.temperature or 0.3
        if cfg.top_p:
            body["top_p"] = cfg.top_p
        if not is_hosted(cfg) and "Bonsai-2.5" in (cfg.model_alias or ""):
            body["min_p"] = 0
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        return hosted_chat(cfg, body, thinking=cfg.reasoning != "off", session=session, cancel=cancel,
                           on_wait=on_wait, drops_end_reply=True)

    return chat


def context_chars_for(cfg: MachineConfig) -> int:
    """Conversation size the loop keeps under, counted conservatively at two bytes per token."""
    output = min(_OUTPUT_TOKENS, int(cfg.max_tokens or _OUTPUT_TOKENS))
    if not is_hosted(cfg):
        # Local llama-server has a fixed n_ctx; reserve room for tool schemas (~1.5K tok) and output.
        # Real code/English averages ~3.3 chars/token; 3 keeps prompt under n_ctx without premature KV busts.
        reserve = min(output, max(1024, int(cfg.n_ctx) // 3)) + 1536
        return max(8_000, (int(cfg.n_ctx) - reserve) * 3)
    return max(40_000, (int(cfg.n_ctx) - output - 1024) * _BYTES_PER_TOKEN)


def runs_dir() -> Path:
    """Where question transcripts are kept (change requests keep theirs in the request folder)."""
    from local_coder.engines.opencode_config import data_root

    return data_root() / "agent-runs"


def attach_helper(session: AgentSession, *, home: Path) -> None:
    """Give a session the ask_helper tool: a read-only conversation of its own, with the same model and the same
    view of the files, that returns only its answer. A helper has no helper, plan or write tools; its model calls
    and cost are counted in the session that asked (`AgentSession.absorb`)."""
    parent = session.toolbox

    def ask(question: str) -> ToolResult:
        number = len(session.helpers) + 1
        toolbox = ToolBox(
            parent.policy,
            cwd=parent.cwd,
            run_tmp=parent.run_tmp / f"helper-{number}",
            cancel=session.cancel,
            allow_find_project=parent.allow_find_project,
            read_only=True,
            web_fetch=parent.allow_web_fetch,
            web_search=parent.allow_web_search,
        )

        def step(row: dict[str, Any]) -> None:
            if session.on_step is not None:
                session.on_step({**row, "helper": True})

        helper = AgentSession(
            chat=session.chat,
            toolbox=toolbox,
            system=helper_prompt(home=home, project=parent.policy.project, workdir=parent.policy.workdir),
            context_chars=min(session.context_chars, HELPER_CONTEXT_CHARS),
            cancel=session.cancel,
            on_step=step,
        )
        run = helper.ask(question, max_steps=HELPER_STEPS, deadline=time.monotonic() + HELPER_SECONDS,
                         hurry_after=0.6)
        session.absorb(helper, question=question, run=run)
        shutil.rmtree(toolbox.run_tmp, ignore_errors=True)
        short = " ".join(question.split())[:90]
        if run.status == "stopped":
            return ToolResult("Stopped by the user.", "Helper stopped", ok=False, target=short)
        if run.status == "error":
            return ToolResult(f"The helper could not answer: {run.error or run.answer}", "The helper could not answer",
                              ok=False, target=short)
        note = "" if run.status == "answered" else " (it ran out of steps or time, so this may be incomplete)"
        files = len(toolbox.read_paths)
        return ToolResult(
            f"The helper's answer{note}, after reading {files} file{'' if files == 1 else 's'}:\n\n{run.answer}",
            f"A helper answered: {short}", target=short,
        )

    parent.helper = ask


@dataclass
class AskResult:
    """A question's answer plus what the agent looked at and opened."""

    answer: str
    status: str
    opened: Path | None
    read_paths: list[str] = field(default_factory=list)
    steps: int = 0
    transcript: Path | None = None
    cost_usd: float | None = None
    handoff: bool = False  # the message needs work: the app starts a change run with it


def run_ask(
    question: str,
    *,
    project: Path | None,
    chat: ChatFn,
    context_chars: int,
    history: list[dict[str, str]] | None = None,
    on_activity: Callable[[str], None] | None = None,
    cancel: threading.Event | None = None,
    home: Path | None = None,
    max_steps: int = ASK_STEPS,
    seconds: int = ASK_SECONDS,
    on_step: Callable[[dict[str, Any]], None] | None = None,
    images: list[str] | None = None,
    allow_change: bool = False,
    keep_going: bool = False,
    max_wall_s: int = ASK_MAX_SECONDS,
    use_helper: bool = True,
) -> AskResult:
    """Answer a question with read-only tools across the home folder; `images` are shown with it. With
    `allow_change`, a message that needs work is handed to a change run (`AskResult.handoff`)."""
    home = home or Path.home()
    run_root = runs_dir() / f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(3)}"
    toolbox = ToolBox(
        AccessPolicy(home=home, project=project),
        cwd=project or home,
        run_tmp=run_root / "tmp",
        cancel=cancel,
        allow_open_project=True,
        allow_start_change=allow_change,
        web_fetch=True,
        web_search=web.search_ready(),
    )
    session = AgentSession(
        chat=chat,
        toolbox=toolbox,
        system=ask_prompt(home=home, project=project, can_change=allow_change, web_search=toolbox.allow_web_search),
        history=history,
        context_chars=min(context_chars, ASK_CONTEXT_CHARS),
        on_activity=on_activity,
        cancel=cancel,
        on_step=on_step,
    )
    if use_helper:
        attach_helper(session, home=home)
    if not keep_going:
        run = session.ask(question, max_steps=max_steps, deadline=time.monotonic() + seconds, hurry_after=0.5,
                          look_first=project is not None, images=images)
    else:
        hard_deadline = time.monotonic() + max(seconds, max_wall_s)
        total_steps = total_calls = 0
        prompt = question
        first = True
        while True:
            prev_reads = len(toolbox.read_paths)
            now = time.monotonic()
            stretch_deadline = min(now + seconds, hard_deadline)
            final_stretch = (
                stretch_deadline >= hard_deadline
                or (session.cost_usd is not None and session.cost_usd >= ASK_KEEP_GOING_MAX_USD)
            )
            run = session.ask(
                prompt,
                max_steps=max_steps,
                deadline=stretch_deadline,
                hurry_after=0.85 if final_stretch else None,
                look_first=first and project is not None,
                images=images if first else None,
                wrap_up_on_limit=final_stretch,
            )
            total_steps += run.steps
            total_calls += run.tool_calls
            first = False
            if run.status not in {"time_limit", "step_limit"} or final_stretch:
                run = AgentRun(run.answer, run.status, total_steps, total_calls, run.error)
                break
            made_progress = run.tool_calls > 0 or len(toolbox.read_paths) > prev_reads
            over_budget = session.cost_usd is not None and session.cost_usd >= ASK_KEEP_GOING_MAX_USD
            if not made_progress or over_budget or time.monotonic() >= hard_deadline:
                wrapped = session._wrap_up(run.status, total_steps, total_calls)
                run = AgentRun(wrapped.answer, wrapped.status, wrapped.steps, total_calls, wrapped.error)
                break
            if on_step is not None:
                on_step({"detail": "Still working through the codebase — keeping going…", "tool": "note"})
            prompt = _ASK_KEEP_GOING
    opened = toolbox.opened  # only an explicit open_project: reading a repo to answer never switches to it
    transcript = session.save(
        run_root / "transcript.json", mode="ask", status=run.status, steps=run.steps,
        project=str(project) if project else None, opened=str(opened) if opened else None,
    )
    shutil.rmtree(run_root / "tmp", ignore_errors=True)
    return AskResult(
        answer=run.answer,
        status=run.status,
        opened=opened,
        read_paths=list(toolbox.read_paths),
        steps=run.steps,
        transcript=transcript,
        cost_usd=session.cost_usd,
        handoff=toolbox.handoff,
    )


def build_session(
    *,
    project: Path,
    workdir: Path,
    run_tmp: Path,
    chat: ChatFn,
    context_chars: int,
    history: list[dict[str, str]] | None = None,
    on_activity: Callable[[str], None] | None = None,
    cancel: threading.Event | None = None,
    home: Path | None = None,
    on_step: Callable[[dict[str, Any]], None] | None = None,
    mac_access: bool = False,
    use_helper: bool = True,
) -> AgentSession:
    """A session that may change the request's working copy; with `mac_access`, run commands on the Mac itself
    too."""
    home = home or Path.home()
    toolbox = ToolBox(
        AccessPolicy(home=home, workdir=workdir, project=project),
        cwd=workdir,
        run_tmp=run_tmp,
        cancel=cancel,
        # A change request works in its own project: no hunting for a folder that might match (Nico, 2026-10-25).
        # A project he names can still be read by its path.
        allow_find_project=False,
        mac_access=mac_access,
        web_fetch=True,
        web_search=web.search_ready(),
        plan=True,
    )
    session = AgentSession(
        chat=chat,
        toolbox=toolbox,
        system=build_prompt(home=home, project=project, workdir=workdir, mac_access=mac_access,
                            web_search=toolbox.allow_web_search),
        history=history,
        context_chars=context_chars,
        on_activity=on_activity,
        cancel=cancel,
        on_step=on_step,
    )
    if use_helper:
        attach_helper(session, home=home)
    return session


__all__ = [
    "AgentRun",
    "AskResult",
    "agent_capable",
    "attach_helper",
    "build_session",
    "context_chars_for",
    "hosted_tool_chat",
    "run_ask",
]
