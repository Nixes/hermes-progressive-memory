# Migrating existing memories into progressive-memory

Run this **after** switching to progressive-memory, while Hermes' built-in memory is still on.

1. Install, enable and select the plugin, but leave built-in memory enabled for now:

   ```bash
   hermes plugins install Nixes/hermes-progressive-memory
   hermes plugins enable progressive-memory
   ```

   ```yaml
   memory:
     provider: progressive-memory
     memory_enabled: true
     user_profile_enabled: true
   ```

2. Start a new conversation and paste everything below the line.
3. Review the agent's report, then turn built-in memory off so facts are not saved in two places:

   ```yaml
   memory:
     provider: progressive-memory
     memory_enabled: false
     user_profile_enabled: false
   ```

---

You are moving your existing memories into the progressive-memory store. From now on, persistent
memories live there and are managed with the `pmem_read`, `pmem_write`, `pmem_delete` and
`pmem_index` tools. Follow these steps in order.

## 1. Gather the old memories

Collect every memory you currently hold outside the progressive-memory store:

- Hermes' built-in memory: the `MEMORY.md` and `USER.md` contents shown in your system prompt
  (or read the files in `$HERMES_HOME`).
- Any other provider's memories the user has exported and given to you.

Do not invent memories, and do not save facts from this conversation that were not already
remembered.

## 2. See what is already stored

Call `pmem_index` once. Do not create a memory that duplicates one already listed; update that one
instead (read it with `pmem_read`, then rewrite it in full with `pmem_write`).

## 3. Split into one fact per memory

Each old entry may hold several facts. Split them so each memory holds one fact or one closely
related group. Drop anything that is:

- out of date, contradicted by something newer, or no longer true;
- derivable from the project itself (code structure, file paths, git history);
- the raw output of a tool or service rather than a decision or fact about the user or the work.

## 4. Classify each memory

Pick exactly one `type`:

| Type | Use for |
|---|---|
| `user` | Who the user is: role, expertise, preferences, how they like to work with you. |
| `feedback` | Guidance the user gave on how you should work, both corrections and confirmed approaches. |
| `project` | Ongoing work, goals, deadlines or constraints that are not recorded in the project itself. |
| `reference` | Pointers to external resources: URLs, dashboards, tickets, documents. |

## 5. Write each memory with `pmem_write`

- `name`: a unique lowercase kebab-case slug, at most 64 characters, e.g. `prefers-terse-replies`.
- `description`: one line, at most 200 characters. It is the only text shown in the memory index
  and decides whether the memory is ever read, so make it specific.
- `type`: from step 4.
- `body`: the fact in markdown. For `feedback` and `project` memories, follow the fact with:

  ```
  **Why:** <the reason, as originally given>
  **How to apply:** <when and how this changes what you do>
  ```

  Convert relative dates ("next week") into absolute dates. Link related memories with
  `[[their-name]]`.

Write one memory per call. If a call returns an error, fix the argument it names and retry.
Use only the `pmem_*` tools for this; do not save anything with the built-in memory tool.

## 6. Verify

Call `pmem_index` and check that every fact you kept appears once, with a clear description. Read
back any memory you are unsure of with `pmem_read`.

## 7. Report to the user

Tell the user how many memories you created, list their names and descriptions, and list what you
dropped and why. Do not edit or delete `MEMORY.md` or `USER.md`; leave them so the user can compare.
Then remind the user to turn built-in memory off in `config.yaml`:

```yaml
memory:
  provider: progressive-memory
  memory_enabled: false
  user_profile_enabled: false
```
