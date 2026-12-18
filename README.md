# progressive-memory

A [Hermes Agent](https://github.com/NousResearch/hermes-agent) memory provider built on progressive
disclosure: a compact index of every memory is always in the system prompt, and the full memory
files are read only when the model decides they are relevant.

- **Plain files.** One markdown file per memory, with YAML frontmatter. Readable, editable by hand,
  and versionable.
- **No index file to drift.** The index is built from each file's frontmatter, so hand edits,
  deletions and concurrent sessions never leave it stale or corrupt.
- **Per-user and shared scopes.** Each gateway user gets their own memory directory; agent-wide
  facts live in a shared scope.
- **Cache-friendly.** The index is fixed at session start, as Hermes replays the system prompt
  verbatim. Changes made by other sessions are reported each turn through `prefetch`.
- **No services, no extra packages.** Local files only; YAML is handled by `ruamel.yaml`, which ships
  with Hermes.

## Install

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
`USER.md` memory keeps running alongside it.

## How it works

Memories live under `$HERMES_HOME/progressive-memory/`:

```
progressive-memory/
├── shared/                         # facts every user of this agent benefits from
│   └── deploy-process.md
└── users/
    └── telegram-42-1f3a9c0b7d2e/   # one directory per platform user ("local" for the CLI)
        └── prefers-terse-replies.md
```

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

Types are `user` (who the person is), `feedback` (how to work, with the reason), `project` (ongoing
work and constraints) and `reference` (pointers to external resources).

The system prompt gets usage guidance plus one line per memory, most recent first, within a
character budget:

```
- user/prefers-terse-replies [feedback] Wants formal, concise replies without preamble
- shared/deploy-process [project] Releases go through the staging gateway first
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
automatically.

### Write rules

- Scheduled (cron) runs are read-only unless `cron_writes` is enabled.
- Subagent and other non-primary runs are always read-only.
- The shared scope can be made read-only with `shared_writable: false`.

## Configuration

`$HERMES_HOME/progressive-memory.json`, also written by `hermes memory setup`:

| Key | Default | Meaning |
|---|---|---|
| `index_max_chars` | `8000` | Character budget for the index in the system prompt (minimum 500) |
| `shared_writable` | `true` | Allow writes to the shared scope |
| `cron_writes` | `false` | Allow scheduled runs to write memories |

## Limitations

- In group chats the user scope belongs to the user who started the session.
- The same person on two platforms has two user directories; Hermes does not link identities.
- Concurrent writes to the same memory are last-writer-wins.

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
entry point sit at the root, and the implementation is in `progressive_memory/`. Development tools
are pinned in `requirements-dev.txt` rather than `pyproject.toml`, because Hermes treats any
dependency declaration in `pyproject.toml` as something to prepare at install time.

## License

[MIT](LICENSE)
