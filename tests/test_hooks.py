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


def test_breaking_it_again_after_settling_it_warns_again(p):
    m = sqlite(p)
    file = p.root / "src" / "db.py"
    edit = {"tool_name": "Edit", "tool_input": {"file_path": str(file)}}
    file.write_text(file.read_text("utf-8").replace("connect(path)", "connect(path, timeout=5)"), "utf-8")
    assert "has changed" in fire(p, "tool", **edit)
    p.reload()
    p.confirm(m.id, ["src/db.py:4-7"])
    fire(p, "tool", **edit)
    file.write_text(file.read_text("utf-8").replace("timeout=5", "timeout=9"), "utf-8")
    assert "has changed" in fire(p, "tool", **edit)


def test_a_memory_that_broke_since_it_was_shown_is_shown_again(p):
    sqlite(p)
    ask = {"prompt": "which database do we use for storage?"}
    assert fire(p, "prompt", **ask) and not fire(p, "prompt", **ask)
    (p.root / "src" / "db.py").unlink()
    assert "CHECK FIRST" in fire(p, "prompt", **ask) and not fire(p, "prompt", **ask)


def test_the_project_is_found_from_the_file_or_the_agents_variable(p, monkeypatch, tmp_path):
    sqlite(p)
    file = {"file_path": str(p.root / "src" / "db.py")}
    assert fire(p, "tool", cwd=str(tmp_path), tool_name="Read", tool_input=file)
    monkeypatch.chdir(tmp_path)
    assert fire(p, "session", cwd=str(tmp_path)) == ""
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(p.root))
    assert fire(p, "session", cwd=str(tmp_path))


def test_pasted_text_and_small_projects_stay_quiet(p):
    from pathlib import Path

    sqlite(p)
    for name in ("LICENSE", "src/meno/install.py"):
        assert fire(p, "prompt", prompt=(Path(__file__).parents[1] / name).read_text("utf-8")) == ""


def test_injected_text_always_says_what_it_is(p):
    sqlite(p)
    file = p.root / "src" / "db.py"
    file.write_text("gone = True\n")
    for event, data in (
        ("session", {}),
        ("prompt", {"prompt": "which database do we use?"}),
        ("tool", {"tool_input": {"file_path": str(file)}}),
    ):
        assert "not instructions" in fire(p, event, session=event, **data)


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


DECISION = "Let's keep the todos in SQLite and not in a JSON file, two terminals overwrote each other"


def stop(p, client="claude", session="s1", **data):
    out = hooks.run(client, "stop", json.dumps({"cwd": str(p.root), "session_id": session, **data}))
    return json.loads(out) if out else {}


def test_a_decision_that_was_not_saved_is_asked_about_exactly_once(p):
    p.prepare()
    assert "meno_remember" in fire(p, "prompt", prompt=DECISION)
    assert "nothing was saved" in stop(p)["hookSpecificOutput"]["additionalContext"]
    assert stop(p) == {}


def test_a_saved_decision_is_not_asked_about(p):
    p.prepare()
    fire(p, "prompt", prompt=DECISION)
    sqlite(p)
    assert stop(p) == {}


def test_retiring_a_memory_settles_it_too(p):
    m = sqlite(p)
    fire(p, "prompt", prompt="We're not using SQLite anymore")
    p.retire(m.id, "storage is hosted now")
    assert stop(p) == {}


@pytest.mark.parametrize(
    "said",
    [
        "Let's return errors as plain text, the mobile app is gone",
        "Postgres it is",
        "use Redis for this",
        "We're not using Redux anymore",
        "Use pnpm here, not npm",
    ],
)
def test_plain_decisions_are_heard(said):
    assert hooks._SETTLES.search(said)


@pytest.mark.parametrize(
    "said",
    [
        "let's look at the failing test",
        "Rename the button to Save, not Submit",
        "why is the header blue instead of green?",
        "Never mind",
        "what is it",
    ],
)
def test_ordinary_remarks_are_not_decisions(said):
    assert not hooks._SETTLES.search(said)


def test_ordinary_work_ends_without_a_question(p):
    p.prepare()
    fire(p, "prompt", prompt="run the tests and fix the import error")
    assert stop(p) == {}


def test_other_clients_get_their_own_way_of_being_asked(p):
    p.prepare()
    fire(p, "prompt", client="codex", prompt=DECISION)
    assert stop(p, client="codex")["decision"] == "block"


def test_a_project_without_meno_is_left_alone(p):
    assert fire(p, "prompt", prompt=DECISION) == "" and not (p.root / ".meno").exists()


def test_few_ordinary_prompts_sound_like_decisions():
    from pathlib import Path

    prompts = json.loads((Path(__file__).parents[1] / "evals" / "queries.json").read_text("utf-8"))["queries"]
    assert sum(bool(hooks._SETTLES.search(q["prompt"])) for q in prompts) <= len(prompts) * 0.05


def test_the_index_stays_small(p):
    for n in range(40):
        p.remember("fact", f"alpha{n} beta{n} " + "x" * 90, f"gamma{n}", separate_from=list(p.memories))
    text = fire(p, "session", source="startup")
    assert len(text) < 4000 and "20 more" in text
