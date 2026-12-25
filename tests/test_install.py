"""Setup changes only what it says it changes, and uninstall gives it back."""

import json
import tomllib

import pytest
from conftest import git, sqlite

from meno import install

EXISTING = {
    ".mcp.json": '{\n    "mcpServers": {"other": {"command": "x", "env": {"K": "v"}}}\n}',
    ".claude/settings.json": json.dumps(
        {
            "permissions": {"allow": ["Bash(ls)"]},
            "hooks": {"PostToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "mine"}]}]},
        }
    ),
    ".codex/config.toml": '# my notes\nmodel = "x"\n\n[mcp_servers.other]\ncommand = "y"\n',
    ".vscode/mcp.json": '{"servers": {}}\r\n',
}


def snapshot(root):
    return {
        f.relative_to(root).as_posix(): f.read_bytes()
        for f in root.rglob("*")
        if f.is_file() and ".git/" not in f.as_posix()
    }


def setup_all(p):
    return [line for key in install.CLIENTS for line in install.setup(p, key)]


@pytest.mark.parametrize("existing", [{}, EXISTING])
def test_uninstall_restores_every_byte(p, existing):
    for path, text in existing.items():
        (p.root / path).parent.mkdir(exist_ok=True)
        (p.root / path).write_bytes(text.encode())
    before = snapshot(p.root)
    setup_all(p)
    assert all(not install.connected(p.root, k) for k in install.CLIENTS)
    install.uninstall(p)
    assert snapshot(p.root) == before
    assert not (p.root / ".meno").exists() and not (p.root / ".cursor").exists()


def test_running_setup_twice_changes_nothing(p):
    setup_all(p)
    once = snapshot(p.root)
    assert all(line.startswith("ok") for line in setup_all(p))
    assert snapshot(p.root) == once


def test_other_settings_are_kept(p):
    test = {k: v for k, v in EXISTING.items()}
    for path, text in test.items():
        (p.root / path).parent.mkdir(exist_ok=True)
        (p.root / path).write_bytes(text.encode())
    setup_all(p)
    mcp = json.loads((p.root / ".mcp.json").read_text("utf-8"))["mcpServers"]
    assert mcp["other"]["env"] == {"K": "v"} and mcp["meno"]["command"] == "meno"
    hooks = json.loads((p.root / ".claude/settings.json").read_text("utf-8"))["hooks"]
    assert hooks["PostToolUse"][0]["hooks"][0]["command"] == "mine" and len(hooks["PostToolUse"]) == 2
    toml = (p.root / ".codex/config.toml").read_text("utf-8")
    assert "# my notes" in toml and set(tomllib.loads(toml)["mcp_servers"]) == {"other", "meno"}


def test_edits_made_after_setup_survive_uninstall(p):
    setup_all(p)
    f = p.root / ".mcp.json"
    data = json.loads(f.read_text("utf-8"))
    data["mcpServers"]["later"] = {"command": "z"}
    f.write_text(json.dumps(data), "utf-8")
    install.setup(p, "claude")
    install.uninstall(p)
    assert json.loads(f.read_text("utf-8")) == {"mcpServers": {"later": {"command": "z"}}}


def test_a_teammate_without_the_ledger_can_uninstall(p):
    setup_all(p)
    (p.local / "install.json").unlink()
    install.uninstall(p)
    assert [f for f in snapshot(p.root) if b"meno" in (p.root / f).read_bytes() and ".meno" not in f] == []


def test_a_file_with_comments_is_left_alone(p):
    f = p.root / ".vscode" / "mcp.json"
    f.parent.mkdir()
    f.write_text('{\n  // keep me\n  "servers": {}\n}', "utf-8")
    before = f.read_bytes()
    said = install.setup(p, "vscode")
    assert said[0].startswith("FAILED") and "by hand" in said[0] and f.read_bytes() == before


@pytest.mark.parametrize("text", ["[]", '{"mcpServers": []}', '{"mcpServers": {"meno": 3}}', "\xff"])
def test_odd_files_are_refused_not_crashed_on(p, text):
    (p.root / ".mcp.json").write_bytes(text.encode("latin-1"))
    assert install.setup(p, "claude")[0].startswith("FAILED")
    assert (p.root / ".mcp.json").read_bytes() == text.encode("latin-1")


def test_uninstall_keeps_memories(p):
    sqlite(p)
    setup_all(p)
    install.uninstall(p)
    assert len(list(p.dir.glob("*.md"))) == 1


def test_backups_are_never_offered_to_git(p):
    (p.root / ".mcp.json").write_text('{"mcpServers": {"o": {"env": {"TOKEN": "t"}}}}', "utf-8")
    setup_all(p)
    git(p.root, "add", "-A")
    import subprocess

    out = subprocess.run(["git", "ls-files"], cwd=p.root, capture_output=True, text=True).stdout
    assert "backup" not in out


def test_the_users_own_hooks_survive_even_if_they_mention_meno(p):
    f = p.root / ".claude" / "settings.json"
    f.parent.mkdir()
    mine = ["python notify.py --log /var/log/meno hook finished", "./lint.sh && ./bin/meno hook claude stop"]
    f.write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": c} for c in mine]}]}}))
    install.setup(p, "claude")
    data = json.loads(f.read_text("utf-8"))
    assert [h["command"] for h in data["hooks"]["Stop"][0]["hooks"]] == mine
    f.write_text(json.dumps({**data, "permissions": {}}))
    said = install.uninstall(p)
    assert [h["command"] for h in json.loads(f.read_text("utf-8"))["hooks"]["Stop"][0]["hooks"]] == mine
    assert (p.local / "backup" / ".claude" / "settings.json").exists() and "backup" in said[-1]


def test_an_edited_rule_file_belongs_to_the_user(p):
    install.setup(p, "cursor")
    f = p.root / ".cursor" / "rules" / "meno.mdc"
    f.write_text(f.read_text("utf-8") + "Team rule: never touch billing\n", "utf-8")
    assert install.connected(p.root, "cursor") == []
    install.setup(p, "cursor")
    assert "Team rule" in f.read_text("utf-8")
    assert any(line.startswith("KEPT") for line in install.uninstall(p)) and "Team rule" in f.read_text("utf-8")


def test_an_untouched_rule_file_is_upgraded(p, monkeypatch):
    target = install.CLIENTS["cursor"].targets[1]
    install.setup(p, "cursor")
    monkeypatch.setattr(target, "fresh", "newer meno text\n")
    install.setup(p, "cursor")
    assert (p.root / target.path).read_text("utf-8") == "newer meno text\n"


def test_codex_tables_written_between_our_markers_are_kept(p):
    install.setup(p, "codex")
    f = p.root / ".codex" / "config.toml"
    f.write_text(
        f.read_text("utf-8").replace("# <<< meno", '[mcp_servers.github]\ncommand = "gh"\n# <<< meno'), "utf-8"
    )
    install.uninstall(p)
    assert tomllib.loads(f.read_text("utf-8")) == {"mcp_servers": {"github": {"command": "gh"}}}


@pytest.mark.parametrize(
    "table", ['command = "python"\nargs = ["-m", "apps.mcp"]', 'command = "meno"\nargs = ["mcp"]\nenabled = false']
)
def test_an_old_or_disabled_codex_entry_is_not_called_connected(p, table):
    f = p.root / ".codex" / "config.toml"
    f.parent.mkdir()
    f.write_text(f"[mcp_servers.meno]\n{table}\n")
    assert install.connected(p.root, "codex")
    assert install.setup(p, "codex")[0].startswith("FAILED")


def test_broken_unicode_is_refused(p):
    (p.root / ".mcp.json").write_text('{"x": "\\ud83d"}')
    assert install.setup(p, "claude")[0].startswith("FAILED")


def test_a_symlinked_config_stays_a_symlink(p):
    real = p.root / "shared.json"
    real.write_text("{}")
    try:
        (p.root / ".mcp.json").symlink_to(real)
    except OSError:
        pytest.skip("this Windows account may not create symlinks")
    install.setup(p, "claude")
    assert (p.root / ".mcp.json").is_symlink() and "meno" in real.read_text("utf-8")
    install.uninstall(p)
    assert (p.root / ".mcp.json").is_symlink() and real.read_text("utf-8") == "{}"
