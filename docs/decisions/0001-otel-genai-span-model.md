# 1. OpenTelemetry GenAI conventions as the span model

- **Status:** Accepted
- **Decided:** 2026-11-04, in the [plan](../PLAN.md#key-decisions)

## Context

The recorder has to take runs from agents it doesn't control: the issue triager (LangGraph, later the OpenAI Agents SDK), any other OpenTelemetry-instrumented agent, and Claude Code sessions, which emit hook events rather than traces. Each source naming steps, tokens and errors its own way would mean one parser per agent.

## Decision

Store every run as a tree of spans shaped by the OpenTelemetry GenAI semantic conventions (`gen_ai.*`). The ingest endpoint takes standard OTLP/HTTP, so an instrumented agent needs no custom code. The mapping ([`ingest/mapping.py`](../../src/flight_recorder/ingest/mapping.py)) also reads OpenInference attributes (`openinference.span.kind`, `llm.*`, `input.value`), which most LangChain instrumentation emits. Claude Code hook events go to their own endpoint and are mapped into the same runs and spans.

## Alternatives

*Written down on 2026-12-03: the plan recorded the decision, not what was weighed against it, except where a source is linked.*

- **A recorder-specific span format with an SDK.** Every agent would need code written against it; an agent that already exports OpenTelemetry would need it twice. Not pursued.
- **OpenInference as the canonical model.** Accepted as an input instead, so neither family of instrumentation is second class.

## Consequences

- Both triager versions recorded through the same endpoint, LangGraph with OpenInference's LangChain instrumentor and the Agents SDK with its own, with no change to the recorder ([ingest.md](../ingest.md)).
- Attribute names in either family can change between versions. Every raw attribute is also kept in JSONB, so an attribute the mapping doesn't know yet is still stored.
- Claude Code's ids aren't OTel ids; the schema keeps the source's id in `external_id` per source ([schema.md](../schema.md#design-decisions)).
