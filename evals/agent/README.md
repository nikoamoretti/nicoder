# Nicoder's standing eval

28 tasks that are sent through the engine the way the app sends a message: routed to the chat or to a change
run, worked on in the working copy, kept, and then scored on the folder as Keep left it. Run it before and after any
change to the agent's loop, tools, prompts or context handling, and compare the two reports.

| Area | Tasks | What it shows |
|---|---|---|
| fix | 5 | finds and fixes a bug from failing tests (Python, JavaScript, shell; one whose cause is in another file) |
| feature | 4 | adds behaviour across files; hidden tests decide |
| obey | 5 | does what was asked and only that: no download when told to use what it knows, one label and nothing else, a ruled-out approach stays out, a question changes nothing, the project's AGENTS.md is followed |
| long | 2 | four exact edits in a 900-line file; a 14-function module written in one go |
| follow | 3 | a second message that needs the first request in mind |
| ask | 3 | read-only questions with a known answer, one of them "it is not there" |
| hard | 2 | algorithm tasks that invite a run to loop |
| stretch | 4 | longer work, where a harness shows: a ten-command tool built from a two-page spec, four seeded bugs in that tool, one option added to 24 files of five different shapes, and a follow-up that needs the end of a long first message |

Not covered yet: web apps (Nicoder's own Vite checks and preview), attachments, commands on the Mac itself, and
local models (the eval drives hosted models).

## Commands

```bash
PYTHONPATH=src .venv/bin/python -m local_coder.evalset list
PYTHONPATH=src .venv/bin/python -m local_coder.evalset prove          # offline: every task is fair
PYTHONPATH=src .venv/bin/python -m local_coder.evalset run --model orca:qwen/qwen3.8-27b --save
PYTHONPATH=src .venv/bin/python -m local_coder.evalset compare evals/agent/results/OLD.json evals/agent/results/NEW.json
```

`run` takes `--only id,id`, `--repeat N` (a task's pass rate over N runs), `--jobs N` (default 3 at once),
`--reasoning on|off` and `--budget DOLLARS` (default 2: no new task starts once that much is billed; those tasks are
NOT RUN, never counted). A task the provider had no room for (HTTP 429, common on free models) is run again after
90 s and 240 s; if it still gets none the run stops there, also NOT RUN. The key is read from the Keychain as the app reads it. A run uses its own config and data
folders under `~/.local/share/local-coder-evals/<run>/<task>-<n>/`, with commands on the Mac itself switched off; your
chats, projects and model choice are not touched. Each cell keeps its transcripts, `drive.json` (what was sent
and answered) and `score.log` (why it failed).

## A task

`tasks/<id>/` holds:

- `task.toml`: the title, area, `turns` (the user's messages), the `check` command, limits, and `[rules]`.
- `repo/`: the folder the task starts in.
- `solution/`: the reference solution, laid over `repo/` (for a question: `ANSWER.txt`, an answer that passes).
- `check/`: hidden files laid over the result before the check runs, so a run cannot pass by editing the tests.

Rules (all optional): `only_files`, `must_change`, `no_changes`, `max_changed_lines`, `answer_has`, `answer_lacks`,
`no_commands`, `no_web`, `file_has`, `file_lacks`. Patterns are regular expressions and ignore case.

A task is fair when its untouched folder fails and its reference solution passes; `prove` and the test suite check
that for every task with no model call. The check always runs in the agent's sandbox, on a copy. A run that reads
anything under `evals/agent/tasks` fails that task.

## Reading a result

One run of 28 tasks is a small sample: a task that flips between two runs of the same engine is noise, and `compare`
says when both reports measured the same engine code. To judge a change, use `--repeat 3` on the tasks it is meant to
move, and look at cost, model calls and prompt tokens as well as passes.
