# 8. The server makes no LLM calls

- **Status:** Accepted
- **Decided:** 2026-11-18, with the [MCP server design](../designs/mcp-server.md)

## Context

The plan asks for an MCP server that answers "why did run X fail?". The obvious build is a tool that sends the run to a model and returns an explanation. That puts a model key on whatever runs the server, including a deployed instance, and the answer comes from a second model the caller can't see.

## Decision

The MCP server returns data, not explanations: a run's failures and refused calls (`explain_run`), labelled failure modes (`list_failure_modes`), and search (`search_runs`). The calling agent's own model does the explaining. The server runs locally over stdio, and its tools are read-only. The analyst, which does call a model, runs as a local job (`afr analyse`), not in the server.

## Alternatives

From the [design](../designs/mcp-server.md#alternatives-considered):

- **A read-only CLI command called through Bash.** MCP gives discovery, structured results and a read-only allow rule; the query logic is shared, so the command stays a few lines away.
- **Separate `get_run` and `explain_failure` tools.** One `explain_run` view covers both, and works on runs that didn't fail.
- **`list_failure_clusters`.** `list_failure_modes` answers the question from labels, and lists the analyst's labels once it writes them.
- **Similar failures by embedding, and eval cases matched to a run.** Deferred: the model can call `search_runs` with a failure's error text.

## Consequences

- Neither the server nor a deployed instance needs an LLM key.
- The quality of an explanation depends on the calling model, and the server can't check it.
- Answers would loop back: the Claude Code hook records a session's tool results, so the server's answers, including text from untrusted runs, would be stored again as the owner's own work. Ingest keeps the `mcp__afr__*` call but stores a stub in place of its result ([design](../designs/mcp-server.md#self-pollution)).
