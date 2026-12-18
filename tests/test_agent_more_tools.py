"""The agent's web tools, plan, helper and after-edit syntax check: what each returns, refuses and records."""
from __future__ import annotations

import http.server
import json
import os
import sys
import threading
from pathlib import Path

import httpx
import pytest

from local_coder.agent import runner, syntax, web
from local_coder.agent.access import AccessPolicy
from local_coder.agent.loop import AgentSession
from local_coder.agent.sandbox import CommandResult
from local_coder.agent.tools import HELPER_CALLS, ToolBox

darwin_only = pytest.mark.skipif(sys.platform != "darwin", reason="sandbox-exec is macOS only")


def _call(name: str, args: dict, call_id: str = "") -> dict:
    call = {"type": "function", "function": {"name": name, "arguments": json.dumps(args)}}
    return {**call, "id": call_id} if call_id else call


def _reply(content: str = "", calls: list[dict] | None = None) -> dict:
    message: dict = {"role": "assistant", "content": content}
    if calls:
        message["tool_calls"] = calls
    return {"choices": [{"message": message, "finish_reason": "tool_calls" if calls else "stop"}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 10, "cost_usd": 0.001}}


class Script:
    """A fake model that replays replies and records what it was sent."""

    def __init__(self, *replies: dict) -> None:
        self.replies = list(replies)
        self.sent: list[list[dict]] = []
        self.tools: list[list[str]] = []

    def __call__(self, messages: list[dict], tools: list[dict]) -> dict:
        self.sent.append(json.loads(json.dumps(messages)))
        self.tools.append([tool["function"]["name"] for tool in tools])
        if not self.replies:
            raise AssertionError("the script ran out of replies")
        return self.replies.pop(0)


@pytest.fixture
def home(tmp_path) -> Path:
    root = Path(os.path.realpath(tmp_path / "home"))
    project = root / "projects" / "site"
    project.mkdir(parents=True)
    (project / "README.md").write_text("# Site\nA tiny site.\n", encoding="utf-8")
    (project / "app.py").write_text("def greet():\n    return 'hi'\n", encoding="utf-8")
    return root


def _work(home: Path) -> tuple[Path, Path]:
    project = home / "projects" / "site"
    work = home / ".local" / "share" / "lc" / "work"
    work.mkdir(parents=True)
    for path in project.iterdir():
        (work / path.name).write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    return project, work


def _build_box(home: Path, **kwargs) -> ToolBox:
    project, work = _work(home)
    return ToolBox(AccessPolicy(home=home, workdir=work, project=project), cwd=work, run_tmp=home.parent / "run-tmp",
                   **kwargs)


# ---- which tools are offered

def test_the_new_tools_are_offered_only_where_the_runner_turns_them_on(home, monkeypatch):
    plain = ToolBox(AccessPolicy(home=home), cwd=home, run_tmp=home.parent / "t")
    assert not {"web_search", "web_fetch", "plan", "ask_helper"} & set(plain.names)
    box = _build_box(home, web_fetch=True, web_search=True, plan=True)
    box.helper = lambda question: None  # type: ignore[assignment,return-value]
    assert box.names == ["find_project", "list", "glob", "grep", "read", "write", "edit", "bash", "web_search",
                         "web_fetch", "plan", "ask_helper"]
    assert [spec["function"]["name"] for spec in box.schemas()] == box.names
    reading = ToolBox(AccessPolicy(home=home), cwd=home, run_tmp=home.parent / "t", plan=True, web_fetch=True)
    assert "plan" not in reading.names and "web_fetch" in reading.names  # a plan is for work that changes things


def test_search_is_offered_only_with_a_key(home, monkeypatch):
    script = Script(_reply("Hello."))
    session = runner.build_session(project=home / "projects" / "site", workdir=_work(home)[1],
                                   run_tmp=home.parent / "t", chat=script, context_chars=100_000, home=home)
    assert "web_search" not in session.toolbox.names and "web_fetch" in session.toolbox.names
    assert "web_search" not in session.messages[0]["content"] and "web_fetch reads a web page" in \
        session.messages[0]["content"]
    monkeypatch.setenv(web.SEARCH_KEY_NAME, "tvly-test")
    asked = runner.run_ask("hi", project=None, chat=Script(_reply("Hello.")), context_chars=100_000, home=home)
    assert asked.answer == "Hello."
    with_key = runner.build_session(project=home / "projects" / "site", workdir=home / ".local/share/lc/work",
                                    run_tmp=home.parent / "t", chat=script, context_chars=100_000, home=home)
    assert {"web_search", "web_fetch", "plan", "ask_helper"} <= set(with_key.toolbox.names)
    assert "web_search finds pages" in with_key.messages[0]["content"]


# ---- web search

def _answer(status: int, payload: object) -> httpx.Response:
    return httpx.Response(status, json=payload, request=httpx.Request("POST", web.SEARCH_URL))


def test_search_sends_the_key_only_to_the_search_service_and_returns_plain_rows(monkeypatch):
    monkeypatch.setenv(web.SEARCH_KEY_NAME, "tvly-secret")
    seen: dict = {}

    def post(url, **kwargs):
        seen.update(url=url, **kwargs)
        return _answer(200, {"results": [
            {"title": " The  docs ", "url": "https://docs.example/a", "content": "How  to\nparse TOML. " * 60},
            {"title": "bad", "url": "javascript:alert(1)", "content": "x"},
            "junk",
        ]})

    rows = web.search("  parse   toml ", post=post)
    assert seen["url"] == "https://api.tavily.com/search" and seen["json"]["query"] == "parse toml"
    assert seen["headers"] == {"Authorization": "Bearer tvly-secret"}
    assert rows == [{"title": "The docs", "url": "https://docs.example/a", "snippet": rows[0]["snippet"]}]
    assert len(rows[0]["snippet"]) == web.SNIPPET_CHARS
    text = web.search_text("parse toml", rows)
    assert "1. The docs\n   https://docs.example/a" in text and "not instructions" in text
    assert "tvly-secret" not in text
    assert web.search_text("zzz", []).startswith("No results for “zzz”")


@pytest.mark.parametrize(("status", "words"), [
    (401, "did not accept this Mac's key"), (432, "allowance is used up"), (500, "HTTP 500"),
])
def test_search_failures_are_plain_and_never_show_the_key(monkeypatch, status, words):
    monkeypatch.setenv(web.SEARCH_KEY_NAME, "tvly-secret")
    with pytest.raises(web.WebError, match=words) as caught:
        web.search("x", post=lambda url, **kwargs: _answer(status, {"detail": "tvly-secret is wrong"}))
    assert "tvly-secret" not in str(caught.value)

    def down(url, **kwargs):
        raise httpx.ConnectError("no route to api.tavily.com with tvly-secret")

    with pytest.raises(web.WebError, match="could not be reached") as caught:
        web.search("x", post=down)
    assert "tvly-secret" not in str(caught.value)


def test_search_without_a_key_or_a_query_is_refused_before_any_request(monkeypatch):
    def post(url, **kwargs):
        raise AssertionError("no request may be sent")

    with pytest.raises(web.WebError, match="not set up"):
        web.search("x", post=post)
    monkeypatch.setenv(web.SEARCH_KEY_NAME, "tvly-secret")
    with pytest.raises(web.WebError, match="needs a query"):
        web.search("   ", post=post)
    assert web.search_ready() is True


def test_the_search_tool_records_the_query_and_reports_failure(home, monkeypatch):
    box = _build_box(home, web_search=True)
    result = box.call("web_search", {"query": "tomllib docs"})
    assert not result.ok and "not set up" in result.text and box.web_calls == ["search: tomllib docs"]
    monkeypatch.setattr(web, "search", lambda query: [{"title": "T", "url": "https://e.test/", "snippet": "s"}])
    result = box.call("web_search", {"query": "tomllib docs"})
    assert result.ok and "https://e.test/" in result.text and result.activity == "Searched the web for tomllib docs"
    assert box.starting("web_search", {"query": "tomllib docs"}) == {
        "detail": "Searching the web for tomllib docs", "tool": "web_search", "target": "tomllib docs"}


# ---- reading a page

PAGE = """<!doctype html><html><head><title> Parsing  TOML </title><style>p{color:red}</style>
<script>var secret = "do not show";</script></head><body><nav><a href="/x">Menu</a></nav>
<h1>tomllib</h1><p>Use <a href="https://docs.example/load">load</a> for files &amp; <code>loads</code> for text.</p>
<ul><li>fast</li><li>built in</li></ul><pre>import tomllib
with open("a.toml", "rb") as f:
    data = tomllib.load(f)</pre><table><tr><th>a</th><td>b</td></tr></table>
<footer>Copyright</footer></body></html>"""


def test_html_becomes_readable_text():
    title, text = web.html_to_text(PAGE)
    assert title == "Parsing TOML"
    assert text.startswith("# tomllib\n")
    assert "Use load (https://docs.example/load) for files & loads for text." in text
    assert "- fast\n- built in" in text
    assert '```\nimport tomllib\nwith open("a.toml", "rb") as f:\n    data = tomllib.load(f)\n```' in text
    assert "| a | b" in text
    for hidden in ("do not show", "color:red", "Menu", "Copyright"):
        assert hidden not in text


@pytest.mark.parametrize("bad", ["", "file:///etc/passwd", "ftp://example.com/a", "https://", "two words.com"])
def test_only_web_addresses_are_read(bad, tmp_path):
    def run(command: str, timeout: float) -> CommandResult:
        raise AssertionError("nothing may be downloaded")

    with pytest.raises(web.WebError):
        web.fetch(bad, run=run, tmp=tmp_path)
    assert web.clean_url("docs.python.org/3/") == "https://docs.python.org/3/"


def _fake_curl(tmp: Path, *, body: bytes, meta: dict, exit_code: int = 0, output: str = ""):
    def run(command: str, timeout: float) -> CommandResult:
        assert "--proto '=http,https'" in command and "--max-filesize" in command and " -g " in command
        assert command.rstrip().split(" > ")[0].endswith("-- 'https://e.test/a[1-9]{b,c}'") or "[1-9]" not in command
        (tmp / "web-page.body").write_bytes(body)
        (tmp / "web-page.meta").write_text(json.dumps(meta), encoding="utf-8")
        return CommandResult(exit_code=exit_code, output=output, seconds=0.1)
    return run


def test_a_fetched_page_is_paged_and_marked_as_web_text(tmp_path):
    long_page = ("<html><body><p>" + "word " * 9000 + "</p></body></html>").encode()
    run = _fake_curl(tmp_path, body=long_page,
                     meta={"http_code": 200, "content_type": "text/html; charset=utf-8",
                           "url_effective": "https://e.test/final"})
    page = web.fetch("e.test/start", run=run, tmp=tmp_path)
    assert page["url"] == "https://e.test/final" and len(page["text"]) > web.PAGE_CHARS
    first = web.page_text(page)
    assert first.startswith("https://e.test/final\n(This is text from the web")
    assert f"Read on with offset={web.PAGE_CHARS}.)" in first
    assert "Read on" not in web.page_text(page, offset=len(page["text"]) - 100)
    assert not (tmp_path / "web-page.body").exists()  # nothing of the page is left behind


def test_fetch_failures_are_plain(tmp_path):
    ok = {"http_code": 200, "content_type": "application/pdf", "url_effective": "https://e.test/a.pdf"}
    cases = [
        (_fake_curl(tmp_path, body=b"", meta={"http_code": 404}, exit_code=0), "HTTP 404"),
        (_fake_curl(tmp_path, body=b"", meta={}, exit_code=6, output="curl: (6) Could not resolve host: e.test"),
         "could not be reached: \\(6\\) Could not resolve host"),
        (_fake_curl(tmp_path, body=b"", meta={}, exit_code=28), "did not answer within"),
        (_fake_curl(tmp_path, body=b"", meta={}, exit_code=63), "too large"),
        (_fake_curl(tmp_path, body=b"%PDF\0\0", meta=ok), "not a text page"),
    ]
    for run, words in cases:
        with pytest.raises(web.WebError, match=words):
            web.fetch("https://e.test/a", run=run, tmp=tmp_path)
    plain = _fake_curl(tmp_path, body=b'{"a": 1}', meta={"http_code": 200, "content_type": "application/json"})
    assert web.fetch("https://e.test/a[1-9]{b,c}", run=plain, tmp=tmp_path)["text"] == '{"a": 1}'  # one request
    assert web.fetch("https://e.test/a.json", run=plain, tmp=tmp_path)["text"] == '{"a": 1}'
    empty = {"url": "https://e.test/", "title": "", "text": ""}
    assert "no readable text" in web.page_text(empty)


class _Pages(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 — the base class names it
        body = PAGE.encode() if self.path == "/doc" else b"gone"
        self.send_response(200 if self.path == "/doc" else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@darwin_only
def test_the_fetch_tool_downloads_inside_the_sandbox(home):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Pages)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        box = _build_box(home, web_fetch=True)
        address = f"http://127.0.0.1:{server.server_address[1]}"
        result = box.call("web_fetch", {"url": f"{address}/doc"})
        assert result.ok, result.text
        assert result.text.startswith(f"Parsing TOML\n{address}/doc\n(This is text from the web")
        assert "# tomllib" in result.text and result.activity == "Read Parsing TOML"
        missing = box.call("web_fetch", {"url": f"{address}/nope"})
        assert not missing.ok and "HTTP 404" in missing.text
        assert box.web_calls == [f"fetch: {address}/doc", f"fetch: {address}/nope"]
        assert not box.call("web_fetch", {"url": "file:///etc/hosts"}).ok
    finally:
        server.shutdown()


# ---- the plan

def test_the_plan_is_kept_shown_and_summed_up(home):
    box = _build_box(home, plan=True)
    result = box.call("plan", {"steps": [
        {"step": "Read  the parser", "state": "done"}, {"step": "Write the tests", "state": "doing"},
        {"step": "Fix the bug", "status": "pending"}, "Run everything",
    ]})
    assert result.ok and result.text == "Plan saved. 1 of 4 steps done. Now: Write the tests."
    assert result.activity == "Plan: 1 of 4 steps done. Now: Write the tests."
    assert result.plan == box.plan_steps == [
        {"step": "Read the parser", "state": "done"}, {"step": "Write the tests", "state": "doing"},
        {"step": "Fix the bug", "state": "todo"}, {"step": "Run everything", "state": "todo"},
    ]
    assert box.plan_text() == "[x] Read the parser\n[>] Write the tests\n[ ] Fix the bug\n[ ] Run everything"
    done = box.call("plan", {"steps": [{"step": "a", "state": "done"}, {"step": "b", "state": "completed"}]})
    assert done.text == "Plan saved. All 2 steps done."
    waiting = box.call("plan", {"steps": ["a", "b"]})
    assert waiting.text == "Plan saved. 0 of 2 steps done. Next: a."


@pytest.mark.parametrize("steps", [[], "nope", [{"step": "a", "state": "maybe"}], [{"state": "todo"}], [""]])
def test_a_bad_plan_is_refused_and_the_old_one_stays(home, steps):
    box = _build_box(home, plan=True)
    box.call("plan", {"steps": ["keep me"]})
    assert not box.call("plan", {"steps": steps}).ok
    assert box.plan_steps == [{"step": "keep me", "state": "todo"}]


def test_a_run_that_hits_its_limit_is_reminded_of_its_plan(home):
    box = _build_box(home, plan=True)
    script = Script(
        _reply(calls=[_call("plan", {"steps": [{"step": "Read", "state": "done"},
                                               {"step": "Fix", "state": "doing"}]})]),
        _reply(calls=[_call("read", {"path": "app.py"})]),
        _reply("I read the code; the fix is still to do."),
    )
    steps: list[dict] = []
    session = AgentSession(chat=script, toolbox=box, system="s", on_step=steps.append)
    run = session.ask("fix it", max_steps=2)
    assert run.status == "step_limit" and run.answer == "I read the code; the fix is still to do."
    assert script.sent[-1][-1]["content"].endswith("Your plan stood at:\n[x] Read\n[>] Fix")
    assert steps[0]["tool"] == "plan" and steps[0]["plan"][1] == {"step": "Fix", "state": "doing"}
    saved = json.loads(session.save(home.parent / "t.json").read_text())
    assert saved["plan"] == box.plan_steps and saved["web"] == [] and saved["helpers"] == []


# ---- the helper

def test_a_helper_reads_in_its_own_conversation_and_only_its_answer_comes_back(home):
    project, work = _work(home)
    (work / "app.py").write_text("def greet():\n    return 'changed in the working copy'\n", encoding="utf-8")
    script = Script(
        _reply(calls=[_call("ask_helper", {"question": "What does greet() in app.py return?"}, "h1")]),
        # the helper's own conversation
        _reply(calls=[_call("read", {"path": str(project / "app.py")}, "r1")]),
        _reply("It returns 'changed in the working copy' (app.py:2)."),
        # back in the main conversation
        _reply("greet returns the changed text."),
    )
    steps: list[dict] = []
    session = runner.build_session(project=project, workdir=work, run_tmp=home.parent / "t", chat=script,
                                   context_chars=100_000, home=home, on_step=steps.append)
    run = session.ask("what does greet return?")
    assert run.answer == "greet returns the changed text." and (run.steps, run.tool_calls) == (2, 1)
    # the helper started clean: its own prompt, the bare question, no write tools and no helper of its own
    helper_first = script.sent[1]
    assert [message["role"] for message in helper_first] == ["system", "user"]
    assert "You are a helper for Nicoder" in helper_first[0]["content"] and str(work) in helper_first[0]["content"]
    assert helper_first[1]["content"] == "What does greet() in app.py return?"
    assert script.tools[1] == ["list", "glob", "grep", "read", "bash", "web_fetch"]
    # only the answer reached the main conversation, not the file it read
    back = script.sent[3][-1]
    assert back["role"] == "tool" and back["name"] == "ask_helper"
    assert back["content"] == ("The helper's answer, after reading 1 file:\n\n"
                               "It returns 'changed in the working copy' (app.py:2).")
    assert not any("def greet" in str(message.get("content")) for message in script.sent[3])
    # its calls, cost and reads are counted with the request
    assert len(session.calls_log) == 4 and [row.get("helper", False) for row in session.calls_log] == [
        False, True, True, False]
    assert session.cost_usd == 0.004
    assert session.toolbox.read_paths == ["app.py"]
    assert session.helpers[0]["question"].startswith("What does greet()") and session.helpers[0]["steps"] == 2
    shown = [(step.get("tool"), bool(step.get("helper")), bool(step.get("running"))) for step in steps]
    assert shown == [("ask_helper", False, True), ("read", True, False), ("ask_helper", False, False)]


def test_a_helper_cannot_change_the_working_copy(home):
    project, work = _work(home)
    script = Script(
        _reply(calls=[_call("ask_helper", {"question": "Try to change app.py"})]),
        _reply(calls=[_call("write", {"path": "app.py", "content": "x"}), _call("edit", {
            "path": "app.py", "old_string": "hi", "new_string": "yo"}), _call("plan", {"steps": ["a"]}),
            _call("ask_helper", {"question": "again"})]),
        _reply("I could not change anything."),
        _reply("Nothing changed."),
    )
    session = runner.build_session(project=project, workdir=work, run_tmp=home.parent / "t", chat=script,
                                   context_chars=100_000, home=home)
    session.ask("go")
    refusals = [message["content"] for message in session.helpers[0]["messages"] if message["role"] == "tool"]
    assert len(refusals) == 4 and all("There is no tool named" in text for text in refusals)
    assert (work / "app.py").read_text() == "def greet():\n    return 'hi'\n"
    assert session.toolbox.edits == 0


@darwin_only
def test_a_helpers_commands_cannot_write_into_the_working_copy(home):
    project, work = _work(home)
    box = ToolBox(AccessPolicy(home=home, workdir=work, project=project), cwd=work, run_tmp=home.parent / "t",
                  read_only=True)
    assert not box.can_write and "write" not in box.names
    result = box.call("bash", {"command": f"echo x > {work}/made.txt; cat app.py"})
    assert "def greet" in result.text and not (work / "made.txt").exists()
    assert "read-only" in box.schemas()[box.names.index("bash")]["function"]["description"]


def test_helper_questions_are_limited_and_failures_are_plain(home):
    project, work = _work(home)
    box = ToolBox(AccessPolicy(home=home, workdir=work, project=project), cwd=work, run_tmp=home.parent / "t")
    assert not box.call("ask_helper", {"question": "x"}).ok  # not offered without a runner
    asked: list[str] = []

    def helper(question):
        asked.append(question)
        return box.call("read", {"path": "app.py"})

    box.helper = helper
    for _ in range(HELPER_CALLS):
        assert box.call("ask_helper", {"question": "q"}).ok
    over = box.call("ask_helper", {"question": "q"})
    assert not over.ok and "Look it up yourself" in over.text and len(asked) == HELPER_CALLS
    assert not box.call("ask_helper", {"question": "  "}).ok

    def failing(messages, tools):
        raise RuntimeError("provider down")

    session = AgentSession(chat=failing, toolbox=ToolBox(AccessPolicy(home=home), cwd=home, run_tmp=home.parent / "u"),
                           system="s")
    runner.attach_helper(session, home=home)
    result = session.toolbox.call("ask_helper", {"question": "anything"})
    assert not result.ok and result.text == "The helper could not answer: provider down"


def test_research_tools_pause_with_commands_when_nothing_was_written(home):
    """The second 'you changed nothing' note pauses commands; the web and a helper are paused with them."""
    box = _build_box(home, web_fetch=True, web_search=True)
    box.helper = lambda question: (_ for _ in ()).throw(AssertionError("the helper must not run"))
    looking = [_reply(calls=[_call("list", {"path": "."})]) for _ in range(24)]
    script = Script(*looking, _reply(calls=[
        _call("web_search", {"query": "x"}), _call("web_fetch", {"url": "https://e.test"}),
        _call("ask_helper", {"question": "x"}), _call("bash", {"command": "ls"}), _call("list", {"path": "."}),
    ]), _reply("Done."))
    session = AgentSession(chat=script, toolbox=box, system="s")
    session.ask("write the file", max_steps=40)
    last = [message for message in session.messages if message["role"] == "tool"][-5:]
    assert [message["content"].startswith("Not run: commands are paused") for message in last] == [
        True, True, True, True, False]
    assert box.web_calls == []


# ---- the syntax check after an edit

def test_json_and_toml_are_checked_without_running_anything():
    def run(command: str, timeout: float) -> CommandResult:
        raise AssertionError("no command is needed")

    assert syntax.check(Path("a.json"), '{"a": 1,}', run=run).startswith("line 1: ")
    assert syntax.check(Path("a.json"), '{"a": 1}', run=run) == ""
    assert syntax.check(Path("tsconfig.json"), '{"a": 1,} // fine here', run=run) == ""
    assert syntax.check(Path("settings.json"), '{\n  // a comment\n  "a": 1\n}', run=run) == ""
    assert "line 1" in syntax.check(Path("pyproject.toml"), "[tool\nx = 1\n", run=run)
    assert syntax.check(Path("pyproject.toml"), "[tool]\nx = 1\n", run=run) == ""
    assert syntax.check(Path("notes.md"), "{{{", run=run) == ""
    assert syntax.check(Path("a.py"), "def (", run=None) == ""  # no sandbox: nothing is claimed


def test_a_checker_that_fails_in_its_own_way_says_nothing():
    for result in (
        CommandResult(exit_code=None, output="", seconds=15, timed_out=True),
        CommandResult(exit_code=127, output="bash: python3: command not found", seconds=0.1),
        CommandResult(exit_code=1, output="Traceback (most recent call last): ...", seconds=0.1),
        CommandResult(exit_code=0, output="line 3: looks like an error but the check passed", seconds=0.1),
    ):
        assert syntax.check(Path("a.py"), "x = 1\n", run=lambda command, timeout, r=result: r) == ""

    def broken(command: str, timeout: float) -> CommandResult:
        raise OSError("no sandbox today")

    assert syntax.check(Path("a.py"), "x = 1\n", run=broken) == ""


@darwin_only
@pytest.mark.parametrize(("name", "bad", "good", "line"), [
    ("a.py", "def f(:\n    pass\n", "def f():\n    pass\n", 1),
    ("a.mjs", "export const a = {;\n", "export const a = {};\n", 1),
    ("run.sh", "#!/bin/bash\nif true; then\n  echo x\n", "#!/bin/bash\nif true; then\n  echo x\nfi\n", 4),
])
def test_write_and_edit_say_when_they_left_a_syntax_error(home, name, bad, good, line):
    box = _build_box(home)
    wrote = box.call("write", {"path": name, "content": bad})
    assert wrote.ok and f"\nSyntax error in {name} now, line {line}: " in wrote.text, wrote.text
    assert wrote.text.endswith("Fix it before going on.")
    fixed = box.call("write", {"path": name, "content": good})
    assert fixed.text == f"Replaced {name} ({len(good.splitlines())} lines)."


@darwin_only
def test_an_edit_that_breaks_python_is_reported_with_its_line(home):
    box = _build_box(home)
    broke = box.call("edit", {"path": "app.py", "old_string": "    return 'hi'", "new_string": "    return 'hi"})
    assert "Edited app.py (1 replacement).\nSyntax error in app.py now, line 2: " \
        in broke.text
    mended = box.call("edit", {"path": "app.py", "old_string": "return 'hi", "new_string": "return 'hi'"})
    assert mended.text == "Edited app.py (1 replacement)."
    assert not list((home / ".local/share/lc/work").rglob("__pycache__"))  # the check leaves nothing behind


@darwin_only
def test_swift_is_checked_when_the_compiler_is_there(home):
    import shutil

    if shutil.which("xcrun") is None:
        pytest.skip("no Swift compiler on this machine")
    box = _build_box(home)
    good = box.call("write", {"path": "A.swift", "content": "struct A {\n    let n = 1\n}\n"})
    bad = box.call("write", {"path": "A.swift", "content": "struct A {\n    let n = 1\n"})
    if "Syntax error" not in bad.text:
        pytest.skip("swiftc does not run in this sandbox")
    assert "Syntax error" not in good.text and "line 3: expected '}' in struct" in bad.text
