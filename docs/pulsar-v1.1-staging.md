# Pulsar V1.1 staging acceptance

## Scope and implementation

| V1.1 component | Implementation |
| --- | --- |
| Public gateway, router and context composer | Existing public endpoint and Guide, with intent-aware budgets, scope and a bounded evidence set |
| Public knowledge | Read-time projection from synchronized public pages and current published topics, translations, essay slots and Labs. Each evidence section has a content checksum and source revision. PostgreSQL ranks text using full-text search. |
| Model gateway | Existing Harness and provider abstraction. Staging can opt into a separate Gemini key and a shared daily budget. The main provider settings remain disabled there. |
| Lab registry and command policy | Versioned Brain Map manifest, active publication and browser session checks, typed parameters and bounded plans |
| Executor, adapter and receipts | Existing opaque Lab iframe and bridge. The host dispatches one signed-plan step at a time and sends the correlated simulator receipt to Django. State is read from the same adapter the manual controls use. |
| Output and observability | Exact public links, narrow Lab scope, checked effect and revision, bounded local history, and structured evidence and command telemetry |

The read-time projection avoids a schema migration on the shared QA database. Updates, restores and withdrawals committed through the existing publication services take effect on the next retrieval. Static public page files continue to use `sync_public_pages --source <revision-root>`. There is no independently stored search index or asynchronous index queue. Semantic retrieval is deferred.

Brain Map is an original schematic. Anatomy and pathway text use the NINDS Brain Basics reference and *Anatomy of the visual pathways* (PMID 23733119). The selected regions illustrate a lateral view, and the pathway uses a separate schematic. A subject-matter review of the authored illustration and localization is part of human acceptance.

## Staging-only installation

1. Deploy the feature SHA through GraviQuest Managed Staging after exact Platform CI and the QA slot and environment approval gates.
2. As the staging Lab Studio administrator, choose **Publish Brain Map on staging**. The first call creates the draft and revision and publishes through the same validated Lab Studio service. The software preserves any existing Brain Map record and published history. A staging operator can also run `python -m django install_brain_map --publish-staging` under the active staging settings and service identity.
3. Check `/api/labs/brain-map/`, the Lab catalog at `/lab` and the direct route `/lab?lab=brain-map`.
4. An authorized host operator can enable live inference by setting `GQ_STAGING_PULSAR_ENABLED=1`, provisioning `GQ_STAGING_PULSAR_GEMINI_KEY` independently, and selecting `GQ_STAGING_PULSAR_GEMINI_MODEL` under staging application configuration. `GQ_STAGING_PULSAR_DAILY_CALLS` defaults to 40 and is capped at 160. The staging service user needs write access to its budget file in the existing staging state directory. Keep normal provider keys empty. Use synthetic/public test questions. No production key, billing activation or quota increase is required by the implementation.
5. Verify the approved stage-only provider, model and budget before beginning live evaluation. A response labeled `script` is the offline map guide. The staged controller requires a signed-in user.

## QA and rollback

- Verify the release SHA from authenticated `/api/staging/release/`, then check `/api/health/`, the staging noindex header, login, Workspace V2, previously published Labs, Lab Studio revision history and topic/essay navigation.
- Ask public Pulsar an exact navigation question, a DOI verification explanation, a current-section follow-up, and equivalent Persian and German questions. Verify reading-level scope, current publication availability, and support for each source link.
- Run `evaluate_pulsar_public --questions-only` for the fixed question bank or `evaluate_pulsar_public` for ranked evidence checks using current publications. Its keyword/page matches are retrieval proxies. Human reviewers should score answer quality, citations and source recall separately.
- Run `scripts/test-brain-map-browser.cjs` with `BRAIN_MAP_URL` for the deployed origin, a local authorized `BRAIN_MAP_STORAGE_STATE`, and `BRAIN_MAP_LIVE_PROVIDER=gemini` to require live model selection. Set `BRAIN_MAP_SCREENSHOTS` to a local output directory if needed. The test checks rendered state, receipts, read-only questions, keyboard interaction, the pathway, manual state synchronization and mobile overflow.
- Compare legacy, no-context, URL Context, equivalent manual evidence, and retrieved evidence under the same questions and budgets. Compare a second eligible model with identical retrieved evidence. Record provider/model, revision, answer, latency, usage, source accuracy and blinded human preference. Use only independently verified public URLs for URL Context.
- If the essential checks fail, use **GraviQuest Managed Staging** to roll back to the previously verified SHA with the required one-time QA release. If needed, withdraw the Brain Map snapshot through ordinary staging Lab Studio unpublication during rollback. The fixture leaves the staging account data and revision history intact.
