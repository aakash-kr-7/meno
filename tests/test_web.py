"""The page that explains the ranking has to agree with the ranking."""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import sqlite

from meno import search, view
from meno.memory import Memory, find_lines

REPO = Path(__file__).parents[1]
sys.path.insert(0, str(REPO / "evals"))
from run import Fixed, load  # noqa: E402

needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def node(body: str, data: object) -> object:
    code = f"""{view.asset("rank.js")}
    const data = JSON.parse(require("fs").readFileSync(0, "utf8"));
    const rank = menoRank(data.settings);
    process.stdout.write(JSON.stringify((() => {{ {body} }})()));"""
    sent = json.dumps({"settings": view.settings(), **data})
    done = subprocess.run(["node", "-e", code], input=sent, capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def plain(m: Memory) -> dict:
    return {
        "id": m.id, "title": m.title, "body": m.body, "cues": m.cues, "replaces": m.replaces, "retired": m.retired,
        "evidence": [],
    }  # fmt: skip


@needs_node
def test_the_page_ranks_every_eval_prompt_as_python_does():
    corpus, asked = load()
    projects = {name: Fixed(items) for name, items in corpus.items()}
    memories = {name: [plain(m) for m in p.memories.values()] for name, p in projects.items()}
    prompts = [(q["project"], q["prompt"]) for q in asked["queries"]]
    # A pasted file raises the floor, and old words reach the memory that replaced them.
    prompts += [(name, (REPO / "src/meno/store.py").read_text("utf-8")) for name in projects]
    prompts += [(name, m.title) for name, p in projects.items() for m in p.memories.values()]
    got = node(
        """return data.prompts.map(([name, q]) => [data.settings.asked, data.settings.unasked].map((floor) =>
             rank.recall(data.memories[name], q, { floor }).hits.map((h) => [h.memory.id, h.score, h.via && h.via.id])));""",
        {"memories": memories, "prompts": prompts},
    )
    for (name, q), floors in zip(prompts, got, strict=True):
        for floor, theirs in zip((search.ASKED, search.UNASKED), floors, strict=True):
            ours = [(h.memory.id, h.score, h.via and h.via.id) for h in projects[name].recall(q, 5, floor)]
            assert [(i, v) for i, _, v in theirs] == [(i, v) for i, _, v in ours], q[:80]
            assert [s for _, s, _ in theirs] == pytest.approx([s for _, s, _ in ours]), q[:80]


@needs_node
def test_the_page_holds_back_the_same_reversals():
    corpus, asked = load()
    projects = {name: Fixed(items) for name, items in corpus.items()}
    cases = []
    for c in asked["conflicts"]:
        new = Memory("new", c["new"]["kind"], c["new"]["title"], c["new"]["body"], created="")
        cases.append((c["project"], new))
    got = node(
        "return data.cases.map(([ms, n]) => new rank.Index(ms).similar(n).map((m) => m.id));",
        {"cases": [([plain(m) for m in projects[name].current()], plain(new)) for name, new in cases]},
    )
    assert got == [[m.id for m in search.Index(projects[name].current()).similar(new)] for name, new in cases]


@needs_node
def test_the_page_splits_words_and_finds_lines_as_python_does():
    texts = ["parseHTTPUrl utf8Decode GraphQL", "Caf\u00e9 na\u00efve \u00dcBER", "\u4e2d\u6587\u6570\u636e db", "\u0939\u093f\u0928\u094d\u0926\u0940 text_with_under", "x\u00b2 \u2163 n\u00b0", "", "constructor toString"]  # fmt: skip
    files = [["a\n\n  b\nc\n", "b\n  c"], ["a\r\nb\r\n", "a\nb"], ["a\nb", "b\na"], ["a", ""], ["x\ny\nx\nz", "x\nz"]]
    got = node(
        "return [data.texts.map((t) => rank.words(t).map((w) => [w, rank.stem(w)])),"
        " data.files.map(([f, q]) => rank.findLines(f, q))];",
        {"texts": texts, "files": files},
    )
    assert got == [[[[w, search.stem(w)] for w in search.words(t)] for t in texts], [find_lines(*f) for f in files]]


def test_the_page_holds_every_memory_and_lets_none_run_as_code(p):
    old = sqlite(p)
    evil = "</script><script>alert(1)</script> /*DATA*/ <img src=x onerror=alert(1)>"
    p.remember("fact", "Menu", evil, separate_from=[old.id])
    (p.root / "src/db.py").write_text("pass\n")
    p.reload()
    html = view.write(p, "which database").read_text("utf-8")
    assert "<img" not in html and html.count("</script>") == html.count("<script")
    data = json.loads(re.search(r'<script type="application/json" id="data">(.*?)</script>', html, re.S)[1])
    assert data["query"] == "which database"
    by_id = {m["id"]: m for m in data["memories"]}
    assert "CHECK FIRST" in by_id[old.id]["warnings"][0] and by_id[old.id]["evidence"][0]["state"] == "changed"
    assert evil in {m["body"] for m in data["memories"]}
    assert "http://" not in html and "https://" not in html.replace(json.dumps(evil), "")


def test_the_playground_uses_this_version_of_the_ranking():
    sys.path.insert(0, str(REPO / "scripts"))
    from build_site import build

    for name, text in build().items():
        assert (REPO / "site" / name).read_text("utf-8") == text, f"run scripts/build_site.py, {name} is out of date"
