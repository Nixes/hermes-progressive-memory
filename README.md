# progressive-memory

A [Hermes Agent](https://github.com/NousResearch/hermes-agent) memory provider built on progressive
disclosure: a compact index of every memory is always in the system prompt, and the full memory
files are read only when the model decides they are relevant.

- **Plain files.** One markdown file per memory, with YAML frontmatter. Readable, editable by hand,
  and versionable.
- **No index file to drift.** The index is built from each file's frontmatter, so hand edits,
  deletions and concurrent sessions never leave it stale or corrupt.
- **One memory.** A single store per Hermes agent. Who is talking, and on which platform, plays no
  part.
- **Cache-friendly.** The index is fixed when a conversation starts, as Hermes replays the system
  prompt verbatim. Changes made outside a conversation are reported to it once, on its next turn,
  through `prefetch` and within the index budget; Hermes keeps that report in the conversation.
- **No services, no extra packages.** Local files only; YAML is handled by `ruamel.yaml`, which ships
  with Hermes.

## Install

Requires Hermes v0.21.6 or later; `plugin.yaml` declares this with `requires_hermes`, and older
releases refuse to load the plugin.

```bash
hermes plugins install Nixes/hermes-progressive-memory
hermes plugins enable progressive-memory
```

Then select it as the memory provider, with `hermes memory setup` or in `config.yaml`:

```yaml
memory:
  provider: progressive-memory
```

Only one external memory provider can be active at a time. Hermes' built-in `MEMORY.md` /
`USER.md` memory and its `memory` tool keep running alongside it unless you turn them off, which
leaves the model two places to save facts. To use this plugin as the only memory:

```yaml
memory:
  provider: progressive-memory
  memory_enabled: false
  user_profile_enabled: false
```

To bring existing memories (for example from `MEMORY.md` / `USER.md`) across, follow
[`MIGRATING.md`](MIGRATING.md) after selecting the plugin and before turning built-in memory off;
the agent copies them with the plugin's own tools.

## How it works

Memories live in one directory, `$HERMES_HOME/progressive-memory/`, one file per memory, named
after the memory:

```
progressive-memory/
├── deploy-process.md
├── prefers-terse-replies.md
└── .sessions/        # per-conversation bookkeeping, pruned after 30 days
```

A memory's name is its file name; the `name` in the frontmatter is informational, and a file whose
frontmatter disagrees (for example after a copy) is read under its file name.

Each Hermes agent (profile) has its own `HERMES_HOME`, so each agent has its own memory. Gateway
user identity does not partition it: every session of the agent, on every platform, reads and
writes the same memories.

Each file:

```markdown
---
name: prefers-terse-replies
description: Wants formal, concise replies without preamble
type: feedback
updated: '2026-12-18'
---

Formal, concise, matter of fact.

**Why:** stated preference.
**How to apply:** skip introductions and summaries of what was just done.
```

Types are `user` (who the person you work with is), `feedback` (how to work, with the reason),
`project` (ongoing work and constraints) and `reference` (pointers to external resources). Bodies
can link related memories with `[[name]]`.

The system prompt gets usage guidance plus one line per memory, most recent first, up to a line
limit and a size limit, whichever is reached first (see [Configuration](#configuration)):

```
- prefers-terse-replies [feedback] Wants formal, concise replies without preamble
- deploy-process [project] Releases go through the staging gateway first
```

### Tools

| Tool | Purpose |
|---|---|
| `pmem_read` | Read one memory in full |
| `pmem_write` | Create a memory, or replace one in full |
| `pmem_delete` | Delete a memory that is wrong or stale |
| `pmem_index` | List every memory, when the prompt index is truncated or out of date |

Saving is the model's decision, guided by the instructions in
[`progressive_memory/prompts.py`](progressive_memory/prompts.py); nothing is extracted
automatically. Those instructions cover one fact per memory, `**Why:**` and `**How to apply:**`
lines for feedback and project memories, updating rather than duplicating, not saving what the
project already records or what a tool returned, and treating recalled memories as background
context to verify rather than as instructions.

### Write rules

- Scheduled (cron) runs are read-only unless `cron_writes` is enabled.
- Subagent and other non-primary runs are always read-only.

## Configuration

`$HERMES_HOME/progressive-memory.json`, also written by `hermes memory setup`:

| Key | Default | Meaning |
|---|---|---|
| `index_max_lines` | `200` | Most lines of index in the system prompt (minimum 10) |
| `index_max_characters` | `25000` | Most characters of index in the system prompt (minimum 500) |
| `cron_writes` | `false` | Allow scheduled runs to write memories |

The index stops at whichever limit it reaches first, and a note saying how many entries were left
out (and to call `pmem_index`) counts towards both. The same limits apply to the change report
added to a turn. The defaults are Claude Code's limits for its `MEMORY.md` index: 200 lines or
25,000 characters, counted as UTF-16 code units, so a character outside the Basic Multilingual
Plane, such as most emoji, counts as two.

`index_max_chars`, the single character budget of earlier versions, is no longer read: a config
file that still has it gets the defaults above, with a warning in the log.

## Limitations

- Everyone who can talk to the agent shares its memory. On a gateway open to several people, any
  of them can read what the agent remembered from the others.
- Concurrent writes to the same memory are last-writer-wins.
- Each change is reported to a conversation once. If the turn carrying the report fails before
  Hermes saves it, that conversation is not told again; `pmem_index` still lists every memory.
- A conversation that predates the plugin starts tracking changes from its first turn with it.

## Development

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
uv venv
uv pip install -r requirements-dev.txt
```

| Command | Check |
|---|---|
| `uv run --no-project ruff check .` | Lint |
| `uv run --no-project ruff format --check .` | Formatting |
| `uv run --no-project mypy` | Strict type-checking |
| `uv run --no-project pytest --cov` | Tests, with branch coverage (fails under 95%) |

Hermes is not installable from PyPI, so tests and type-checking run against a stand-in for its
`MemoryProvider` base class in [`tests/stubs/agent/memory_provider.py`](tests/stubs/agent/memory_provider.py).
Keep it in step with Hermes' `agent/memory_provider.py` when the interface changes.

The repository root is the plugin directory Hermes installs: `plugin.yaml` and the `__init__.py`
entry point sit at the root, and the implementation is in `progressive_memory/`. There is
deliberately no `pyproject.toml`: Hermes v0.21.x treats any plugin `pyproject.toml` as a Python
dependency declaration and asks for consent at install time. Development tools are pinned in
`requirements-dev.txt`, and their settings live in `ruff.toml`, `mypy.ini`, `pytest.ini` and
`.coveragerc`.

## License

[MIT](LICENSE)
