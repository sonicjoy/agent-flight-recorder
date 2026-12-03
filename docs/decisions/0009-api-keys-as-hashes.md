# 9. API keys are hashes in one pinned secret

- **Status:** Accepted. The auth is built; the Secret Manager wiring waits for the Cloud Run deploy ([#27](https://github.com/sonicjoy/agent-flight-recorder/issues/27))
- **Decided:** 2026-11-18, with the [API key auth design](../designs/api-key-auth.md)

## Context

Until [#25](https://github.com/sonicjoy/agent-flight-recorder/issues/25), the API's only protection was listening on loopback and answering 421 to any request not addressed to a loopback host. That can't survive a deployment. The callers of a deployed instance are the owner's own agents: the Claude Code hook, the triager, OTel exporters.

## Decision

- Random keys, one per caller, sent as `Authorization: Bearer <key>`. The server holds only their SHA-256 hashes, in one setting (`AFR_API_KEY_HASHES`), which comes from one Secret Manager secret pinned to a version when deployed. Revoking a key means a new version without its hash and a redeploy.
- The server decides once, at startup, whether auth is on. With keys, a middleware refuses every route except `GET /healthz` without a valid key, including routes added later.
- Local use needs no key. The server refuses to listen beyond loopback without keys, except through one explicit opt-out (`AFR_INSECURE_NO_AUTH`) for the local compose file, which is refused on Cloud Run.

## Alternatives

From the [design](../designs/api-key-auth.md#alternatives-considered):

- **A Postgres key table with a migration and a CLI.** It buys revocation within seconds; for a recorder only the owner's agents call, a redeploy is acceptable.
- **One plaintext key in Secret Manager.** A dumped environment or a debugging session would expose a working key.
- **Decide by bind address alone, or by the Host guard alone.** Local use must stay key-free, and failing closed must not depend on unverified platform behaviour.
- **A FastAPI dependency per route.** A middleware protects future routes by default.
- **Cloud Run IAM or IAP.** Callers would need Google ID tokens that expire hourly, which the hook and OTel exporters can't renew.

## Consequences

- No key table, no key-management command: a key is made with a documented one-liner and lives in the caller's environment.
- Revocation takes minutes, not seconds.
- All callers have the same rights; there are no read-only keys.
