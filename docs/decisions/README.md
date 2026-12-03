# Design decisions

Short records of the choices that shape the project: what was decided, what it was weighed against, and what it costs. They come from the plan's [Key decisions](../PLAN.md#key-decisions) and the [design docs](../designs/), which hold the full reasoning.

| # | Decision | Decided |
|---|---|---|
| 1 | [OpenTelemetry GenAI conventions as the span model](0001-otel-genai-span-model.md) | 4 Nov, plan |
| 2 | [One store: Postgres with pgvector](0002-one-store-postgres-pgvector.md) | 4 Nov, plan |
| 3 | [Redact before write](0003-redact-before-write.md) | 4 Nov, plan |
| 4 | [Local embeddings](0004-local-embeddings.md) | 4 Nov, plan; model re-checked 13 Nov |
| 5 | [Provider-agnostic LLM layer](0005-provider-agnostic-llm-layer.md) | 4 Nov, plan |
| 6 | [Build the eval harness before using a library](0006-own-eval-harness-first.md) | 4 Nov, plan; designed 17 Nov |
| 7 | [Eval cases live in git as YAML](0007-eval-cases-in-git.md) | 4 Nov, plan |
| 8 | [The server makes no LLM calls](0008-server-makes-no-llm-calls.md) | 18 Nov, MCP server design |
| 9 | [API keys are hashes in one pinned secret](0009-api-keys-as-hashes.md) | 18 Nov, API key auth design |
| 10 | [The public demo is a file, never the API](0010-public-demo-is-a-file.md) | 30 Nov, replay UI design |

Decisions 1 to 7 were made in the plan before any design doc existed; their records were written on 3 December 2026, and say so where the alternatives weren't recorded at the time. Decisions 8 to 10 summarise the main alternatives from the approved design; the design lists them all.
