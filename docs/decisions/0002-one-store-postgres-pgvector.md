# 2. One store: Postgres with pgvector

- **Status:** Accepted
- **Decided:** 2026-11-04, in the [plan](../PLAN.md#key-decisions)

## Context

The recorder keeps runs and their span trees, raw attributes of any shape, embeddings for search, labels and eval results. The plan's definition of done also asks for a quickstart that shows the replay UI with demo runs in under five minutes.

## Decision

Keep everything in one Postgres 16 database with the pgvector extension: relational tables for runs, spans, labels and eval results, JSONB for raw attributes, and an HNSW index over 384-dimension vectors for search ([schema.md](../schema.md)).

## Alternatives

*Written down on 2026-12-03: the plan recorded the decision, not what was weighed against it, except where a source is linked.*

- **A separate vector database** for embeddings. Another service to run, back up and keep in step with the runs it describes.
- **A separate graph or analytics database** for span trees and trends. The span tree is a parent id per row, and the trends the plan needs are per-run aggregates.

The plan names the second and gives the reason for both: fewer moving parts, which keeps the five-minute install achievable.

## Consequences

- `docker compose up` starts one database next to the API and the UI; CI measures the README's quickstart at about 70 seconds from a clean checkout ([quickstart](../designs/quickstart.md)).
- Search results, labels and runs live in one database, and one `pg_dump` backs up every recorded run. The redaction key is kept outside it on purpose ([redaction.md](../redaction.md)).
- Schema changes go through Alembic migrations, and CI refuses an edit to a merged migration (`scripts/check_frozen_migrations.sh`).
- Search quality is limited by what one vector per run can carry (see [ADR 4](0004-local-embeddings.md)), not by the store.
