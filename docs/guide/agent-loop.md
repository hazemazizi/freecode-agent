# How a turn works

A **turn** starts when you send a message. It ends when the model answers without asking for a tool, or when
something stops it. This page follows one turn from start to finish. The code is in `cli.py` (`App.submit`) and
`agent.py` (`Agent.run_turn`).

```mermaid
sequenceDiagram
    participant You
    participant CLI as cli.py
    participant Agent as agent.py
    participant MM as router.py
    participant Model as free model
    participant Tools
    You->>CLI: prompt
    CLI->>CLI: settle the last turn's outcome, expand @mentions
    CLI->>CLI: planner + worker? else task router
    CLI->>Agent: run_turn(text, images)
    Agent->>Agent: skills by trigger, project map, task type
    loop until the model answers without tool calls
        Agent->>Agent: compact the context if needed
        Agent->>MM: call(messages, tools)
        MM->>Model: streamed request (with fallback)
        Model-->>Agent: text and/or tool calls
        Agent->>Tools: permission check, then run each call
        Tools-->>Agent: results
    end
    Agent->>Agent: nudge? auto-check?
    Agent-->>CLI: summary line, checkpoint
    CLI->>CLI: offer a lesson
```

## 1. Before the agent runs (`App.submit`)

1. **The last turn gets a grade.** If your new message is a correction ("no, use pytest", "don't …"), the last
   turn counts as *bad* for the model that did it. Otherwise it counts as *good*. See
   [the learning router](routing-and-scout.md#the-learning-router).
2. **Notes from the background** are shown: health-check results, MCP servers that started.
3. **Planner + worker** is chosen when it is on, or `auto` and the task is big (see
   [Checking and teamwork](checking-and-teamwork.md#planner-worker)). Otherwise the **task router** guesses the
   task type and may suggest a better model.
4. **Mentions are expanded.** `@file` contents, folder listings and images are attached. Notes waiting from
   `!command` or `/undo` are put in front of your text.

## 2. Start of the turn (`run_turn`)

- Your message is added to the conversation. The first message becomes the session's title.
- The **secret guard** scans your message, and the checkpoint label is your prompt with secrets removed.
- **Skills** whose trigger words appear in your message are loaded, at most 2 (`using skill: react-vite`).
- The `/undo` record starts a new turn.
- The **project map** is rebuilt, with the files you mention ranked first.
- The **task type** is guessed again for the learning router's statistics.

## 3. What the model receives

On every step, `Agent.build_messages` makes a fresh request. It has three parts.

**The system prompt** (`prompts.build_system_prompt`), in this order:

1. The **core instructions**: act rather than advise, explore before changing, read before editing, use
   `todo_write` for work with 3 or more steps, write complete code, verify the work, keep commands
   non-interactive, ask before destructive actions, never commit or push unless asked, be concise. A prompt
   variant can replace or extend this part.
2. **Environment**: project folder, OS, the shell and its syntax, today's date, git branch and status (up to 15
   changed files and the last 3 commits), the top-level files, and some Windows notes.
3. **Project map**: files and their main functions and classes, about 1,500 tokens.
4. **Skills**: one line per installed skill, plus the full text of the loaded ones.
5. **Project instructions**: `~/.freecode/FREECODE.md` (yours, for all projects), then the project's
   `FREECODE.md`, `AGENTS.md`, `CLAUDE.md` and `.cursorrules`, then your personal lessons.
6. **Plan mode** rules, when in plan mode.
7. **Text tool protocol** rules and the tool schemas, for models without native function calling.

**The conversation**, cleaned by `normalize_messages` so every OpenAI-compatible provider accepts it:

- every tool result follows its tool call
- missing results are filled with `(no result)`, and orphaned results become plain text
- no two user messages in a row, and no empty assistant messages
- private fields are removed
- for NVIDIA, the reasoning of the current turn's tool-calling steps is sent back as `reasoning_content`.
  Thinking models (Kimi, GLM, DeepSeek) do better in long tool chains when they see their own reasoning. If a
  provider rejects this, FreeCode stops sending it to that provider.

**The tool schemas** of the active tools. Plan mode only offers read, web and meta tools.

## 4. Calling the model

`ModelManager.call` picks the best usable model, sends the request through the secret guard, and streams the
answer:

- text is shown as it arrives, rendered as Markdown
- reasoning (`reasoning_content`, or `<think>…</think>` inline) is shown dimmed when `/thinking` is on
- while a tool call is being written, a live hint shows it, such as `Preparing write_file · 1.2k chars`

If the model fails, the manager moves on to the next model and says so. See
[Models and providers](models-and-providers.md#fallback-and-error-handling).

**Models without function calling.** Some models or endpoints have no native tool calling, or reject the tool
schemas. For those, FreeCode switches that model to the **text tool protocol**:

- the tools are described in the system prompt
- the model writes `<tool_call>{"name": ..., "arguments": {...}}</tool_call>` blocks
- tool results come back as `<tool_result name="...">` blocks
- the earlier history is rewritten into the same form (`textproto.to_text_protocol`)

Native models also sometimes *leak* tool calls as text. FreeCode recognises the formats of Qwen XML
(`<function=…>`), GLM, Kimi (`<|tool_call…`), DeepSeek (`<｜tool▁call…`), Mistral (`[TOOL_CALLS]`) and gpt-oss
(`to=functions.…`). It turns them into real calls and hides the markup from the screen.

**Repairing broken arguments.** Tool-call JSON from a model is fixed up when possible (`parse_json_args`):

- code fences are removed
- trailing commas are removed
- missing closing braces are added
- double-encoded strings are decoded
- Python-style dicts are accepted

If the JSON still cannot be read, the model gets an error asking it to resend the call, or to split a very large
file into smaller writes.

## 5. Running the tools

For each tool call, in order:

1. **Find the tool.** Namespaced names such as `functions.read_file` are accepted. An unknown name returns the
   list of available tools.
2. **Restore secrets.** For edit tools, `[SECRET:…]` placeholders in the arguments are swapped back to the real
   values, so the file on disk is correct.
3. **Check permission**, according to the mode. A denial and your optional feedback go back to the model as the
   tool result.
4. **Take a checkpoint** before the first edit or command of the turn (git repositories only).
5. **Run the tool.** Expected failures (`ToolError`) go back to the model as `Error: …`. A crash is logged and
   reported with a short traceback. Output is cut in the middle at 30,000 characters.
6. **Scan the result** with the secret guard.
7. **Count repeated failures.** A tool error that happens the same way twice in a session becomes a lesson
   candidate.
8. **Detect loops.** The same call with the same arguments three times in a row adds a note: *stop repeating it
   and try something else*. It is also logged as a `loop` failure.

A response with failures (an unknown tool, invalid JSON, an edit whose `old_string` was not found, a loop)
counts as **one** failure for that model in the learning router.

## 6. When the model stops calling tools

When an answer has no tool calls, FreeCode checks three things before ending the turn:

**Was it cut off?** If the model hit its output token limit, FreeCode says so; type *continue* to resume. If
the cut-off happened inside a tool call, the error tells the model to write large files in smaller steps.

**Did it stop in the middle of the job?** Free models sometimes end with *"Now I'll update the tests."* and then
stop. FreeCode sends an automatic follow-up, at most twice per turn and never in plan mode:

- when the todo list still has unfinished items: *"Your todo list still has unfinished items: …. Continue …"*
- when the last line announces an action (*let me…*, *I'll…*, *next…*, or ends with `:`): *"Continue - go ahead
  and do that now using your tools."*
- not when the answer ends with a question for you

**Does the code still pass its checks?** If the turn changed files and an auto-check command exists, it runs.
Failures go back to the model, up to 2 fix rounds. See
[auto-check](checking-and-teamwork.md#auto-check-after-edits).

**Empty answers** (no text, no tool calls) are retried twice. When the cause is the token limit (a thinking
model that used up its budget), the retry asks for shorter reasoning. After that the turn ends, and the model
gets an `empty` mark in its record.

## 7. Limits on a turn

| Limit | Default | What happens |
|---|---|---|
| steps per turn | 80 (`max_steps_per_turn`, `--max-steps`) | the turn stops; type *continue* |
| first token | 90 s (`first_token_timeout`) | that model is skipped, then the next one is tried |
| gap between streamed chunks | 150 s (`request_timeout`) | same |
| whole answer | 600 s (`max_response_seconds`) | same (stops models that stream forever) |
| tool output | 30,000 characters | the middle is cut out |
| shell command | 180 s (up to 900 s per call) | the command is killed; the model is told to use `background=true` or a longer timeout |

## 8. Context management

FreeCode estimates the size of the conversation (characters ÷ 3.3, plus about 6,000 for the tool schemas).

The **budget** is the smaller of `max_context_tokens` (110,000) and the model's context window, minus room for
the answer: `max_output_tokens`, but at most a quarter of the budget, and the budget is never below 6,000
tokens. The toolbar shows how full it is.

Before each step:

- **Above 80% of the budget**, old tool outputs are trimmed first. Results longer than 700 characters,
  except the last 8 messages, keep their first 350 and last 250 characters. Long arguments of old `write_file`
  calls are shortened too ("the file on disk has the full text").
- **Still above 70%** after trimming, the conversation is **compacted**:
  1. The newest messages that fit in a quarter of the budget are kept as they are.
  2. Everything older is summarized by a model with an engineering-summary prompt: goals (quoted), decisions,
     files and what changed, current state, next step. The summary is at most about 1,200 words.
  3. The summary replaces the old messages.
  4. If the summary fails, the old messages are dropped with a note that the files on disk show the work done.

`/compact [focus]` compacts by hand, and *focus* is added to the summary instructions.

When a provider still answers *context length exceeded*, FreeCode reads the real limit from the error
message, or else assumes 60% of the guess. It then shrinks that model's window, trims, compacts and tries
again. When the error says *prompt + max_tokens > context*, it first lowers the output budget and retries at
once.

Images use about 1,000–1,500 tokens each. After the turn they are replaced by `[image was shown earlier]`, so
they are sent only once.

## 9. End of the turn

These happen even when the turn was interrupted or failed:

- todos and usage are saved in the session file (secrets removed)
- the git checkpoint is finished: kept with the list of changed files, or deleted if nothing changed
- the **summary line** is printed:
  `1m 12s · 3 files changed (/undo to revert) · checkpoint #4 · kimi-k3 · ≈$0.21 saved`
- the token totals are added to `~/.freecode/usage.json` for the savings counter
- the terminal **bell** rings if the turn took longer than `bell_after_seconds` (60 s)
- the turn's **outcome** is put on hold: it becomes *good* or *bad* depending on what you do next. A failing
  auto-check makes it *bad* right away

After that, `App.submit` offers a **lesson** if you corrected FreeCode or a tool failed the same way twice. See
[Lessons](memory-and-skills.md#lessons).

## Interrupting

Ctrl+C (the **Stop** button or Esc in VS Code) stops the turn at the next safe point (between stream chunks or tool calls). Shell commands are
killed together with their child processes. FreeCode then repairs the conversation:

- the text already streamed is kept, marked `[interrupted by user]`
- every tool call without a result gets *"Interrupted by the user before this ran."*

You can go on with a new instruction right away (*"What should I do instead?"*).

If no model can answer at all, or a model error cannot be recovered, the turn ends with the error and a hint
(`/models`, `/model`, `/doctor`). The conversation is repaired the same way.

## Sub-agents (`delegate`)

The model can call `delegate(description, prompt)` to start a **read-only research sub-agent**, for example
*"find where authentication is implemented and summarize the flow"*. The sub-agent:

- has a fresh context with its own short system prompt, so the main conversation stays small
- has only read-only tools: `read_file`, `list_dir`, `glob`, `grep`, `web_fetch`, `web_search`, `use_skill`.
  They never ask for permission
- runs at most 30 steps, and trims its own old tool outputs when its context grows
- returns its final message as the result of the `delegate` call

The planner of [planner + worker](checking-and-teamwork.md#planner-worker) is the same kind of sub-agent.

## Print mode (`-p`)

`freecode -p "…"` runs one turn through the same code without the interactive parts:

- permission prompts are denied unless the mode allows the action
- the routing card is not shown
- lessons are not offered
- the scout and MCP servers are not started

The exit code is 0 when the model gave an answer. `--answer-file` and `--stats-json` write the answer and the
cost to files. The eval runner and the GitHub Action are built on this.
