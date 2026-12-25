"""What MENO believes, and when it stops believing it."""

import subprocess
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import DB, git, sqlite

from meno.memory import Refused
from meno.store import NoProject, Project, SameSubject, find_root


def titles(p, query, **kw):
    return [h.memory.title for h in p.recall(query, **kw)]


def test_a_second_client_sees_what_the_first_one_stored(p, root):
    sqlite(p)
    assert titles(Project(root / "src"), "which database should I use?") == ["Use SQLite for storage"]


def test_nothing_relevant_returns_nothing(p):
    sqlite(p)
    for q in ("rename this variable", "center the login button", "write a docstring", "", "???", "the of and"):
        assert titles(p, q) == []


def test_names_match_however_they_are_capitalised(p):
    p.remember("decision", "Expose GraphQL through parseHTTPUrl", "One endpoint.")
    for q in ("graphql endpoint", "GRAPHQL endpoint", "parse url endpoint", "parseHTTPUrl"):
        assert titles(p, q), q


def test_a_newer_decision_takes_over_and_old_words_lead_to_it(p):
    old = p.remember("decision", "Use Postgres for storage", "Needs concurrent writers.", cues=["which database"])[0]
    new = p.remember("decision", "Use SQLite for storage", "One file is enough.", replaces=[old.id])[0]
    assert [h.memory.id for h in p.recall("postgres")] == [new.id]
    assert p.recall("postgres")[0].via.id == old.id
    assert p.status(p.get(old.id)).state == "replaced"
    assert old.id not in [m.id for m in p.current()]


def test_the_same_subject_is_not_saved_until_the_writer_decides(p):
    old = sqlite(p)
    change = ("decision", "Use Postgres for storage", "Several writers now, one SQLite file locks.")
    with pytest.raises(SameSubject) as e:
        p.remember(*change)
    assert [m.id for m in e.value.similar] == [old.id]
    assert len(p.memories) == 1
    assert p.remember(*change, separate_from=[old.id])[1]


def test_saving_the_same_thing_twice_keeps_one(p):
    first = sqlite(p)
    assert sqlite(p).id == first.id
    assert len(list(p.dir.glob("*.md"))) == 1


def test_replacing_something_already_replaced_points_at_the_newest(p):
    a = sqlite(p)
    b = p.remember("decision", "Use Postgres", "Writers.", replaces=[a.id])[0]
    with pytest.raises(Refused, match=b.id):
        p.remember("decision", "Use DuckDB", "Analytics.", replaces=[a.id])


# --- code changes ----------------------------------------------------------


def problems(p):
    return [state for _, state in p.status(p.current()[0]).problems]


def edit(p, change):
    f = p.root / "src" / "db.py"
    f.write_text(change(f.read_text("utf-8")), "utf-8")
    p.reload()


def test_changing_the_quoted_lines_flags_the_memory(p):
    sqlite(p)
    assert problems(p) == []
    edit(p, lambda s: s.replace("sqlite3.connect(path)", "psycopg.connect(path)"))
    assert problems(p) == ["changed"]


@pytest.mark.parametrize(
    "harmless",
    [
        lambda s: "# a new header\n\n" + s,
        lambda s: s.replace("db.close()", "db.commit()\n    db.close()"),
        lambda s: s.replace("    ", "\t"),
        lambda s: s.replace("    return db", "\n    return db"),
    ],
)
def test_edits_elsewhere_do_not_flag_it(p, harmless):
    sqlite(p)
    edit(p, harmless)
    assert problems(p) == []


def test_line_endings_do_not_matter(p):
    m = sqlite(p, evidence=["src/db.py", "src/db.py:4-7"])
    (p.root / "src" / "db.py").write_bytes(DB.replace("\n", "\r\n").encode())
    p.reload()
    assert p.status(p.get(m.id)).problems == []


def test_a_deleted_file_flags_it(p):
    sqlite(p)
    (p.root / "src" / "db.py").unlink()
    p.reload()
    assert problems(p) == ["missing"]


def test_confirm_needs_the_new_lines_and_then_clears_the_flag(p):
    m = sqlite(p)
    edit(p, lambda s: s.replace("sqlite3.connect(path)", "sqlite3.connect(path, timeout=5)"))
    with pytest.raises(Refused, match="Pass evidence"):
        p.confirm(m.id)
    assert p.confirm(m.id, ["src/db.py:4-7"]).confirmed
    assert problems(p) == []


def test_confirm_without_lines_works_for_whole_file_evidence(p):
    m = sqlite(p, evidence=["src/db.py"])
    edit(p, lambda s: s + "\nx = 1\n")
    assert problems(p) == ["changed"]
    p.confirm(m.id)
    assert problems(p) == []


def test_retired_is_gone_from_recall_but_not_from_history(p):
    m = sqlite(p)
    p.retire(m.id, "storage moved to a hosted service")
    assert p.recall("database") == [] and "hosted service" in p.get(m.id).retired


# --- git -------------------------------------------------------------------


def commit(p, message):
    git(p.root, "add", "-A")
    git(p.root, "commit", "-q", "-m", message)


def test_an_old_branch_has_its_old_decisions(p):
    old = sqlite(p)
    commit(p, "sqlite")
    git(p.root, "switch", "-q", "-c", "next")
    p.remember("decision", "Use Postgres for storage", "Writers.", replaces=[old.id])
    commit(p, "postgres")
    assert titles(p, "which database") == ["Use Postgres for storage"]
    git(p.root, "switch", "-q", "main")
    p.reload()
    assert titles(p, "which database") == ["Use SQLite for storage"]


def test_two_branches_that_replace_the_same_decision_merge_and_are_contested(p):
    old = sqlite(p)
    commit(p, "base")
    for branch, title in (("a", "Use Postgres for storage"), ("b", "Use DuckDB for storage")):
        git(p.root, "switch", "-q", "-c", branch, "main")
        p.reload()
        p.remember("decision", title, "Because.", replaces=[old.id])
        commit(p, title)
    git(p.root, "merge", "-q", "--no-edit", "a")
    p.reload()
    assert len(p.flagged()) == 2 and all(p.status(m).contested_by for m in p.current())
    keep, drop = p.current()
    p.remember("decision", "Use Postgres, settled", "Agreed.", replaces=[keep.id, drop.id])
    assert len(p.current()) == 1 and p.flagged() == []


# --- refusals --------------------------------------------------------------


@pytest.mark.parametrize(
    "secret",
    [
        "postgres://admin:hunter2hunter@db.internal/app",
        "AKIAIOSFODNN7EXAMPLQ",
        'password = "correct-horse-battery"',
        "sk-proj-abcdefghijklmnopqrstuvwxyz",
    ],
)
def test_credentials_are_refused_and_not_repeated(p, secret):
    with pytest.raises(Refused) as e:
        p.remember("fact", "How to connect", f"Use {secret} for it.")
    assert secret not in str(e.value) and not p.memories


def test_credentials_in_quoted_code_are_refused(p):
    (p.root / "src" / "conf.py").write_text('API_KEY = "a8f3b2c1d4e5f6a7b8c9"\n', "utf-8")
    with pytest.raises(Refused, match="secret"):
        sqlite(p, evidence=["src/conf.py:1"])


@pytest.mark.parametrize(
    "spec", ["../outside.txt:1-2", "nope.py", "src", "src/db.py:90-95", "src/db.py:7-4", "src/db.py:3"]
)
def test_evidence_must_be_real_lines_in_the_project(p, spec):
    (p.root.parent / "outside.txt").write_text("private text here\nmore of it\n", "utf-8")
    with pytest.raises(Refused):
        sqlite(p, evidence=[spec])


def test_evidence_from_ignored_files_is_refused(p):
    (p.root / ".env").write_text("SOME_SETTING=value\n", "utf-8")
    with pytest.raises(Refused, match="ignored by git"):
        sqlite(p, evidence=[".env"])


def test_a_hostile_memory_cannot_read_outside_the_project(p):
    m = sqlite(p)
    (p.root.parent / "outside.txt").write_text("private text here\n", "utf-8")
    m.file.write_text(m.file.read_text("utf-8").replace("src/db.py", "../outside.txt"), "utf-8")
    p.reload()
    assert problems(p) == ["missing"]


# --- hand edits ------------------------------------------------------------


def test_one_broken_file_does_not_hide_the_others(p):
    sqlite(p)
    (p.dir / "bad.md").write_text("hello", "utf-8")
    (p.dir / "binary.md").write_bytes(b"\xff\xfe\x00")
    p.reload()
    assert len(p.current()) == 1 and len(p.broken) == 2


def test_a_circle_of_replaces_leaves_the_newest_visible(p):
    a = sqlite(p)
    b = p.remember("decision", "Use Postgres", "Writers.", replaces=[a.id])[0]
    a.file.write_text(a.file.read_text("utf-8").replace("cues = [", f'replaces = ["{b.id}"]\ncues = [', 1), "utf-8")
    p.reload()
    assert len(p.current()) == 1 and p._cycles == {a.id, b.id}


# --- finding the project ---------------------------------------------------


def test_without_git_the_meno_folder_marks_the_project(tmp_path):
    (tmp_path / "x" / "deep").mkdir(parents=True)
    with pytest.raises(NoProject, match="meno setup"):
        find_root(tmp_path / "x")
    (tmp_path / "x" / ".meno" / "memory").mkdir(parents=True)
    assert find_root(tmp_path / "x" / "deep") == (tmp_path / "x").resolve()


def test_many_writers_at_once_lose_nothing(root):
    def write(n):
        ids = []
        for _ in range(4):
            q = Project(root)
            m, _ = q.remember(
                "fact", f"zeta{n} omicron{len(ids)}", f"kappa{n}x{len(ids)}", separate_from=list(q.memories)
            )
            ids.append(m.id)
        return ids

    with ThreadPoolExecutor(6) as pool:
        ids = [i for r in pool.map(write, range(6)) for i in r]
    p = Project(root)
    assert set(ids) == set(p.memories) and not p.broken
    assert not list(p.dir.glob(".tmp*"))


def test_local_state_is_ignored_by_git_and_memory_is_not(p):
    sqlite(p)
    (p.local).mkdir()
    (p.local / "x").write_text("x")
    out = subprocess.run(["git", "status", "--short", "-uall"], cwd=p.root, capture_output=True, text=True).stdout
    assert ".meno/memory/" in out and "local" not in out
