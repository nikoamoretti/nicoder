"""Nicoder's agent loop: the model calls tools until it answers.

Tool calls use the OpenAI-compatible `tools` field, so any chat endpoint that
supports it can drive the loop. Nicoder runs every call itself
(tools.py); the model never touches files or a shell directly. When the
conversation outgrows the context, the oldest tool output is dropped first.
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from local_coder.general.harness import strip_think
from local_coder.hosted import ReplyCutOff

from .tools import ToolBox

ChatFn = Callable[[list[dict[str, Any]], list[dict[str, Any]]], dict[str, Any]]

DROPPED = "[Earlier tool output removed to save room. Run the tool again if you still need it.]"
_WRAP_UP = (
    "Stop using tools now. Reply to the user with what you found or changed so far, and what is still left, "
    "in a few plain sentences."
)
_WRAP_UP_PLAN = " Your plan stood at:\n{plan}"
_NUDGE = "Please answer the user now, in plain words."
# An answer with no tool used at all, when the answer depends on the files: "Let me check what's on disk" or "nothing
# is there yet" with nothing read (Nico's France chat, 2026-10-26). Sent once; a second plain answer stands.
_LOOK_FIRST = (
    "You have not used any tool yet. If the answer depends on the project's files or on what you did, check "
    "with your tools first (list, read, run), then answer. Don't guess, don't promise to check, and never "
    "claim something you did not do."
)
_THANKS = re.compile(r"^(?:thanks|thank you|thx|ok|okay|cool|great|nice|perfect|got it|good)[\s!.]*$", re.I)
# A first answer that only promises to look ("Let me check what's on disk") never stands.
_PROMISE = re.compile(
    r"^(?:(?:sure|ok|okay|alright|now|great|right)[\s,!.]+)*"
    r"(?:let me|let's|let us|i['’]?ll|i will|i['’]m going to|i am going to|one moment|checking|"
    r"give me a (?:sec|second|moment))\b",
    re.I,
)
_HURRY = (
    "You have used much of this request's budget. Answer the user now with what you know; look further only "
    "if something essential is missing."
)
# A change run that goes this many steps without changing a file, after it changed one, is asked once per stretch to
# step back (2026-10-27 benchmark: two runs edited early, then spent 30 steps on throwaway debug scripts and hit the
# step limit; mini-SWE-agent, same model, solved both).
_STUCK_STEPS = 10
# Replays of the two stuck runs from their stuck point: with this note dominoes passed 3 of 4 times, without it 0 of
# 2 ("Keep going."); pov failed either way. Naming the bug in one sentence is the reasoning step.
_STUCK = (
    "You have taken {steps} steps without changing a file. If the checks still fail, stop writing throwaway debug "
    "scripts: re-read the failing test and your code, say in one sentence what is wrong, then change the file "
    "(rewrite it more simply if this approach keeps failing). If the work is done, answer the user."
)
# A reply with no tool call that announces a step ("Rewriting more simply:"), or that follows the note above, is sent
# back once: it is not an answer (2026-10-27: a replay ended on "… Rewriting more simply:", the fix never written).
_GO_ON = "Go ahead and do that now with your tools."
# A change run that changes nothing: asked to give an origin country to each name and write it in the file, the model
# spent all 61 steps downloading France's death registers and testing download speeds, after the user had ruled that
# source out, and wrote nothing (Nico, 2026-11-07: "the model doesnt do what im asking it to do and do something else
# instead"; about a dozen of his runs since 2026-10-27 ended the same way). After this many steps or seconds without a
# change, the request is quoted back and the model is told to deliver. Replayed from the same point, the model ignored
# that note twice and kept downloading, so the second one also pauses commands until it writes something.
_DELIVER_STEPS = 12
_DELIVER_SECONDS = 360
_DELIVER = (
    "You have taken {steps} steps and changed nothing yet. The user asked: \"{request}\" Make that now with what you "
    "already have (your own knowledge counts): write the file or change the code in your next steps, then improve it "
    "if time remains. Don't look for better sources or test more first."
)
_DELIVER_AGAIN = (
    "You still have changed nothing after {steps} steps. The user asked: \"{request}\" Commands are paused until you "
    "write the result with write or edit: put what you have into the file now, from your own knowledge if needed. "
    "Commands work again once something is written."
)
_PAUSED = "Not run: commands are paused until you write the result with write or edit."
# Looking things up is paused with them: the web and a helper are two more ways to keep researching.
_PAUSABLE = frozenset({"bash", "web_search", "web_fetch", "ask_helper"})
# Replayed again with both notes: the model wrote a script at the first note and had a country for every name by step
# 21, then spent the rest refining its rule and never put them in the file. A run that has changed something hears the
# request again once, at the second note's step.
_ANCHOR = (
    "You have taken {steps} steps. The user asked: \"{request}\" If that is not in place yet, put a first version of "
    "it in place now with what you have (where they asked for it), then keep improving it if time remains."
)
# A reply the provider dropped partway (OrcaRouter's edge closes a stream after 60 s without a byte; OrcaCyber Flash
# sends a tool call's arguments only at the end, so writing a long file in one call went silent and was cut three times
# in a row, 2026-10-29). Asking again for the same reply fails the same way; with this note the model wrote the first
# 150 lines and finished in 67 s.
_LOST = (
    "Your last reply was lost: the connection closed before it finished. The model service drops a reply that sends "
    "nothing for a minute, and a long file written in one call can take longer than that. Nothing from that reply "
    "ran. Write big files in parts: a first version of at most about 150 lines, then add the rest with more edits."
)
_LOST_LIMIT = 3
# A reply cut off at the model's output limit ends in an unfinished tool call (OrcaRouter stops MiniMax M2.x at 2,048
# tokens, checked 2026-10-28). That call cannot run; saying why beats "not valid JSON", which gets the same call again.
_CUT_OFF = (
    "Your reply hit this model's output limit and was cut off, so this call did not run. Write big files in parts: "
    "a short first version, then add the rest with more edits."
)
_KEEP_RECENT = 6
_RECENT_TOOL_CHARS = 4000
_LIMIT_TEXT = {
    "step_limit": "I reached the step limit for this request before finishing.",
    "time_limit": "I ran out of time for this request before finishing.",
}


_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$")
_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")


def plain_answer(text: str) -> str:
    """Headings become bold lines and tables become bullets, so a chat bubble shows them cleanly."""
    lines = text.splitlines()
    out: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        heading = _HEADING.match(line)
        if heading:
            title = heading.group(1).strip().strip("*").strip()
            out.append(f"**{title}**" if title else "")
            index += 1
            continue
        if line.strip().startswith("|") and index + 1 < len(lines) and _TABLE_RULE.match(lines[index + 1]):
            index += 2
            while index < len(lines) and lines[index].strip().startswith("|"):
                cells = [cell.strip() for cell in lines[index].strip().strip("|").split("|") if cell.strip()]
                if cells:
                    out.append(f"- {cells[0]}" + (f" — {' — '.join(cells[1:])}" if cells[1:] else ""))
                index += 1
            continue
        out.append(line)
        index += 1
    return "\n".join(out).strip()


@dataclass
class AgentRun:
    """How one request ended. status: answered, handoff (a chat started a change), stopped, step_limit, time_limit
    or error."""

    answer: str
    status: str
    steps: int = 0
    tool_calls: int = 0
    error: str = ""


def _message(reply: dict[str, Any]) -> dict[str, Any]:
    choices = reply.get("choices") if isinstance(reply, dict) else None
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return {}
    message = choices[0].get("message")
    return message if isinstance(message, dict) else {}


def _cut_off(reply: dict[str, Any]) -> bool:
    choices = reply.get("choices") if isinstance(reply, dict) else None
    return bool(isinstance(choices, list) and choices and isinstance(choices[0], dict)
                and choices[0].get("finish_reason") == "length")


def _readable(arguments: str) -> bool:
    try:
        return isinstance(json.loads(arguments or "{}"), dict)
    except ValueError:
        return False


def _tool_calls(message: dict[str, Any], *, offset: int) -> list[dict[str, Any]]:
    """Normalized tool calls with ids, names and JSON-string arguments."""
    calls: list[dict[str, Any]] = []
    for index, call in enumerate(message.get("tool_calls") or []):
        if not isinstance(call, dict):
            continue
        function = call.get("function") or {}
        name = str(function.get("name") or "").strip()
        if not name:
            continue
        arguments = function.get("arguments")
        if isinstance(arguments, dict):
            arguments = json.dumps(arguments)
        calls.append({
            "id": str(call.get("id") or f"call_{offset + index + 1}"),
            "type": "function",
            "function": {"name": name, "arguments": str(arguments or "{}")},
        })
    return calls


def _quoted(text: str, limit: int = 400) -> str:
    """The user's request on one line, cut at a word."""
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[:limit].rsplit(" ", 1)[0] + " …"


def _first_line(text: str, limit: int = 160) -> str:
    line = next((row.strip() for row in text.splitlines() if row.strip()), "")
    return line if len(line) <= limit else line[: limit - 1] + "…"


_IMAGE_SIZE = 6_000  # what one shown image counts for in the conversation's size (its data is not text)


def _size(message: dict[str, Any]) -> int:
    content = message.get("content")
    if isinstance(content, list):
        size = sum(len(str(part.get("text") or "")) if part.get("type") == "text" else _IMAGE_SIZE
                   for part in content if isinstance(part, dict))
    else:
        size = len(str(content or ""))
    if message.get("tool_calls"):
        size += len(json.dumps(message["tool_calls"]))
    return size


def _without_images(message: dict[str, Any]) -> dict[str, Any]:
    """The message as a transcript keeps it: an image's data is left out."""
    content = message.get("content")
    if not isinstance(content, list):
        return message
    parts = [part if part.get("type") == "text" else {"type": "image_url", "image_url": {"url": "(image left out)"}}
             for part in content if isinstance(part, dict)]
    return {**message, "content": parts}


class AgentSession:
    """One conversation with the model and its tools. `ask` can be called again to continue it."""

    def __init__(
        self,
        *,
        chat: ChatFn,
        toolbox: ToolBox,
        system: str,
        history: list[dict[str, str]] | None = None,
        context_chars: int = 200_000,
        on_activity: Callable[[str], None] | None = None,
        cancel: threading.Event | None = None,
        on_step: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.chat = chat
        self.toolbox = toolbox
        self.context_chars = context_chars
        self.on_activity = on_activity
        self.on_step = on_step
        self.cancel = cancel
        self.messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
        self.calls_log: list[dict[str, Any]] = []
        self.cost_usd: float | None = None
        # Side conversations a helper had for this one (`absorb`): kept with the transcript as evidence.
        self.helpers: list[dict[str, Any]] = []
        for row in history or []:
            role = str(row.get("role") or "")
            content = str(row.get("content") or "").strip()
            if role in {"user", "assistant"} and content:
                self.messages.append({"role": role, "content": content})

    def _cancelled(self) -> bool:
        return self.cancel is not None and self.cancel.is_set()

    def _activity(self, text: str, step: dict[str, Any] | None = None) -> None:
        """Report progress: a text line, and for apps a structured step (tool, target, ok)."""
        if text and self.on_activity is not None:
            self.on_activity(text)
        if self.on_step is not None and (text or step):
            self.on_step({"detail": text, **(step or {})})

    def ask(
        self,
        text: str,
        *,
        max_steps: int = 40,
        deadline: float | None = None,
        hurry_after: float | None = None,
        look_first: bool = False,
        images: list[str] | None = None,
        wrap_up_on_limit: bool = True,
    ) -> AgentRun:
        """Send one user message and run tools until the model answers or a limit is hit.

        With `hurry_after` (a fraction such as 0.5), the model is asked once to wrap up
        when that share of the steps or of the time is used. With `look_first`, an answer given without any
        tool call is sent back once with a request to check first. `images` (data URLs) are shown with the message.
        """
        if images:
            parts: list[dict[str, Any]] = [{"type": "text", "text": text}]
            parts += [{"type": "image_url", "image_url": {"url": url}} for url in images]
            self.messages.append({"role": "user", "content": parts})
        else:
            self.messages.append({"role": "user", "content": text})
        started = time.monotonic()
        limit = deadline if deadline is not None else started + 900
        steps = calls = 0
        nudged = hurried = looked = announced = noted = False
        delivered, next_deliver, paused = 0, _DELIVER_STEPS, False
        lost = 0
        look_first = look_first and not _THANKS.match(text.strip())
        first_answer = ""
        # Progress in a change run: the step of the last change to the working copy (write, edit, or a command that
        # changed a file), the copy's state then, and whether anything changed yet.
        watch = self.toolbox.can_write
        state = self.toolbox.working_copy_state() if watch else None
        edits, changed_at, changed = self.toolbox.edits, 0, False
        while True:
            if self._cancelled():
                return AgentRun("Stopped.", "stopped", steps, calls)
            if steps >= max_steps:
                if not wrap_up_on_limit:
                    return AgentRun("", "step_limit", steps, calls)
                return self._wrap_up("step_limit", steps, calls)
            now = time.monotonic()
            if now >= limit:
                if not wrap_up_on_limit:
                    return AgentRun("", "time_limit", steps, calls)
                return self._wrap_up("time_limit", steps, calls)
            if hurry_after is not None and not hurried and (
                steps >= max_steps * hurry_after or now - started >= (limit - started) * hurry_after
            ):
                hurried = True
                self.messages.append({"role": "user", "content": _HURRY})
            if watch and steps - changed_at >= _STUCK_STEPS:
                current = self.toolbox.working_copy_state()
                if current != state:
                    changed = True  # a command changed files
                elif changed:
                    self.messages.append({"role": "user", "content": _STUCK.format(steps=steps - changed_at)})
                    noted = True
                state, changed_at = current, steps
            if watch and delivered < 2 and (
                steps >= next_deliver or (not delivered and now - started >= _DELIVER_SECONDS)
            ):
                if not changed and self.toolbox.working_copy_state() != state:
                    changed = True  # a command changed files
                if not changed:
                    delivered, next_deliver, paused = delivered + 1, steps + _DELIVER_STEPS, delivered == 1
                    note = _DELIVER_AGAIN if paused else _DELIVER
                    self.messages.append({"role": "user", "content": note.format(steps=steps, request=_quoted(text))})
                    noted = True
                elif steps >= 2 * _DELIVER_STEPS:
                    delivered = 2
                    self.messages.append({"role": "user", "content": _ANCHOR.format(steps=steps,
                                                                                     request=_quoted(text))})
                    noted = True
            self._compact()
            call_started = time.monotonic()
            try:
                reply = self.chat(self.messages, self.toolbox.schemas())
            except ReplyCutOff as exc:
                self._log_call(call_started, None, error=str(exc))
                steps += 1
                lost += 1
                if self._cancelled():
                    return AgentRun("Stopped.", "stopped", steps, calls)
                if lost > _LOST_LIMIT:
                    return AgentRun(f"The model did not answer: {exc}", "error", steps, calls, error=str(exc))
                self._activity("The connection dropped during a long reply; asking for it in parts", {"tool": "note"})
                self.messages.append({"role": "user", "content": _LOST})
                noted = True
                continue
            except Exception as exc:  # noqa: BLE001 — any provider failure ends this request plainly
                self._log_call(call_started, None, error=str(exc))
                if self._cancelled():
                    return AgentRun("Stopped.", "stopped", steps, calls)
                return AgentRun(f"The model did not answer: {exc}", "error", steps, calls, error=str(exc))
            self._log_call(call_started, reply)
            steps += 1
            after_note, noted = noted, False
            message = _message(reply)
            cut_off = _cut_off(reply)
            content = strip_think(str(message.get("content") or "")).strip()
            tool_calls = _tool_calls(message, offset=calls)
            entry: dict[str, Any] = {"role": "assistant", "content": content}
            if tool_calls:
                entry["tool_calls"] = tool_calls
            self.messages.append(entry)
            if not tool_calls:
                if not content and looked and calls == 0 and first_answer and not _PROMISE.match(first_answer):
                    return AgentRun(plain_answer(first_answer), "answered", steps, calls)  # nothing new: it stands
                if content and look_first and calls == 0 and not looked:
                    looked = True
                    first_answer = content
                    self.messages.append({"role": "user", "content": _LOOK_FIRST})
                    continue
                if content and looked and calls == 0 and not _PROMISE.match(first_answer):
                    # Asked to check, it still used no tool: nothing needed checking, so its first answer stands.
                    return AgentRun(plain_answer(first_answer), "answered", steps, calls)
                if content and (content.endswith(":") or after_note) and not announced:
                    announced = True
                    self.messages.append({"role": "user", "content": _GO_ON})
                    continue
                if content:
                    return AgentRun(plain_answer(content), "answered", steps, calls)
                if nudged:
                    return AgentRun("The model finished without writing an answer.", "error", steps, calls)
                nudged = True
                self.messages.append({"role": "user", "content": _NUDGE})
                continue
            if content:
                self._activity(_first_line(content), {"tool": "note"})
            for call in tool_calls:
                name = call["function"]["name"]
                if self._cancelled():
                    result_text = "Stopped by the user before this tool ran."
                elif cut_off and not _readable(call["function"]["arguments"]):
                    result_text = _CUT_OFF
                elif paused and not changed and self.toolbox.edits == edits and name in _PAUSABLE:
                    result_text = _PAUSED
                else:
                    # A command shows while it runs, and its end takes that step's place (`call` ties the two).
                    step: dict[str, Any] = {"call": uuid.uuid4().hex[:12]}
                    running = self.toolbox.starting(name, call["function"]["arguments"])
                    if running is not None and self.on_step is not None:
                        self.on_step({**running, **step, "ok": True, "running": True})
                    outcome = self.toolbox.call(name, call["function"]["arguments"])
                    calls += 1
                    step |= {"tool": name, "target": outcome.target, "ok": outcome.ok}
                    if outcome.command:
                        step["command"] = outcome.command
                    if outcome.mac:
                        step["mac"] = True
                    if outcome.plan is not None:
                        step["plan"] = outcome.plan
                    self._activity(outcome.activity, step)
                    result_text = outcome.text
                self.messages.append(
                    {"role": "tool", "tool_call_id": call["id"], "name": name, "content": result_text},
                )
            if self.toolbox.handoff:
                return AgentRun(plain_answer(content) if content else "", "handoff", steps, calls)
            if watch and self.toolbox.edits != edits:
                edits, changed_at, changed = self.toolbox.edits, steps, True
                state = self.toolbox.working_copy_state()

    def _log_call(self, started: float, reply: dict[str, Any] | None, *, error: str = "") -> None:
        """Per-call timing and token use for the transcript (shows a slow provider at a glance)."""
        row: dict[str, Any] = {"seconds": round(time.monotonic() - started, 2)}
        if reply is not None:
            usage = reply.get("usage") if isinstance(reply.get("usage"), dict) else {}
            timings = reply.get("timings") if isinstance(reply.get("timings"), dict) else {}
            details = usage.get("completion_tokens_details") if isinstance(usage, dict) else None
            row.update({
                "prompt_tokens": (usage or {}).get("prompt_tokens"),
                "completion_tokens": (usage or {}).get("completion_tokens"),
                "reasoning_tokens": (details or {}).get("reasoning_tokens") if isinstance(details, dict) else None,
                "first_token_s": (timings or {}).get("first_token_s"),
                "attempts": (timings or {}).get("attempts"),
            })
            cost = (usage or {}).get("cost_usd")
            if isinstance(cost, (int, float)):
                row["cost_usd"] = cost
                self.cost_usd = round((self.cost_usd or 0.0) + float(cost), 6)
        if error:
            row["error"] = error[:300]
        self.calls_log.append(row)

    def absorb(self, helper: AgentSession, *, question: str, run: AgentRun) -> None:
        """Take a finished helper conversation into this one's record: its model calls and cost count here, and
        what it read and ran is listed with this request's own."""
        self.calls_log += [{**row, "helper": True} for row in helper.calls_log]
        if helper.cost_usd is not None:
            self.cost_usd = round((self.cost_usd or 0.0) + helper.cost_usd, 6)
        box, mine = helper.toolbox, self.toolbox
        fresh = [path for path in box.read_paths if path not in mine.read_paths]
        mine.read_paths += fresh[: max(0, 500 - len(mine.read_paths))]
        mine.commands += box.commands
        mine.web_calls += box.web_calls
        self.helpers.append({
            "question": question, "answer": run.answer, "status": run.status, "steps": run.steps,
            "messages": [_without_images(message) for message in helper.messages[1:]],
        })

    def _wrap_up(self, status: str, steps: int, calls: int) -> AgentRun:
        """One last call asking for a summary; any tool calls in it are not run."""
        plan = self.toolbox.plan_text()
        self.messages.append({"role": "user", "content": _WRAP_UP + (_WRAP_UP_PLAN.format(plan=plan) if plan else "")})
        self._compact()
        content = ""
        started = time.monotonic()
        try:
            reply = self.chat(self.messages, self.toolbox.schemas())
            self._log_call(started, reply)
            content = strip_think(str(_message(reply).get("content") or "")).strip()
        except Exception:  # noqa: BLE001 — the limit text below is the answer then
            content = ""
        self.messages.append({"role": "assistant", "content": content})
        return AgentRun(plain_answer(content) or _LIMIT_TEXT[status], status, steps + 1, calls)

    def _compact(self) -> None:
        """Drop the oldest tool output, then clip recent output, until the conversation fits.

        Compacts down to 70% of the budget in one batch so the next several turns keep a stable
        prompt prefix and reuse the KV cache instead of busting it on every turn.
        """
        total = sum(_size(message) for message in self.messages)
        if total <= self.context_chars:
            return
        ratio = 0.55 if self.context_chars <= 35_000 else 0.70
        target = int(self.context_chars * ratio)
        protected = max(1, len(self.messages) - _KEEP_RECENT)
        for message in self.messages[:protected]:
            if message.get("role") == "tool" and message.get("content") != DROPPED:
                total -= len(str(message.get("content") or "")) - len(DROPPED)
                message["content"] = DROPPED
                if total <= target:
                    return
        if total <= self.context_chars:
            return
        for message in self.messages[protected:]:
            content = str(message.get("content") or "")
            if message.get("role") == "tool" and len(content) > _RECENT_TOOL_CHARS:
                message["content"] = content[:_RECENT_TOOL_CHARS] + "\n… (cut to save room)"

    def save(self, path: Path, **extra: Any) -> Path:
        """Write the transcript (system prompt, messages, tool results) as evidence."""
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            **extra,
            "read": self.toolbox.read_paths,
            "changed": self.toolbox.changed_paths,
            "commands": self.toolbox.commands,
            "web": self.toolbox.web_calls,
            "plan": self.toolbox.plan_steps,
            "helpers": self.helpers,
            "calls": self.calls_log,
            "messages": [_without_images(message) for message in self.messages],
        }
        path.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")
        return path
