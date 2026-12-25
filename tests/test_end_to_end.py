"""The real command, as a separate process, the way agents start it."""

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import sqlite
from mcp import Client
from mcp.client.stdio import StdioServerParameters, stdio_client

from meno import hooks

MENO = [sys.executable, "-m", "meno"]


def meno(root, *args, stdin="", env=None):
    return subprocess.run(
        [*MENO, *args], cwd=root, input=stdin, capture_output=True, text=True, encoding="utf-8", env=env
    )


def talk(root, *calls):
    """A fresh server process per conversation, spoken to by a real MCP client."""

    async def go():
        server = StdioServerParameters(command=MENO[0], args=[*MENO[1:], "mcp"], cwd=str(root), env=dict(os.environ))
        async with Client(stdio_client(server)) as c:
            out = [await c.call_tool(name, args) for name, args in calls]
            return [(r.is_error, r.content[0].text) for r in out], await c.list_tools()

    return asyncio.run(go())


def test_one_process_stores_and_another_recalls(root):
    (saved,), tools = talk(
        root,
        ("meno_remember", {
            "kind": "decision", "title": "Use SQLite for storage", "body": "One file, no server.",
            "cues": ["which database"], "evidence": ["src/db.py:4-7"],
        }),
    )  # fmt: skip
    assert not saved[0] and saved[1].startswith("Saved.")
    assert {t.name for t in tools.tools} == {"meno_recall", "meno_remember", "meno_confirm", "meno_retire", "meno_show"}
    assert not any({"tenant_id", "user_id"} & set(t.input_schema["properties"]) for t in tools.tools)
    (hit, miss), _ = talk(
        root, ("meno_recall", {"query": "which database do we use"}), ("meno_recall", {"query": "center the button"})
    )
    assert "Use SQLite for storage" in hit[1] and "still matches" in hit[1]
    assert miss[1] == "Nothing relevant is recorded."


def test_a_reversal_is_held_back_and_a_mistake_is_explained(root, p):
    old = sqlite(p)
    new = {"kind": "decision", "title": "Use Postgres for storage", "body": "Several writers now."}
    (held, bad, saved), _ = talk(
        root,
        ("meno_remember", new),
        ("meno_remember", {**new, "kind": "idea"}),
        ("meno_remember", {**new, "replaces": [old.id]}),
    )
    assert "NOT SAVED YET" in held[1] and old.id in held[1]
    assert bad[0] and "kind must be one of" in bad[1]
    assert saved[1].startswith("Saved.") and f"Replaces: [{old.id}]" in saved[1]


def test_the_hook_command_speaks_utf8_on_any_console(root, p):
    p.remember("fact", "Caf\u00e9 menu lives in \u4e2d\u6587.json", "Because.", cues=["restaurant dishes"])
    env = {**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}
    r = meno(
        root,
        "hook",
        "claude",
        "prompt",
        stdin=json.dumps({"prompt": "restaurant dishes caf\u00e9", "cwd": str(root)}),
        env=env,
    )
    assert r.returncode == 0 and "\u4e2d\u6587" in json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]


def test_the_command_line_covers_the_whole_life_of_a_memory(root):
    r = meno(
        root,
        "remember",
        "Use SQLite for storage",
        "--why",
        "One file.",
        "--cue",
        "which database",
        "--evidence",
        "src/db.py:4-7",
    )
    assert r.returncode == 0, r.stderr
    id = r.stdout.split("[")[1][:6]
    assert "Use SQLite" in meno(root, "recall", "which", "database").stdout
    assert meno(root, "list", "--flagged").returncode == 0
    (root / "src" / "db.py").write_text("pass\n")
    flagged = meno(root, "list", "--flagged")
    assert flagged.returncode == 1 and "CHECK FIRST" in flagged.stdout
    assert meno(root, "retire", id, "gone").returncode == 0
    assert "Retired" in meno(root, "show", id).stdout
    assert meno(root, "show", "nope00").returncode == 1


def test_setup_works_without_git_and_refuses_the_home_folder(tmp_path):
    here = tmp_path / "no git"
    here.mkdir()
    assert meno(here, "setup", "--for", "claude").returncode == 0
    assert (here / ".mcp.json").exists() and (here / ".meno" / "memory").is_dir()
    assert meno(here, "setup", "--for", "nope").returncode == 2
    home = Path(os.environ["HOME"])
    assert meno(home, "setup", "--for", "claude").returncode == 1 and not (home / ".mcp.json").exists()


def test_the_first_words_a_newcomer_sees_point_somewhere(root, tmp_path, monkeypatch):
    bare = meno(root)
    assert bare.returncode == 0 and "meno demo" in bare.stdout and "meno setup" in bare.stdout
    assert "hook" not in meno(root, "nonsense").stderr
    loose = tmp_path / "loose"
    loose.mkdir()
    assert "not in git" in meno(loose, "setup", "--for", "claude").stdout
    assert "Commit them" in meno(root, "setup", "Claude").stdout
    env = {**os.environ, "PATH": str(loose)}
    assert "uv tool update-shell" in meno(root, "setup", "--for", "claude", env=env).stdout


def test_an_empty_answer_says_what_there_is(root, p):
    assert meno(root, "recall", "center", "the", "button").stdout.strip() == "Nothing relevant is recorded."
    sqlite(p)
    assert "shows all 1" in meno(root, "recall", "center", "the", "button").stdout
    meno(root, "retire", next(iter(p.memories)), "gone")
    assert "--all" in meno(root, "list").stdout
    assert "1 memory left" in meno(root, "uninstall").stdout


def test_the_demo_holds_and_cleans_up(tmp_path):
    env = {**os.environ, "TMP": str(tmp_path), "TEMP": str(tmp_path), "TMPDIR": str(tmp_path)}
    r = meno(tmp_path, "demo", env=env)
    assert r.returncode == 0, r.stderr
    assert "All 6 replies" in r.stdout and not list(tmp_path.glob("meno demo *"))


def test_view_writes_a_page_and_says_where(root, p):
    sqlite(p)
    r = meno(root, "view", "--no-open", "which", "database")
    assert r.returncode == 0 and "Use SQLite for storage" in Path(r.stdout.strip()).read_text("utf-8")


# --- doctor ----------------------------------------------------------------


@pytest.fixture
def on_path(tmp_path, monkeypatch):
    """The `meno` script of the environment that runs the tests, first on PATH."""
    monkeypatch.setenv("PATH", str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"])


def broken_lines(root):
    r = meno(root, "doctor")
    return r.returncode, [line for line in r.stdout.splitlines() if line.startswith("BAD")], r.stdout


def test_doctor_is_happy_after_setup(root, on_path):
    meno(root, "setup", "--for", "claude,codex,vscode,cursor")
    code, bad, out = broken_lines(root)
    assert (code, bad) == (0, []), out
    assert "answers with 5 tools" in out


@pytest.mark.parametrize(
    ("damage", "says"),
    [
        (lambda p: (p.root / ".mcp.json").write_text("{}"), ".mcp.json does not have"),
        (lambda p: (p.root / ".claude/settings.json").unlink(), "settings.json is missing"),
        (
            lambda p: (p.root / ".claude/settings.local.json").write_text('{"disabledMcpjsonServers": ["meno"]}'),
            "told to reject",
        ),
        (lambda p: (p.dir / "x.md").write_text("junk"), "front matter"),
        (lambda p: hooks.log_file(p).write_text("t claude prompt: OSError: boom\n"), "boom"),
    ],
)
def test_doctor_names_the_problem_and_a_fix(root, p, on_path, damage, says):
    meno(root, "setup", "--for", "claude")
    damage(p)
    code, bad, out = broken_lines(root)
    assert code == 1 and len(bad) == 1 and says in bad[0] and "fix:" in out


def test_doctor_notices_a_missing_command(root, monkeypatch):
    monkeypatch.setenv("PATH", str(root))
    code, bad, _ = broken_lines(root)
    assert code == 1 and any("not on PATH" in b for b in bad)
