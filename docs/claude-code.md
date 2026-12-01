# Recording Claude Code sessions

Claude Code hooks send each session to the recorder as a run: your prompts, the tool calls, any subagents, and the model responses with their tokens and cost.

```bash
uv run afr serve                                   # the recorder, on 127.0.0.1:4318
uv run afr hook install --project path/to/project  # this project's sessions only
```

Then use Claude Code in that project as usual. To stop recording, run `uv run afr hook uninstall --project path/to/project`.

## Only where you choose

`afr hook install` writes to the project's `.claude/settings.local.json`:
- **Project-level:** only sessions started in that folder are recorded.
- **Personal:** Claude Code doesn't commit it, and the command holds this machine's path to Python.
- **Other hooks are kept.** Install again to update ours; uninstall removes only ours.

It refuses to install in your home folder, which would amount to user-level settings. **Don't add these hooks to user-level settings (`~/.claude/settings.json`), especially on a work machine:** every session on the machine would be recorded, including work you mustn't copy anywhere.

## It never gets in your way

| | |
|---|---|
| Async | Every event except SessionEnd runs as an `async` hook, so Claude Code doesn't wait for it. SessionEnd runs once, at exit: it sends only its own event (no backlog), with a 0.5 s send timeout, well inside the 1.5 s Claude Code allows SessionEnd hooks. It stays synchronous because under `claude -p` Claude Code kills async hooks still running at exit, and the run would then never be closed |
| Fails open | The hook always exits 0, so it never blocks anything. It prints nothing; an async hook's output would reach the model. Errors go to `~/.afr/hook.log`, without content |
| Recorder down | Events are kept in `~/.afr/spool.jsonl` and sent, oldest first, by the next async event that gets through. A backlog goes in chunks of at most 50 events, 4 MB and an estimated 2 s of the recorder's time (30 ms per event, 8 ms per model response or decision and 0.75 s per MB, measured on Windows and rounded up), so each chunk finishes within the 3 s timeout and under the recorder's 10 MB request limit. Most of an event's work doesn't grow with the session's length: the recorder writes and links only what the event wrote, and finds a PermissionRequest's tool and a tool's permission wait through indexes (migration 0009). Two parts still read the whole session: an event carrying model responses re-sums the run's totals, and PreCompact and PostCompact look up their compaction span (a known gap: a chunk of 50 Stops in a 150,000-span session took 2.3 s against 1.9 s estimated). `tests/ingest/test_limits.py` checks these limits against each other and times chunks against the real app: a full chunk, the biggest parts, and 50 events in a 50,000-span session. It also re-runs every statement that tool and permission events run, in a 60,000-span session, and fails if one reads more than 1,000 spans |
| Refused | If the recorder refuses the events themselves (400, 413 or 422), they're dropped and logged, not retried for ever. Anything else, such as a 404 from an older recorder, a 421 from a host name in `AFR_HOOK_URL`, a 5xx or no answer, keeps them. A 401 or 403 means a missing or wrong `AFR_API_KEY`: the events are kept and `hook.log` says `recorder refused the API key`. The recorder answers 503 when the database can't take writes at that moment (unreachable, a lock, a deadlock, a timeout; see [ingest.md](ingest.md)), so those events are sent again. It also answers 503, and logs why, for an error no event should cause, such as a bug or a database behind on its migrations: the events wait in the spool, not lost, until it is fixed. Only an event the recorder finds wrong in itself is rejected and dropped, with the reason in `hook.log`. One hook sends at most 10 chunks; a bigger backlog carries on with the next hook, so progress is never lost |
| Capped | The spool keeps at most 20 MB, dropping its oldest events, also when SessionEnd is the event that doesn't fit; anything dropped is logged |
| Crash-safe | A hook killed mid-send leaves its batch claimed; the next hook sends it once it's two minutes old. A turn end's transcript position is saved only once all its parts are sent or spooled, and only as far as they reach, so a killed hook's token usage is read again later. Transcript paths aren't sent: the recorder doesn't need them |
| Isolated | The hook runs as `python -I -m flight_recorder.hook`. Claude Code runs hooks in the project folder, and without `-I` a file such as `json.py` or `hmac.py` there would replace the standard module and run, as you, on every event, outside Claude Code's approvals |
| Cost per event | About 260 ms of process time in the background (measured on Windows), or about 0.7 s for SessionEnd when the recorder is down |

## What is recorded

```
Claude Code session (agent)            SessionStart ... SessionEnd; your first prompt, the last reply
  turn (step)                          your prompt in, Claude's last reply out
    command: /review (other)           a slash command, with its arguments and the prompt it became
    claude-opus-5-5 (llm)              one per model response, from request sent to last block:
                                       what it said, its thinking, the tools it called, tokens, cost
    Read / Bash / Edit ... (tool)      input and output; failures are `error`, refused calls `rejected`
      permission: Bash (step)          waiting for your approval, until the tool started
    Explore (agent)                    a subagent: SubagentStart ... SubagentStop
      Grep ... (tool), ... (llm)
    notification: idle_prompt (other)  what Claude Code told you
  compaction (auto) (step)             the context was compacted: instructions in, summary out
```

The trace is meant to tell the whole story of a session: what you asked, what Claude said and decided at each step, what ran and for how long, where it waited for you, and when its context was compacted.

- **Model responses** come from the transcript, which records when each request was sent (`api-request` lines, linked by `requestRef`), so an llm span covers the model's whole time, not just its streaming. `first_output_at` and `stop_reason` are in its attributes.
- **Waiting for permission:** a PermissionRequest carries no tool_use_id, so it's matched to the latest call of that tool, with the same input, that was still running at the request. If the request arrives before the tool's start, it waits under the turn, and the tool's end moves it under the tool. The wait ends when the tool started: PostToolUse's time minus its `duration_ms`, but never before the wait began.
- **Who allowed or refused each call:** hooks don't say, so the hook reads it from the transcript at each turn end: every tool result records the decision and who made it. It's stored on the tool span (`attributes.permission`: `by` is "you", "auto mode", "a permission rule", "the permission mode", "a safety check" or, for anything else, "Claude Code"; plus the raw `source`, `reason_type` and `reason_code`). A refused call, and its wait, get the span status `rejected` (spans only; runs keep `unset`/`ok`/`error`), with `error` saying who refused it and keeping any detail (the auto-mode reason from PermissionDenied, or your feedback). An auto-mode denial (PermissionDenied) is `rejected` too. A rejected call isn't a failure: it's left out of `status = 'error'` queries.
- **Read twice or in parts:** a response split across two turn-end reads keeps its request time, its earliest output and everything it said. Request times are kept between reads, since a queued prompt's request line can be read a turn early. The session keeps its earliest prompt and latest reply, however late events arrive.
- **The right turn:** one hook reads at most 1,000 responses and decisions, and later hooks read the rest of a long turn, so a read can hold the end of one turn and the start of the next. Each response goes under the turn the transcript says it was written in (the `promptId` on its user lines, which is the hooks' `prompt_id`), whichever event carried it. The rest of a turn end, read later, is sent marked `rest`: only its responses and decisions are applied, so an old turn end doesn't change the run's permission mode back.
- **Turns Claude Code starts itself:** a background task's result, say, starts a turn with no UserPromptSubmit (its first transcript line is marked `isMeta`; about 1 turn in 9 on the machine this was checked on). Whether its Stop carries the new turn's `prompt_id` isn't verified, so the recorder doesn't depend on it. A turn's last response stops with `end_turn` and carries the turn it was written in, and that ends the turn, with an `ok` status, even if no Stop names it, as when its Stop was lost. A Stop that names no turn, or a turn already ended, while its read holds a later turn's last response, ends that later turn instead, with its reply. That only happens if no prompt or Stop has filled the later turn in yet, so a re-sent Stop keeps its own turn. A turn no prompt started begins with its first response. Not covered: if such a Stop names the previous turn and comes in more than one part (the last response is in the last part), its earlier parts move the previous turn's end and reply to the new Stop, and the new turn ends without its reply. The same happens to a single Stop naming the previous turn when that turn's own Stop was lost.
- **No loose ends:** if a span's turn or subagent hasn't arrived (its event was lost or is late), a placeholder parent is created under the session, and the real event fills it in later. A subagent with no `agent_type` is named `subagent <first 8 characters of its id>`.
- **Compaction:** PostCompact closes the latest compaction still open.
- **Two clocks:** each hook process stamps its own time, about 100 ms late, while decisions and model responses carry the transcript's time. When a span's end would fall before its start (a call refused at once, or a fast tool whose PostToolUse was stamped first), it ends when it started: no span ends before it starts, so no event is refused for it.

| Run field | From |
|---|---|
| `source`, `external_id`, `agent` | `claude_code`, the session id, `claude-code` |
| `name` | The first line of your first prompt (80 characters). Prompts that start with a hyphenated tag are skipped, as messages Claude Code delivers as prompts do (`<agent-message from="...">`, `<task-notification>`), and so is a prompt of yours that starts with one (`<my-button> is broken`); a first prompt whose event arrives late renames the run |
| `attributes` | `claude_code.cwd`, `claude_code.permission_mode`, `claude_code.source` (startup, resume...), `claude_code.reason` (why it ended) |
| `status`, `ended_at` | Set by SessionEnd |

A turn that ends in an API error (StopFailure) is marked `error`.

**Content is redacted twice and capped.** The hook redacts before anything is sent or spooled, and the recorder redacts again before storing ([redaction.md](redaction.md)). Each string is capped at 32 KB, since a tool can return a whole file. Both sides use the key in `~/.afr/redaction.key`, so their placeholders match. The hook sends the counts of what it redacted with each event, and the recorder stores them on that event's span; without them, Claude Code runs would show almost no redactions, since the server finds nothing left to replace. On Linux and macOS, `~/.afr` and the spool are owner-only (0700 and 0600).

## Tokens and cost

Hooks don't carry token counts; the session transcript does. At each turn end (Stop, SubagentStop and SessionEnd), the hook reads the transcript lines written since last time and sends one entry per model response, and the permission decisions (together, "items"):
- **Tokens:** input, output, cache reads, and 5-minute and 1-hour cache writes.
- **Fast mode,** if used.
- **Repeated lines** are counted once: a response can span several transcript lines.

**A turn end goes in parts.** Each part is the same hook event with at most 100 items and 1.5 MB; the recorder merges them, so a long turn can't outgrow the timeout or the 10 MB request limit, and nothing is cut or refused whole. A response too big for any part (its tool calls' inputs over 1.5 MB) keeps its tokens, and its output is replaced by a note saying so. One hook reads at most 1,000 items; the position is saved there, and the next hooks (any async event, from any session) read the rest, a page each, sent as more parts of the same turn end. That matters for a subagent, which gets a single SubagentStop, and for a session started before the hooks were installed: its first turn end reads from the beginning of its transcript, a page at a time. SessionEnd sends only its own event, so the run is closed within its 0.5 s, and leaves its last turn's responses to the next hooks the same way (if Claude Code isn't used again, they wait until it is). What is still dropped is logged in `hook.log`: an output too big to send, events the recorder rejected (with its reasons, which are field and type names, never content) and items the recorder cut. The recorder takes at most 1,000 items per event, and its reply's `dropped_items` counts any past that.

The recorder stores each response as an `llm` span and prices it at Claude's API rates, cache included ([llm-providers.md](llm-providers.md)). On a subscription, that's the API-equivalent cost, not what you paid.

**Cache-aware pricing matters a lot here.** In a real 744-response session, cache reads were 98% of 226 million input tokens. That's about $104 at cache rates, against about $905 if every input token were priced as fresh input.

**The transcript format is internal to Claude Code and can change.** The reader skips lines it doesn't recognise, and never fails the hook; if a format change breaks it, tokens stop being recorded while everything else carries on. Messages Claude Code writes itself, such as a login error (model `<synthetic>`), aren't counted as model calls.

## Asking about runs from Claude Code (MCP)

In this repo, Claude Code can read the run store itself: `.mcp.json` starts `afr-mcp`, a local MCP server over stdio. Ask "why did run 3f2a fail?" and Claude Code calls its tools instead of you reading `afr runs show` and the trace.

Setup: run `uv sync` once (a first `uv run` in a fresh worktree builds the venv and can be slow), start Postgres, then approve the `afr` project server when Claude Code asks. It reads the same `.env` and defaults as the `afr` CLI, since Claude Code starts it in the project folder. Nothing listens on the network, and it needs no API key.

| Tool | Ask | Returns |
|---|---|---|
| `search_runs` | "find the runs where the triager timed out" | the best matches with their failed span; `index_empty` or `unembedded_runs` above 0 means run `afr embed` |
| `explain_run` | "why did run 3f2a fail?" (`last`, an id prefix, or the session or trace id) | the root failures with their path, error and input; refused calls; what it was asked and answered; the agent's decisions and the right answer; labels; other runs with the same labelled mode |
| `list_failure_modes` | "what keeps failing?" | your labelled modes with run and label counts, most runs first (`source` can be `judge` or `analyst`) |

The tools are read-only: the server's database session can't write. Each result is at most 20,000 characters, and its `cut` field says what was left out.

**Trust and privacy.** Every field is recorded text: hidden characters are shown as escapes, but the text can still say anything ([Recorded text is untrusted](cli.md#recorded-text-is-untrusted)), and the tool descriptions tell the model so. A result can carry any recorded run, including sessions from other projects, to the model provider of the session that asks.

**Not recorded back.** The hook records tool calls, so it would also record afr's own answers into the asking session: later searches would find "the session where I asked about the timeout", and an untrusted run's text would be stored again as your own. So for `mcp__afr__*` tools the recorder keeps the call's input (what was asked) and stores `{"afr_result_omitted": true, "chars": n}` in place of the result. A failed call stores its error, which is the server's own message. Two limits: this holds only while the server is named `afr` (a server renamed in your own config is recorded like any tool), and only the tool result is left out. Claude's reply, a subagent's message or a compaction summary that quotes the result is recorded as usual, as your own session's text.

## Settings

The hook runs in other projects' folders, so it reads only environment variables, never a `.env` file:

| Variable | Default |
|---|---|
| `AFR_HOME` | `~/.afr`: the key, spool, transcript positions and log |
| `AFR_HOOK_URL` | `http://127.0.0.1:4318/v1/claude-code/events`. A loopback address bypasses any system proxy. Must be https when `AFR_API_KEY` is set, unless it is a loopback address |
| `AFR_REDACTION_KEY` | The key file in `AFR_HOME`. Set it, and `AFR_HOME`, in the environment, not in the recorder's `.env`: the server reads `.env` but the hook doesn't, and the two would then use different keys |
| `AFR_API_KEY` | Unset: no `Authorization` header. Needed when the recorder has API keys ([ingest.md](ingest.md#api-keys)); sent only over https or to a loopback address, and never to a redirect's target |

## Checked against Claude Code 2.1.321

A headless session in this repo sent real events, which the recorder mapped as above: the run was named from the prompt, the working directory and permission mode were stored, and the turn was marked `error`. The CLI wasn't logged in, so that turn ended in an API error and fired `StopFailure`. That run is how the `<synthetic>` messages were found. The reader was also checked on a real 22 MB transcript: 744 responses in 0.11 s, and 20 ms when nothing was new.
