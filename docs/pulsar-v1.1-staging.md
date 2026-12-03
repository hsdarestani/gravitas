# Pulsar V1.1 staging acceptance

## Scope and implementation

| V1.1 component | Implementation |
| --- | --- |
| Public gateway, router and context composer | Existing public endpoint and Guide, with intent-aware budgets, scope and a bounded evidence set |
| Public knowledge | Read-time projection from synchronized public pages and current published topics, translations, essay slots and Labs. Each evidence section has a content checksum and source revision. PostgreSQL ranks text using full-text search. |
| Model gateway | Existing Harness and provider abstraction. The isolated signed Workers AI transport uses the configured fast, general and deep model tiers and one shared staging budget. |
| Lab registry and command policy | Versioned Brain Map manifest, active publication and browser session checks, typed parameters and bounded plans |
| Executor, adapter and receipts | Existing opaque Lab iframe and bridge. The host dispatches one signed-plan step at a time and sends the correlated simulator receipt to Django. State is read from the same adapter the manual controls use. |
| Output and observability | Exact public links, narrow Lab scope, checked effect and revision, bounded local history, and structured evidence, latency and usage telemetry |

Managed staging projects static knowledge from the same immutable `.staging-public` tree that Nginx serves. The /site and / aliases resolve to one homepage snapshot. A release switch changes the tree and invalidates the process cache. Topic, essay and Lab changes are read from their authoritative publication records. Withdrawal removes access on the next retrieval. This avoids an additional staged database migration or index queue. Production retains deploy-time `sync_public_pages --source <revision-root>`. For environments that maintain database snapshots, `sync_public_pages --check --source <source>` reports missing, stale and obsolete rows. Staging retrieval uses the prepared tree directly, and can operate with an empty snapshot table.

Brain Map is an original schematic. Anatomy and pathway text use the NINDS Brain Basics reference and *Anatomy of the visual pathways* (PMID 23733119). The selected regions illustrate a lateral view, and the pathway uses a separate schematic. A subject-matter review of the authored illustration and localization is part of human acceptance.

## Staging-only installation

1. Deploy the feature SHA through GraviQuest Managed Staging after exact Platform CI and the QA slot and environment approval gates.
2. As the staging Lab Studio administrator, choose **Publish Brain Map on staging**. The first call creates the draft and revision and publishes through the same validated Lab Studio service. The software preserves any existing Brain Map record and published history. A staging operator can also run `python -m django install_brain_map --publish-staging` under the active staging settings and service identity.
3. Check `/api/labs/brain-map/`, the Lab catalog at `/lab` and the direct route `/lab?lab=brain-map`.
4. Use the existing staging-only Worker signing identity and `GQ_STAGING_PULSAR_ENABLED`. The stage configuration permits only configured models and disables third-party billing by default. Keep the existing Ed25519 public key registered with the staging Worker and the private PEM owned by the staging service identity at the configured path with mode 0600. Keep the signature requirement and trusted endpoint in place.
5. The shared budget file is `pulsar-public-budget.json` in the stage state directory. Keep it owned by the staging service identity, with mode 0600 and writable through the existing systemd `ReadWritePaths` drop-in for that file. Preserve the existing counters and signing identity across code deployments. Verify the drop-in after a restart. The signed Worker rejects unsigned requests. Record the deployed Worker revision and verify Gemma non-thinking behavior before comparing inference.
6. Run `benchmark_pulsar_public --budget-only` under the stage service identity before any live inference. Reserve 12 calls for the Brain Map browser suite and account for the minute burst cap in separate batches. Named-owner authentication is required on the staging controller. Keep stage credentials scoped to staging.

## QA and rollback

- Verify the release SHA from authenticated `/api/staging/release/`, then check `/api/health/`, the staging noindex header, login, Workspace V2, previously published Labs, Lab Studio revision history and topic/essay navigation.
- Ask public Pulsar an exact navigation question, a DOI verification explanation, a current-section follow-up, and equivalent Persian and German questions. Verify reading-level scope, current publication availability, and support for each source link.
- Run `evaluate_pulsar_public --questions-only` for the fixed question bank or `evaluate_pulsar_public` for ranked evidence checks using current publications. Its keyword/page matches are retrieval proxies. Human reviewers should score answer quality, citations and source recall separately.
- Run `scripts/test-brain-map-browser.cjs` with `BRAIN_MAP_URL` for the deployed origin, a local authorized `BRAIN_MAP_STORAGE_STATE`, and `BRAIN_MAP_LIVE_PROVIDER=cloudflare-ai-gateway` to require live model selection. Set `BRAIN_MAP_SCREENSHOTS` to a local output directory if needed. The test checks rendered state, receipts, read-only questions, keyboard interaction, the pathway, manual state synchronization and mobile overflow.
- Compare legacy, no-context, URL Context, equivalent manual evidence, and retrieved evidence under the same questions and budgets. Compare a second eligible model with identical retrieved evidence. Record provider/model, revision, answer, latency, usage, source accuracy and blinded human preference. Use only independently verified public URLs for URL Context.
- If the essential checks fail, use **GraviQuest Managed Staging** to roll back to the previously verified SHA with the required one-time QA release. If needed, withdraw the Brain Map snapshot through ordinary staging Lab Studio unpublication during rollback. The fixture leaves the staging account data and revision history intact.

## Managed release controls

The protected control branch is `ops/staging-release-control`. Submit the SHA, confirmed current SHA and exact successful Platform CI run in `ops/staging/request.json` through a staging-control PR. The owner-approved `workspace-staging` environment and the one-time QA release window are both required. The fixed host operator validates and consumes the window for the current SHA; owner approval in GitHub is a separate gate. Use the staging-scoped infrastructure authorization to open the window. Prior completed windows are consumed and cannot be carried forward to a different baseline.

After the switch, verify the authenticated release endpoint, HTTPS health, public site, staging data services, public Lab publication, the stage runtime budget allowance and the browser suite. Preserve QA data and the previous managed revision for a rollback.
