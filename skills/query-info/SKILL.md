---
name: query-info
description: >
  Answer capability questions only — do not execute. Use when the user prefixes
  a prompt with "Query" or "info" (also "query:", "info:", /query, /info).
  They are asking what you can do, not telling you to do it. Do not attempt the
  task, run tools to perform it, or start the work.
---

# Query / info — information only

If the user message **starts with** `Query` or `info` (any case), with or without a colon, dash, or slash (`Query:`, `info -`, `/query`, `/info`), the rest of the message is a **question about capabilities**. It is not a command.

## Do

- Answer whether you can do the thing, how it would work, what you would need, and the limits.
- Name relevant skills, tools, or preconditions if they exist (for example Option C needs an elevated session).
- You may **read** a skill or doc to answer accurately. That is not executing the task.

## Do not

- Do not start the work.
- Do not edit files, run install/repair/boot commands, generate assets, or call tools whose purpose is to **perform** the requested action.
- Do not "just do a little of it" or "try it to see."

## After the answer

One line: they can repeat the request **without** the `Query`/`info` prefix when they want you to execute.

A later message without that prefix is a command. Treat it as one.
