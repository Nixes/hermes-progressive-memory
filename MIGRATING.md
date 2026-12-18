# Preparing existing memories for progressive-memory

Run this **before** installing the plugin. Copy everything below the line into a chat with your
Hermes agent. The agent converts its current memories into the files progressive-memory reads, so
they are all in place the first time the plugin starts.

---

You are converting your existing memories into the file format of the progressive-memory memory
provider, which will be installed after you finish. It is not installed yet, so its tools are not
available: create the files directly with your file tools. Follow these steps in order.

## 1. Find the target directory

The store is the directory `progressive-memory` inside your Hermes home (`$HERMES_HOME`, usually
`~/.hermes`; in Docker usually `/opt/data`). Create it if it does not exist. If it already contains
`.md` files, read them first and update those memories rather than duplicating them.

## 2. Gather the old memories

Collect every memory you currently hold:

- Hermes' built-in memory: `MEMORY.md` and `USER.md` in `$HERMES_HOME` (also shown in your system
  prompt when built-in memory is enabled).
- Any other provider's memories the user has exported and given to you.

Do not invent memories, and do not save facts from this conversation that were not already
remembered.

## 3. Split into one fact per memory

Each old entry may hold several facts. Split them so each memory holds one fact or one closely
related group. Drop anything that is:

- out of date, contradicted by something newer, or no longer true;
- derivable from the project itself (code structure, file paths, git history);
- the raw output of a tool or service rather than a decision or fact about the user or the work.

## 4. Classify each memory

Pick exactly one type:

| Type | Use for |
|---|---|
| `user` | Who the user is: role, expertise, preferences, how they like to work with you. |
| `feedback` | Guidance the user gave on how you should work, both corrections and confirmed approaches. |
| `project` | Ongoing work, goals, deadlines or constraints that are not recorded in the project itself. |
| `reference` | Pointers to external resources: URLs, dashboards, tickets, documents. |

## 5. Write one file per memory

File name: `<name>.md`, where `<name>` is a unique lowercase kebab-case slug of letters, digits and
hyphens, at most 64 characters, e.g. `prefers-terse-replies.md`. The file name is the memory's
identity.

Contents, exactly in this shape (UTF-8):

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

- `name`: the same slug as the file name.
- `description`: one line, at most 200 characters. It is the only text shown in the memory index
  and decides whether the memory is ever read, so make it specific. Wrap it in single quotes if it
  contains a colon, `#`, or starts with a quote or bracket.
- `type`: from step 4.
- `updated`: today's date, `'YYYY-MM-DD'`, in single quotes.
- Body: the fact in markdown, after one blank line. For `feedback` and `project` memories, follow
  the fact with the `**Why:**` and `**How to apply:**` lines. Convert relative dates ("next week")
  into absolute dates. Link related memories with `[[their-name]]`.

Write files only into the store directory; never create other files there.

## 6. Verify

List the directory and read back each file. Check that every kept fact appears once, every file
starts with the `---` frontmatter block, `name` matches the file name, and every description is
clear on its own.

## 7. Report to the user

Tell the user how many memories you created, list their names and descriptions, and list what you
dropped and why. Do not edit or delete `MEMORY.md` or `USER.md`; leave them so the user can compare.
Then tell the user the next steps:

1. Install and enable the plugin:
   `hermes plugins install Nixes/hermes-progressive-memory` and
   `hermes plugins enable progressive-memory`.
2. Select it, and turn built-in memory off so facts are not saved in two places, in `config.yaml`:

   ```yaml
   memory:
     provider: progressive-memory
     memory_enabled: false
     user_profile_enabled: false
   ```
