"""What reaches an agent that did not ask."""

import json

import pytest
from conftest import sqlite

from meno import hooks
from meno.store import Project


def fire(p, event, client="claude", session="s1", **data):
    out = hooks.run(client, event, json.dumps({"cwd": str(p.root), "session_id": session, **data}))
    if not out:
        return ""
    data = json.loads(out)
    return data["additionalContext"] if client == "copilot" else data["hookSpecificOutput"]["additionalContext"]


def test_session_start_lists_what_is_known(p):
    assert fire(p, "session") == ""
    m = sqlite(p)
    text = fire(p, "session", source="startup")
    assert m.id in text and "Use SQLite" in text and "Postgres was too much" not in text


def test_a_relevant_prompt_gets_the_memory_once_per_session(p):
    sqlite(p)
    fire(p, "session", source="startup")
    assert "Postgres was too much" in fire(p, "prompt", prompt="which database do we use for storage?")
    assert fire(p, "prompt", prompt="which database do we use for storage?") == ""
    assert fire(p, "prompt", session="s2", prompt="which database do we use for storage?")
    fire(p, "session", source="compact")
    assert fire(p, "prompt", prompt="which database do we use for storage?")


def test_an_irrelevant_prompt_gets_nothing(p):
    sqlite(p)
    assert fire(p, "prompt", prompt="fix the typo in the footer") == ""


def test_resuming_does_not_repeat_the_index(p):
    sqlite(p)
    fire(p, "session", source="startup")
    fire(p, "prompt", prompt="which database do we use for storage?")
    assert fire(p, "session", source="resume") == ""
    assert fire(p, "prompt", prompt="which database do we use for storage?") == ""


def test_reading_a_file_brings_its_memory_and_breaking_it_asks_for_a_decision(p):
    sqlite(p)
    file = p.root / "src" / "db.py"
    assert "memory about this file" in fire(p, "tool", tool_name="Read", tool_input={"file_path": str(file)})
    assert fire(p, "tool", tool_name="Read", tool_input={"file_path": str(file)}) == ""
    file.write_text(file.read_text("utf-8").replace("sqlite3.connect", "psycopg.connect"), "utf-8")
    text = fire(p, "tool", tool_name="Edit", tool_input={"file_path": str(file)})
    assert "has changed" in text and "meno_confirm" in text
    assert fire(p, "tool", tool_name="Edit", tool_input={"file_path": str(file)}) == ""


def test_codex_patches_and_copilot_arguments_are_understood(p):
    sqlite(p)
    patch = "*** Begin Patch\n*** Update File: src/db.py\n@@\n-a\n+b\n*** End Patch"
    assert fire(p, "tool", client="codex", tool_name="apply_patch", tool_input={"command": patch})
    assert fire(p, "tool", client="copilot", toolName="view", toolArgs=json.dumps({"path": "src/db.py"}))


@pytest.mark.parametrize(
    "stdin", ["", "not json", "[]", '{"cwd": 5}', '{"cwd": "/does/not/exist"}', '{"prompt": null}']
)
@pytest.mark.parametrize("event", ["session", "prompt", "tool"])
def test_bad_input_never_breaks_the_agent(p, monkeypatch, stdin, event):
    sqlite(p)
    monkeypatch.chdir(p.root)
    out = hooks.run("claude", event, stdin)
    assert out == "" or json.loads(out)


def test_a_failure_is_silent_and_written_down(p, monkeypatch):
    sqlite(p)
    monkeypatch.setattr(Project, "recall", lambda *a, **k: 1 / 0)
    assert fire(p, "prompt", prompt="database") == ""
    assert "ZeroDivisionError" in hooks.log_file(p).read_text("utf-8")


def test_the_index_stays_small(p):
    for n in range(40):
        p.remember("fact", f"alpha{n} beta{n} " + "x" * 90, f"gamma{n}", separate_from=list(p.memories))
    text = fire(p, "session", source="startup")
    assert len(text) < 4000 and "20 more" in text
