"""One eval task through the engine, in its own process: the messages, routed as the app routes them, then Keep.

`evalset.run_cell` starts this with throwaway config and data folders (`LOCAL_CODER_CONFIG_DIR`,
`LOCAL_CODER_DATA_DIR`), so nothing of the user's chats, projects or model choice is read or changed. The model's
config is written here and never lets a command run on the Mac itself. A message goes where the app would send it:
plain orders start a change run, everything else goes to the chat, which may hand it to a change run. After the
last message, the newest result that waits is kept, as a user pressing Keep would, so the task's folder is scored
as the product left it.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from .machine import MachineConfig, is_hosted, write_machine_config

# A model on this Mac is served here for the eval: never on the app's port, so a run cannot touch the server in use.
LOCAL_ENDPOINT = "http://127.0.0.1:8791"


def write_config(model: str, reasoning: str) -> MachineConfig:
    """The machine config for a model, as picking it in the app would write it, with Mac access off. A model that
    runs on this Mac is served on the eval's own port, never the app's."""
    from .catalog import ORCA_PREFIX, entry_by_id, orca_entry

    entry = orca_entry(model.removeprefix(ORCA_PREFIX)) if model.startswith(ORCA_PREFIX) else entry_by_id(model)
    if entry is None:
        raise SystemExit(f"NOT RUN: unknown model {model}")
    local = entry.provider == "local"
    if local and not Path(entry.model_file).is_file():
        raise SystemExit(f"NOT RUN: the file of {model} is not on this Mac")
    cfg = MachineConfig(
        model_file=entry.model_file if local else "", server_binary=entry.server_binary if local else "",
        endpoint=LOCAL_ENDPOINT if local else entry.endpoint, model_alias=entry.model_alias, n_ctx=entry.n_ctx,
        quantization=entry.quantization, max_tokens=entry.max_tokens, gen_timeout=entry.gen_timeout,
        provider=entry.provider, api_key_name=entry.api_key_name, temperature=entry.temperature, top_p=entry.top_p,
        reasoning=reasoning if entry.reasoning_switch else "on", reasoning_switch=entry.reasoning_switch,
        mac_access=False,
    )
    write_machine_config(cfg)
    return cfg


def stop_model_server() -> None:
    """Stop the model server this run started (its record is in the run's own config folder), if there is one."""
    from .server import ServerError, server_stop

    try:
        server_stop()
    except (ServerError, OSError):
        pass


def _change(folder: Path, text: str, *, steps: int, seconds: int, handoff: bool) -> dict[str, Any]:
    from .general.coordinator import load_meta, run_general_request

    review = run_general_request(folder, text, start_preview_after=False, generation_limit=steps,
                                 wall_seconds=seconds, handoff=handoff)
    if not review.get("request_id"):  # the project read it as a question and answered in the chat
        return {"status": str(review.get("status") or "answered"),
                "answer": str(review.get("model_commentary") or review.get("summary") or "")}
    meta = load_meta(str(review["project_id"]), str(review["request_id"]))
    found = meta.get("agent")
    agent: dict[str, Any] = found if isinstance(found, dict) else {}
    return {
        "status": str(agent.get("status") or meta.get("stop_reason") or ""),
        "answer": str(review.get("model_commentary") or review.get("summary") or ""),
        "project_id": str(review["project_id"]),
        "request_id": str(review["request_id"]),
        "can_keep": bool(review.get("can_keep")),
    }


def refusal(text: str) -> str:
    """The provider's own words when the account, the key or the model is the problem: nothing an engine does gets
    past that, so the task was not run rather than failed. '' for anything else."""
    from .hosted import _ORCA_REFUSALS

    known = [line.split(". ")[0].rstrip(".") for line in _ORCA_REFUSALS.values()]
    known += ["OrcaRouter did not accept the API key", "key was not found"]
    return next((f"{line}." for line in known if line in text), "")


def send(folder: Path, text: str, *, steps: int, seconds: int) -> dict[str, Any]:
    """One user message, routed as the app routes it. Never raises: a failure is the turn's `error`. A turn the
    provider refused outright carries `refused`."""
    row = _send(folder, text, steps=steps, seconds=seconds)
    said = str(row.get("error") or "") + str(row.get("answer") or "")
    refused = refusal(said)
    if refused:
        return {**row, "refused": refused}
    # The provider had no room (a free model's shared capacity): the run says nothing about the engine.
    if (row.get("error") or row.get("status") == "error") and "HTTP 429" in said:
        return {**row, "over_capacity": True}
    return row


def _send(folder: Path, text: str, *, steps: int, seconds: int) -> dict[str, Any]:
    from .app_service import chat_request
    from .general.inspect import classify_request, inspect_project

    try:
        kind = str(classify_request(text, inspect_project(folder)).get("kind") or "")
        if kind == "code":
            return {"route": "change", **_change(folder, text, steps=steps, seconds=seconds, handoff=False)}
        if kind not in ("chat", "explain", "show"):
            return {"route": kind, "error": f"the app would not send this message ({kind})"}
        reply = chat_request(folder, text)
        if reply.get("start_change"):
            return {"route": "chat>change", **_change(folder, text, steps=steps, seconds=seconds, handoff=True)}
        return {"route": "chat", "status": str(reply.get("status") or ""),
                "answer": str(reply.get("model_commentary") or reply.get("summary") or "")}
    except Exception as exc:  # noqa: BLE001 — a failed turn is a result, and the next message is still sent
        return {"route": "", "error": f"{type(exc).__name__}: {exc}"[:300]}


def keep_last(folder: Path, turns: list[dict[str, Any]]) -> bool:
    """Keep the newest result that waits, as the user would. False when nothing waits or Keep refuses."""
    from .general.coordinator import GeneralError, keep_request

    for row in reversed(turns):
        if row.get("can_keep"):
            try:
                keep_request(str(row["project_id"]), str(row["request_id"]), folder)
            except GeneralError as exc:
                row["keep_refused"] = str(exc)[:300]
                return False
            return True
    return False


def main(argv: list[str] | None = None) -> int:
    """`python -m local_coder.evalset_drive <spec.json>`."""
    spec = json.loads(Path((argv or sys.argv[1:])[0]).read_text(encoding="utf-8"))
    cfg = write_config(str(spec["model"]), str(spec["reasoning"]))
    folder = Path(spec["folder"])
    try:
        turns = [send(folder, str(text), steps=int(spec["steps"]), seconds=int(spec["seconds"]))
                 for text in spec["turns"]]
        kept = keep_last(folder, turns)
    finally:
        if not is_hosted(cfg):
            stop_model_server()  # a local model's memory is given back after every task
    Path(spec["out"]).write_text(json.dumps({"turns": turns, "kept": kept}, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
