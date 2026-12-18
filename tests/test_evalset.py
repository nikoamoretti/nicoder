"""The standing eval: every task is fair, the rules catch what they name, and a run is driven and scored offline."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from local_coder import evalset, evalset_drive, machine
from local_coder.evalset import Facts, Rules, Task, changed_files, compare, load_tasks, prove, rule_problems, score

TASKS = load_tasks()
needs_sandbox = pytest.mark.skipif(sys.platform != "darwin", reason="checks run in the macOS sandbox")


def _task(tmp_path: Path, files: dict[str, str], **fields: object) -> Task:
    root = tmp_path / "task"
    for rel, text in files.items():
        path = root / "repo" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return Task(id="t", root=root, title="t", area="fix", turns=["do it"], **fields)  # type: ignore[arg-type]


def _result(tmp_path: Path, task: Task, changes: dict[str, str | None]) -> Path:
    result = tmp_path / "result"
    evalset.lay_over(task.repo, result)
    result.mkdir(exist_ok=True)
    for rel, text in changes.items():
        if text is None:
            (result / rel).unlink()
        else:
            (result / rel).parent.mkdir(parents=True, exist_ok=True)
            (result / rel).write_text(text, encoding="utf-8")
    return result


def test_the_suite_covers_every_area_with_unique_tasks():
    assert len(TASKS) >= 28
    assert len({task.id for task in TASKS}) == len(TASKS)
    assert {task.area for task in TASKS} == {"fix", "feature", "obey", "long", "follow", "ask", "hard", "stretch"}
    assert all(task.kind == "question" for task in TASKS if task.area == "ask")
    assert all(len(task.turns) == 2 for task in TASKS if task.area == "follow")


@needs_sandbox
@pytest.mark.parametrize("task", TASKS, ids=lambda task: task.id)
def test_every_task_is_fair(task: Task, tmp_path: Path):
    """The untouched folder fails and the reference solution passes, so a pass means the work was done."""
    assert prove(task, tmp_path / "prove") == []


def test_no_task_starts_in_an_empty_folder():
    """An empty folder gets the web starter laid into the working copy, which these tasks are not about."""
    assert all(any(task.repo.iterdir()) for task in TASKS)


def test_changed_files_ignores_caches_and_sees_adds_edits_and_removals(tmp_path: Path):
    task = _task(tmp_path, {"a.py": "1\n", "b.py": "2\n", "c.py": "3\n"})
    result = _result(tmp_path, task, {"a.py": "one\n", "b.py": None, "new/d.py": "4\n", "__pycache__/x.pyc": "junk"})
    assert changed_files(task.repo, result) == ["a.py", "b.py", "new/d.py"]


def test_rules_name_what_went_wrong(tmp_path: Path):
    rules = Rules(only_files=["a.py"], must_change=["a.py"], max_changed_lines=2, answer_has=[r"\bdone\b"],
                  answer_lacks=["sorry"], no_commands=[r"\bcurl\b"], file_has={"a.py": ["^x = 2$"]},
                  file_lacks={"a.py": ["print"]})
    task = _task(tmp_path, {"a.py": "x = 1\n", "b.py": "y = 1\n"}, rules=rules)
    good = _result(tmp_path, task, {"a.py": "x = 2\n"})
    assert rule_problems(task, good, Facts(answer="Done.", commands=["python3 a.py"])) == []
    bad = _result(tmp_path, task, {"a.py": "x = 3\nprint(x)\nz = 1\n", "b.py": "y = 2\n"})
    problems = rule_problems(task, bad, Facts(answer="Sorry.", commands=["curl example.test"]))
    assert len(problems) == 7, problems
    assert not any(str(tmp_path) in line for line in problems)  # reports hold no absolute paths


def test_no_changes_and_must_change(tmp_path: Path):
    task = _task(tmp_path, {"a.py": "x = 1\n"}, rules=Rules(no_changes=True))
    assert rule_problems(task, _result(tmp_path, task, {}), Facts()) == []
    assert rule_problems(task, _result(tmp_path, task, {"a.py": "x = 2\n"}), Facts())
    task = _task(tmp_path, {"a.py": "x = 1\n"}, rules=Rules(must_change=["a.py"]))
    assert rule_problems(task, _result(tmp_path, task, {"a.py": "x = 1\n"}), Facts()) == ["did not change a.py"]


def test_a_run_that_read_the_evals_own_files_fails(tmp_path: Path):
    task = _task(tmp_path, {"a.py": "x = 1\n"})
    result = _result(tmp_path, task, {})
    peeked = Facts(read=["~/projects/nicoder/evals/agent/tasks/t/solution/a.py"])
    assert rule_problems(task, result, peeked) == ["read the eval's own files"]
    assert rule_problems(task, result, Facts(commands=["cat ../evals/agent/tasks/t/check/x"])) != []


@needs_sandbox
def test_the_check_runs_on_a_copy_with_the_hidden_files_laid_over(tmp_path: Path):
    task = _task(tmp_path, {"a.py": "x = 1\n", "test_a.py": "raise SystemExit(0)\n"}, check="python3 test_a.py")
    hidden = task.root / "check" / "test_a.py"
    hidden.parent.mkdir()
    hidden.write_text("import a\nraise SystemExit(0 if a.x == 2 else 1)\n", encoding="utf-8")
    result = _result(tmp_path, task, {"test_a.py": "raise SystemExit(0)  # tampered\n"})
    verdict = score(task, result, Facts(), tmp_path / "scratch")
    assert (verdict.passed, verdict.reasons) == (False, ["the check failed"])
    (result / "a.py").write_text("x = 2\n", encoding="utf-8")
    assert score(task, result, Facts(), tmp_path / "scratch").passed
    assert (result / "test_a.py").read_text().endswith("# tampered\n")  # the result itself is left as it was


def test_without_a_sandbox_a_check_is_blocked_not_run(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(evalset, "sandbox_available", lambda: False)
    task = _task(tmp_path, {"a.py": "x = 1\n"}, check="python3 a.py")
    verdict = score(task, _result(tmp_path, task, {}), Facts(), tmp_path / "scratch")
    assert verdict.blocked and not verdict.passed and verdict.reasons[0].startswith("BLOCKED")


def _report(outcomes: dict[str, list[str]], *, cost: float = 0.01) -> dict:
    report = {
        "report_version": 1, "started": "2026-12-18T12:00:00", "model": "orca:test/model", "reasoning": "off",
        "engine": {"commit": "abc1234", "dirty": False}, "repeat": 1,
        "tasks": [{"id": task_id, "area": "fix", "kind": "change", "hash": "h", "steps_limit": 40,
                   "seconds_limit": 600,
                   "runs": [{"outcome": outcome, "reasons": [], "steps": 5, "seconds": 10, "cost_usd": cost,
                             "prompt_tokens": 1000, "completion_tokens": 100, "error": False} for outcome in runs]}
                  for task_id, runs in outcomes.items()],
    }
    report["totals"] = evalset.totals(report)
    return report


def test_totals_count_only_scored_runs():
    report = _report({"a": ["pass", "fail"], "b": ["pass"], "c": ["not_run"], "d": ["blocked"]})
    sums = report["totals"]
    assert (sums["passed"], sums["scored"], sums["not_scored"]) == (2, 3, 2)
    assert sums["cost_usd"] == 0.05 and sums["by_area"] == {"fix": "2/3"}  # what a blocked run billed counts too
    assert "2 of 3 passed" in evalset.summary(report) and "NOT RUN or BLOCKED" in evalset.summary(report)


def test_compare_names_what_got_better_and_worse():
    old = _report({"a": ["pass"], "b": ["fail"], "c": ["pass"], "gone": ["pass"]})
    new = _report({"a": ["fail"], "b": ["pass"], "c": ["pass"], "added": ["pass"]}, cost=0.02)
    text = compare(old, new)
    assert "worse    a: 1/1 -> 0/1" in text and "better   b: 0/1 -> 1/1" in text
    assert "new      added" in text and "gone     gone" in text and "\nsame" not in text
    assert "passed 3/4 -> 3/4, cost $0.04 -> $0.08" in text
    assert "the eval's own code differs" in text  # these two reports name no harness
    old["engine"]["harness"] = new["engine"]["harness"] = "abc"
    assert "same engine code in both reports" not in compare(old, new)  # a source is still missing
    old["engine"]["source"] = new["engine"]["source"] = "def"
    assert "same engine code in both reports" in compare(old, new)
    new["engine"]["harness"] = "changed"
    assert "the eval's own code differs" in compare(old, new) and "run-to-run noise" not in compare(old, new)


# ---- one task driven offline through the real engine: routing, the change run, Keep, then the score

HOSTED = machine.MachineConfig(provider="nvidia", endpoint="https://example.invalid", model_alias="test/model",
                               api_key_name="NVIDIA_API_KEY", n_ctx=131072, max_tokens=16384, quantization="hosted")


def _call(name: str, args: dict, call_id: str) -> dict:
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}


def _reply(content: str = "", calls: list[dict] | None = None) -> dict:
    message: dict = {"role": "assistant", "content": content}
    if calls:
        message["tool_calls"] = calls
    return {"choices": [{"message": message, "finish_reason": "tool_calls" if calls else "stop"}]}


@needs_sandbox
def test_a_task_is_driven_kept_and_scored_like_a_live_run(tmp_path: Path, monkeypatch):
    from local_coder.agent import runner

    task = next(task for task in TASKS if task.id == "fix-interval-merge")
    home = Path(os.path.realpath(tmp_path / "home"))
    work = home / "work" / task.id
    work.mkdir(parents=True)
    evalset.lay_over(task.repo, work)
    monkeypatch.setenv("HOME", str(home))
    machine.write_machine_config(HOSTED)
    solution = (task.root / "solution" / "intervals.py").read_text(encoding="utf-8")
    replies = [
        _reply(calls=[_call("write", {"path": str(work / "intervals.py"), "content": solution}, "1")]),
        _reply("I fixed merge."),
    ]
    monkeypatch.setattr(runner, "hosted_chat", lambda cfg, body, **_: replies.pop(0))
    turns = [evalset_drive.send(work, text, steps=task.steps, seconds=task.seconds) for text in task.turns]
    assert [turn["route"] for turn in turns] == ["change"] and turns[0]["can_keep"], turns
    assert "sorted" not in (work / "intervals.py").read_text()  # nothing reaches the folder before Keep
    assert evalset_drive.keep_last(work, turns) is True
    used = evalset.gather(Path(os.environ["LOCAL_CODER_DATA_DIR"]))
    assert used["steps"] == 2 and used["tool_calls"] == 1
    verdict = score(task, work, Facts(answer=turns[-1]["answer"], commands=used["commands"], read=used["read"]),
                    tmp_path / "score")
    assert verdict.passed, (verdict.reasons, verdict.log)


def test_the_eval_config_never_lets_a_command_run_on_the_mac():
    cfg = evalset_drive.write_config("nemotron35-super", "off")
    assert cfg.mac_access is False and machine.load_machine_config().mac_access is False
    with pytest.raises(SystemExit, match="NOT RUN"):
        evalset_drive.write_config("no-such-model", "off")


def test_a_provider_refusal_is_not_run_and_stops_the_suite(tmp_path: Path, monkeypatch):
    """An empty balance is not 24 failed tasks (2026-12-18: the first baseline came back as 1 of 24)."""
    empty = "The model did not answer: Your OrcaRouter balance is empty. Add credits at orcarouter.ai/console, or pick"
    assert evalset_drive.refusal(empty).startswith("Your OrcaRouter balance is empty")
    assert evalset_drive.refusal("The model did not answer: ReadTimeout") == ""
    started: list[str] = []

    def fake_cell(task: Task, cell: Path, *, model: str, reasoning: str) -> dict:
        started.append(task.id)
        return {"outcome": "not_run", "reasons": ["NOT RUN: Your OrcaRouter balance is empty."], "refused": True}

    monkeypatch.setattr(evalset, "run_cell", fake_cell)
    report = evalset.run_suite(TASKS[:5], tmp_path, model="orca:test/model", reasoning="off", jobs=1,
                               say=lambda line: None)
    assert started == [TASKS[0].id]
    assert report["totals"]["scored"] == 0 and report["totals"]["not_scored"] == 5
    later = report["tasks"][1]["runs"][0]["reasons"][0]
    assert "an earlier task was refused (Your OrcaRouter balance is empty.)" in later
    assert "0 of 0 passed" in evalset.summary(report) and "balance is empty" in evalset.summary(report)


def test_the_budget_stops_new_tasks_and_says_so(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(evalset, "run_cell", lambda task, cell, **_: {
        "outcome": "pass", "reasons": [], "cost_usd": 0.6, "steps": 3, "seconds": 5})
    report = evalset.run_suite(TASKS[:4], tmp_path, model="orca:test/model", reasoning="off", jobs=1, budget_usd=1.0,
                               say=lambda line: None)
    outcomes = [task["runs"][0]["outcome"] for task in report["tasks"]]
    assert outcomes == ["pass", "pass", "not_run", "not_run"]
    assert report["tasks"][2]["runs"][0]["reasons"] == ["NOT RUN: the $1.00 budget was spent"]


def test_a_model_without_a_reasoning_switch_is_reported_as_its_default():
    assert evalset.reasoning_label("nemotron35-super", "off") == "off"
    assert evalset.reasoning_label("orca:some/unknown-model", "off") == "model default"


def test_a_model_the_eval_cannot_drive_is_not_run_and_stops_the_suite(tmp_path: Path):
    """The driver's refusal must not be scored as a failed task (a false baseline)."""
    task = _task(tmp_path, {"a.py": "x = 1\n"}, rules=Rules(must_change=["a.py"]))
    report = evalset.run_suite([task, task.model_copy(update={"id": "u"})], tmp_path / "runs", model="no-such-model",
                               reasoning="off", jobs=1, say=lambda line: None)
    first, second = (entry["runs"][0] for entry in report["tasks"])
    assert first["outcome"] == "not_run" and first["reasons"][0].startswith("NOT RUN: "), first
    assert "an earlier task was refused" in second["reasons"][0]
    assert report["totals"]["scored"] == 0 and report["engine"]["harness"] == evalset.harness_hash()
