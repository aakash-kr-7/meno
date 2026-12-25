"""Every test gets its own project in a temporary folder. Nothing outside it is read or written."""

import subprocess

import pytest

from meno.store import Project

DB = """\
import sqlite3


def connect(path):
    db = sqlite3.connect(path)
    db.execute("PRAGMA journal_mode=WAL")
    return db


def close(db):
    db.close()
"""


@pytest.fixture(autouse=True)
def alone(monkeypatch, tmp_path_factory):
    home = tmp_path_factory.mktemp("home")
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(home))
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(home / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


@pytest.fixture
def root(tmp_path):
    """A git project whose path has a space in it."""
    root = tmp_path / "my project"
    (root / "src").mkdir(parents=True)
    (root / "src" / "db.py").write_text(DB, "utf-8")
    (root / ".gitignore").write_text(".env\n", "utf-8")
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "test@example.com")
    git(root, "config", "user.name", "test")
    return root


@pytest.fixture
def p(root):
    return Project(root)


def git(root, *args):
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def sqlite(p, **more):
    """The memory most tests start from."""
    args = {
        "cues": ["which database do we use", "where is data stored"],
        "evidence": ["src/db.py:4-7"],
        "by": "test",
        **more,
    }
    return p.remember("decision", "Use SQLite for storage", "One file, no server. Postgres was too much.", **args)[0]
