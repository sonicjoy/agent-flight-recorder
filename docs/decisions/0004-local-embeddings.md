# 4. Local embeddings

- **Status:** Accepted
- **Decided:** 2026-11-04, in the [plan](../PLAN.md#key-decisions); the model choice was re-checked on 2026-11-13 in the [error analysis](../evals/error-analysis.md#can-search-find-these-runs)

## Context

`afr search` finds runs by describing them, which needs an embedding for each run. The quickstart and CI must work without an API key, results should be the same from one run to the next, and recorded runs shouldn't leave the machine to be embedded.

## Decision

Embed locally with bge-small-en-v1.5 through fastembed (ONNX, on the CPU): 384-dimension vectors, model files pinned to one Hugging Face revision so a changed upstream repo can't swap the model ([search.md](../search.md)).

## Alternatives

*Written down on 2026-12-03: the plan recorded the decision, not what was weighed against it, except where a source is linked.*

- **A hosted embedding API.** Needs a key in CI and the quickstart, sends run text to a third party, and its model can change underneath stored vectors.
- **bge-base-en-v1.5 (768-d), measured.** On 20 retrieval queries, recall@5 was 0.81 for bge-small and 0.77 for bge-base. bge-base would also need a migration to 768 dimensions and three times the download.

## Consequences

- Search finds runs by topic (recall@5 0.98) much better than by what the agent decided (0.60), and can't tell a wrong decision from a right one: a run summary holds the agent's answer, never the truth. Finding failures is left to statuses, grades and labels ([plan](../PLAN.md#from-runs-to-an-eval-suite)).
- The first `afr embed` downloads the model; after that it runs offline.
- Twenty queries is a small set. `afr search-check` reruns the comparison when the corpus or the summaries change.
