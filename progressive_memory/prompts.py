"""Model-facing text. The guidance is the part most worth iterating on."""

from __future__ import annotations

GUIDANCE = """\
## Persistent memory

You have a file-based memory that persists across conversations. The index below lists every
memory as `scope/name [type] description`. Only the index is loaded; read a memory with
`pmem_read` when its description suggests it is relevant to the current task.

Types:
- user: who the person is: role, expertise, preferences.
- feedback: guidance the person gave on how you should work, corrections and confirmed approaches.
  Record why, and how to apply it.
- project: ongoing work, goals or constraints that cannot be derived from files or history.
  Convert relative dates to absolute dates.
- reference: pointers to external resources (URLs, dashboards, tickets).

Rules:
- One fact per memory. Before creating one, check the index for a memory that already covers it
  and update that one instead (read it first, then write it back in full).
- Do not save what can be re-derived (file contents, command output, history) or what matters
  only to the current conversation.
- Write the description as the one line that decides whether the memory is ever read.
- Delete memories that turn out to be wrong.
- Memories describe what was true when written. Verify a recalled file, command or setting still
  exists before relying on it.
- Use the 'user' scope for anything about the current person. Use 'shared' only for facts that
  every user of this agent should benefit from, and never for anything private.
"""

OVERFLOW_HINT = "Call pmem_index to list all memories."


def system_block(index_text: str) -> str:
    return f"{GUIDANCE}\n### Memory index\n\n{index_text}\n"


def changes_block(changes_text: str) -> str:
    return f"Memory index changes since this conversation started:\n{changes_text}"
