"""The MCP server. Tools return text, because a model is the reader."""

from __future__ import annotations

from typing import Annotated

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from . import __version__, render
from .memory import Memory, Refused
from .store import Project, SameSubject

INSTRUCTIONS = """\
MENO is this project's long-term memory. Every coding agent used on the project shares it.

Recall: call meno_recall before you choose a library, pattern or architecture, before you debug something that may \
have come up before, and when the user refers to an earlier decision. An empty result means nothing is known.

Remember: call meno_remember, without being asked, as soon as one of these happens:
- a decision is made or reversed, by you or by the user, and there is a reason for it
- a bug turned out to have a cause that was not obvious
- you learn a constraint or convention that the code does not show
Do not store progress reports, summaries of what you did, or anything plain from reading the code.

Keep it true: if a result says CHECK FIRST, read the code it points at. Then call meno_confirm if it still holds, \
meno_remember with `replaces` if it changed, or meno_retire if it no longer matters."""

Evidence = Annotated[
    list[str],
    Field(
        description="Code this rests on, as 'path:start-end' from the project root, e.g. ['src/db.py:12-18']. MENO "
        "copies those lines and warns when they disappear. Pick the few lines that would have to change if this "
        "stopped being true. A bare path works but warns on any edit to the file."
    ),
]
Id = Annotated[str, Field(description="The id in square brackets, e.g. 'k3f9a2'")]

# Claude Code hides MCP tools behind a search step unless told otherwise. A memory that has
# to be searched for is a memory that is not used.
_UP_FRONT = {"anthropic/alwaysLoad": True}


def build(root: str | None = None) -> MCPServer:
    server = MCPServer("meno", version=__version__, instructions=INSTRUCTIONS, log_level="WARNING")

    def project() -> Project:
        return Project(root)

    @server.tool(annotations=ToolAnnotations(read_only_hint=True), structured_output=False, meta=_UP_FRONT)
    def meno_recall(
        query: Annotated[str, Field(description="What you are about to do or want to know, in plain words")],
    ) -> str:
        """Find what this project already knows: decisions and why, conventions, past bugs, constraints.

        Returns only what is current. Each result says whether the code it rests on still matches.
        """
        with _errors():
            p = project()
            found = p.recall(query)
            text = render.hits(p, found)
            return f"{render.NOTE}\n\n{text}" if found else f"Nothing relevant is recorded. {text}".strip()

    @server.tool(annotations=ToolAnnotations(destructive_hint=False), structured_output=False, meta=_UP_FRONT)
    def meno_remember(
        kind: Annotated[
            str,
            Field(
                description="decision (a choice and its reason), convention (how things are done here), gotcha (a trap "
                "or the cause of a bug) or fact (something true that the code does not show)"
            ),
        ],
        title: Annotated[str, Field(description="The thing itself in one line: 'Use SQLite for the job queue'")],
        body: Annotated[str, Field(description="Why, and what was rejected. 1 to 4 sentences, no secrets")],
        ctx: Context,
        cues: Annotated[
            list[str],
            Field(
                description="3 to 6 ways someone would ask for this without knowing the answer. Use words that are "
                "not in the title: synonyms, symptoms, the task they would be doing. Search relies on them."
            ),
        ] = [],  # noqa: B006
        evidence: Evidence = [],  # noqa: B006
        replaces: Annotated[list[str], Field(description="Ids of memories this makes untrue")] = [],  # noqa: B006
        separate_from: Annotated[
            list[str], Field(description="Ids MENO asked about that stay true alongside this one")
        ] = [],  # noqa: B006
    ) -> str:
        """Save one decision, convention, gotcha or fact so that every agent on this project knows it later.

        If it covers the same subject as an existing memory, it is not saved until you say how the two relate.
        """
        with _errors():
            p = project()
            try:
                m, new = p.remember(
                    kind, title, body, cues=cues, evidence=evidence, replaces=replaces,
                    separate_from=separate_from, by=_client(ctx),
                )  # fmt: skip
            except SameSubject as e:
                return render.same_subject(e.similar)
            return f"{'Saved' if new else 'Already known'}.\n{render.full(p, m)}"

    @server.tool(annotations=ToolAnnotations(idempotent_hint=True, destructive_hint=False), structured_output=False)
    def meno_confirm(id: Id, evidence: Evidence = []) -> str:  # noqa: B006
        """Record that you checked a memory marked CHECK FIRST against the code and it still holds.

        If the lines moved or were rewritten, pass `evidence` with where they are now.
        """
        with _errors():
            p = project()
            return f"Confirmed.\n{render.full(p, p.confirm(id, evidence))}"

    @server.tool(annotations=ToolAnnotations(destructive_hint=False), structured_output=False)
    def meno_retire(id: Id, reason: Annotated[str, Field(description="Why it no longer applies")]) -> str:
        """Withdraw a memory that no longer applies and that nothing replaces."""
        with _errors():
            m: Memory = project().retire(id, reason)
            return f"Retired [{m.id}] {m.title}"

    @server.tool(annotations=ToolAnnotations(read_only_hint=True), structured_output=False)
    def meno_show(id: Id) -> str:
        """Show one memory with its evidence and history: what it replaced and what replaced it."""
        with _errors():
            p = project()
            return f"{render.NOTE}\n\n{render.history(p, p.get(id))}"

    return server


class _errors:
    """Turn our own refusals into tool errors the model can read and act on."""

    def __enter__(self) -> None:
        pass

    def __exit__(self, kind, error, trace) -> None:
        if isinstance(error, (Refused, OSError)):
            raise ToolError(str(error)) from None


def _client(ctx: Context) -> str:
    try:
        return ctx.session.client_params.client_info.name[:40]
    except AttributeError:
        return ""
