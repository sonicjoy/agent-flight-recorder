# 5. Provider-agnostic LLM layer

- **Status:** Accepted
- **Decided:** 2026-11-04, in the [plan](../PLAN.md#key-decisions); built on 2026-11-05 ([llm-providers.md](../llm-providers.md))

## Context

The agents (the demo triager, the analyst) and the LLM judge call models. Development uses Anthropic with a key that never leaves the local `.env`, CI may only use a free Gemini key, and comparing providers is one of the things the eval suite should show.

## Decision

Every agent gets its model from one setting, a spec of the form `<provider>:<model>`: `AFR_LLM_MODEL` for agents and `AFR_LLM_CHEAP_MODEL` for bulk work. Provider names are LangChain's, so a spec maps straight onto `init_chat_model`. The judge is the one exception: it pins its model in its rubric, so saved verdicts always come from the model the rubric names. Per-model prices live in `pricing.yaml`; a weekly workflow compares the Claude rates with Anthropic's pricing page and opens a PR when they differ.

## Alternatives

*Written down on 2026-12-03: the plan recorded the decision, not what was weighed against it, except where a source is linked.*

- **Code written against one provider's SDK.** Simpler until the first switch; then every agent and the judge change.
- **GitHub Models in CI** with the workflow's own token, the original plan. GitHub retired it on 30 July 2026, and on 5 Nov the endpoint answered `200 "OK"` instead of a model reply.

## Consequences

- When no Anthropic credit was available, the corpus and the judge runs used OpenAI and Gemini models with a setting change, not a code change ([harness.md](../evals/harness.md#the-llm-judge-and-its-agreement)). The flip side: the judge's reported numbers are for `openai:gpt-5.4-mini`, not the model its design named.
- Provider differences still surface at run time: the Gemini free tier allowed 15 requests a minute, so batch runs must throttle.
