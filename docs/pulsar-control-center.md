# Pulsar Control Center on staging

Open Workspace V2 and choose **Admin → Pulsar**, or use `/workspace-v2#page=admin&view=pulsar`. The workspace state endpoint adds the navigation only for a Core owner or administrator and only when observation is enabled on staging. All Control Center APIs use the same session, Core membership, workspace selection, and CSRF controls as Workspace V2. Responses use `private, no-store`.

## Request lifecycle

```mermaid
flowchart TD
  A["Public, Lab, agent or Harness entry"] --> B["Request-local observation"]
  B --> C["Routing, retrieval, selection and adapter dispatch"]
  C --> D["Bounded background queue"]
  D --> E["Staging PostgreSQL projection"]
  E --> F["Core Admin views"]
```

The runtime continues to use the existing Pulsar Harness, Gateway, continuity records, Lab receipts, and structured runtime logs. The Control Center adds one indexed read model for operational metadata and opt-in content. A request ID ties the stages together. The Harness run ID identifies the latest subcall in the list and each recorded routing or inference step for a multi-call agent request. The public controller returns the request ID in a response header and uses the same ID in error logs. The Lab controller correlates signed simulator receipts with the observation. The application stores no provider reasoning traces or HTTP authorization headers.

The Public Guide records real rank scores, publication identifiers and checksums from the retrieval function. The selection step identifies the evidence included in the composed prompt and the returned evidence omitted because it duplicated synchronized page context. The Harness records the continuity it actually selected. Transport adapters record the outbound system and user message fields when dispatch begins, including the output budget. A dispatch attempt can end with a rejection, timeout, or missing provider receipt. The response step contains the validated response where an entry point exposes it. Unobserved steps carry an explicit label. Existing `PulsarRun` history remains available in the user's thread and runtime views. Historical prompts cannot be reconstructed.

## Capture, retention and access

Metadata capture is active on Workspace staging. Set `GQ_PULSAR_CAPTURE_CONTENT=1` in the existing staging service configuration to enable bounded redacted content storage. The default is metadata-only. Forum moderation prompt capture stays disabled. Content is redacted before it reaches the background queue. The operator should use synthetic accounts and authored questions for captured acceptance tests. The inspector identifies incomplete capture, including length limits and detected redactions. Structured metadata omits provider response bodies and raw exception messages.

The Django permission `core.inspect_pulsar_content` is separate from the Core Admin role. A permitted admin can reveal their own captured requests or an anonymous public request. Authenticated conversation and memory text remains limited to the subject. Workspace knowledge reads enforce the object's live ACL. Reveals use a CSRF-protected POST and record an inspection event with the actor, subject where applicable, scope and object identifier. Audit records omit content. `core.run_pulsar_live_evaluation` independently authorizes explicit live test execution.

A lazy, per-worker queue holds up to 256 writes. The request thread only enqueues, and the background writer uses its own database connection. A full queue or database failure logs a diagnostic and may leave an observation incomplete. The dashboard counts observed requests and limits its active count to starts from the last five minutes. It measures latency, source ranking time, context characters and provider-reported token counts when present. Cost is an estimate based on existing provider pricing configuration and reported token counts. Anonymous visitors are excluded from the identified-user count. Absent pricing and usage values are shown as unavailable. Percentiles use up to the latest 5,000 measured response times in the selected period.

`GQ_PULSAR_RETENTION_DAYS` defaults to seven days and accepts one through thirty. Reads enforce the cutoff. The writer and existing stage-only native sync timer prune observations in batches of 500, with a target cap of 20,000 retained observations. Administrative audits remain in the existing ActivityEvent stream. The projection is best-effort across process restarts. A provider call and its serving result never depend on observation persistence.

## Knowledge and evaluation

The public source view reads the same live publication projection as the Public Guide. It shows revision, checksum, source timestamp, section and duplication by checksum. Query mode runs retrieval without inference. The workspace source view is limited to the Core and associated Research workspaces, uses object ACLs and offers provider-free lexical search. Its semantic index timestamp comes from the existing embedding record. Public Forum threads are retrieved on demand by the public guide. They do not have a global thread inventory or searchable index in this interface. The live publication projection normally removes withdrawn sources. The inventory therefore cannot infer the cause when a formerly known source disappears.

Offline evaluation reuses the established public question bank and ranking command. Hit@1, Hit@5 and MRR use the existing keyword/page proxy. Exact source hit rate is computed where an authored URL and section target exists. Results also expose latency, language/category coverage, and the MRR change for comparable stored runs. Historical runs are retained from this UI onward. Older CLI results require separate artifact access. Live evaluation is a CSRF-protected explicit action for authorized operators. It uses the existing signed staging Cloudflare lane, a budget preflight and the shared atomic staging limits, reserves twelve calls for acceptance, and sends identical prompts to each selected tier. History and memory strategies use authored synthetic context. Responses and validated links are available for human citation and answer-quality review. No automatic answer-quality score is assigned.

## Evidence and known limits

- The Stage health check must confirm the new SHA from `/api/staging/release/` using an authenticated Core session. The release control PR must point to a successful exact-commit Platform CI run and name the confirmed current revision. The QA owner must release the current slot, and GitHub's protected `workspace-staging` approval remains required.
- Run `scripts/test-pulsar-control-browser.cjs` with Playwright, `PULSAR_CONTROL_STORAGE_STATE` for a named stage QA account, and `PULSAR_CONTROL_SCREENSHOTS` for screenshots. It covers the actual workspace route, all seven views, desktop and mobile, and a request timeline if an observed request is available. The optional loopback-only fixture can verify authorized content reveal and offline evaluation without using provider quota.
- `core.test_pulsar_control` checks stage-only access, Core roles, workspace and user isolation, CSRF, audit records, aggregation and pagination, offline evaluation, the signed adapter payload, Cloudflare provider quota exhaustion, and the staging quota guard. The adapter tests stub the HTTP transport and run the real signing, budget, retrieval and observation code.
- Provider metrics cover calls that reach the instrumented adapters. Separate decision backends and standalone scripts that bypass the Harness may only have their existing operational logs. An unscoped authenticated request is visible to that user if they hold the Core role. The dashboard avoids guessing identities, unavailable token usage, lost traces, historical scores and context-window capacity.


### Local performance check

The same public request ran 60 times in each mode after warm-up, alternating mode order. Django used SQLite, the real staging adapter signed each request, and the vendor response and budget debit were stubbed. The background queue persisted all 120 instrumented requests. This measures local handler overhead and excludes network and staging PostgreSQL timing.

| Observation mode | P50 | P95 |
| --- | ---: | ---: |
| Disabled | 5.715 ms | 7.878 ms |
| Metadata | 6.480 ms | 8.828 ms |
| Redacted content | 8.197 ms | 11.373 ms |
