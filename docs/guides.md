# Guides

A guide is a short markdown file that tells Claude how you want a particular task done. Claude reads it only when you ask for that task, so you can write as many as you like without filling every conversation with them.

## When to write one

Claude learns about your tools in three ways. Use the one that matches how often the text is needed.

| The text is | Put it in |
|---|---|
| Needed in most conversations, such as what your words mean ("my todo list" means the tasks server) | Top-level `instructions` in [toolkit.yaml](toolkit.md) |
| Always true of one server or tool, such as which list ids are yours | That server's `instructions_append`, or a tool's `description_append` |
| Needed only for one kind of task: a workflow, a format you like, a preference that only matters sometimes | **A guide** |

Good candidates:

- **A workflow across servers or tools:** a weekly review from the journal, or planning the day from tasks and notes.
- **A format you want kept:** how a project writeup is laid out, or how a meeting note is structured.
- **A preference for one task:** how many reading suggestions you want and which ones, or which grocery list items go on.

If you find yourself telling Claude the same steps again every time you ask for something, that's a guide.

## Write one

Make the folder `guides` next to `toolkit.yaml` (`~/.claudeplay/guides` by default) and add a file for each guide. The file name is the guide's name: lowercase letters, digits and hyphens, then `.md`. Each file starts with a YAML block holding one key, `description`. Everything after that block is the guide.

```markdown
---
description: How the user wants a weekly review written from their journal. Read it when they ask for a weekly review, or what they did this week.
---

1. Call get_current_timestamp for today's date. The week is the seven days ending today.
2. List the week's journal entries with list_journal_entries_by_year_and_month, and read each one with read_journal_entry.
3. Write the review in the first person, under `### weekly review`, in three `####` sections: done, open and next.
4. Show the review to the user. Once they're happy with it, save it with add_note_to_journal_entry.
```

The repo's [examples/personal/guides](../examples/personal/guides) folder has this guide in full and one for a reading list. They use the tools of the servers in that example.

Then check it and make it live:

```powershell
claudeplay check
```

Each guide should show `ok`. Then **Restart** in the tray and start a new chat.

## What Claude sees

When there's at least one guide, Claude gets a tool called `read_guide`, listed before every other tool:

```
read_guide(name)

Read one of the user's guides: instructions for a task they do with these tools, or details the
tools themselves don't give.

When the user asks for a task that a guide below covers, read that guide first and follow it,
together with the tools' own descriptions. Don't read a guide the task doesn't need.

Returns the guide's text, in markdown.

Guides:
- reading-list: How to suggest something from the user's read later bookmarks. Read it when ...
- weekly-review: How the user wants a weekly review written from their journal. Read it when ...
```

The descriptions are always there, and a guide's text is sent only when Claude calls `read_guide`. In the claude.ai app, that call shows in the conversation, so you can see when a guide was read.

## Write a good description

The description is all Claude has when it decides whether to read a guide, so it does the work of a trigger.

- **Say what the guide covers, then when to read it,** in a sentence or two. "How the user wants a weekly review written from their journal. Read it when they ask for a weekly review, or what they did this week."
- **Use the words you actually say.** If you ask "what did I do this week" more than "weekly review", say that.
- **Keep it short.** Every description is in every conversation. `claudeplay check` warns about one over 300 characters.
- **Make guides distinct.** If two descriptions could both match a request, Claude may read the wrong one, or both. Merge them, or say in each when the other applies.

## Write a good guide

- **Name tools as Claude sees them.** Use the names in Claude's tool list, which are the toolkit's names (`pc_files`, not `FileSystem`, if you renamed it), and Claude will call the right ones.
- **Write what the tools don't already say.** Each tool's description already explains its arguments. A guide adds the order of steps, your choices and the result you want.
- **Be specific about the result:** headings, how many items, what to leave out, and when to ask before saving or changing anything.
- **Keep it short.** A guide is read in the middle of a task. A page of steps that Claude can follow beats a long essay.
- **Leave out secrets.** A guide's text goes to Claude when it's read, like any other tool result.

## Change a guide

- **Edit a guide's text** and it applies on the next `read_guide` call, with no restart, because the file is read every time.
- **Add, remove or rename a guide, or change a description,** then **Restart** and start a new chat. The list in `read_guide`'s description is built when the gateway starts, and claude.ai keeps the tool list from when a chat connected.

## Troubleshooting

- **A guide doesn't appear in the list.** Run `claudeplay check`. A guide that can't be used is listed as `skipped`, with the reason: no YAML block at the top, no `description`, a key other than `description`, a file name with capitals or spaces, or text that isn't UTF-8. Only `.md` files directly in `guides` are read. Subfolders are ignored. If `check` says `ok`, restart and start a new chat.
- **Claude doesn't read a guide when it should.** Reword its description with the words you used in your request. You can also ask for it directly: "use the weekly review guide".
- **Claude reads a guide when it shouldn't.** Narrow the "Read it when" part of its description.
- **`read_guide` says a guide is no longer there, or can't be read.** The file was deleted or broken after the gateway started. Run `claudeplay check`, fix it, and restart if you removed it.
- **`read_guide` doesn't appear at all.** The folder is empty or missing, or every guide in it was skipped. `claudeplay check` shows which.
