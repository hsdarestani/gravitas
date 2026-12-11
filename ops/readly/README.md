# Readly Phase 3 isolated production pilot

This directory is excluded from the Gravitas application deployment. No staging QA slots or GraviQuest application database are used.

## Reviewed release

- Application: hsdarestani/readly-web, commit 98e808fb80ce140c8ff1566099920c808bba960c.
- Tag: readly-web-v0.3.0 (verified against the commit).
- Packaging run: 48886522323; artifact 16574434596.
- Image manifest: sha256:7e154363dfcb2ec4bd53c921793b74366415b54964614bd65b99e814e176c309.
- Configuration: sha256:1cefde3bee664bc6d495f5bab562a21bd29a28c2644dc984bb2cda64c61a60d8.
- Original artifact ZIP SHA-256: 482163fc62c24bf81ab56375eceb9b54a313f20af3e38b790f22c19508682189.

The independent verifier checked the downloaded ZIP against the Actions digest, both file checksums, the git archive's exact source-commit comment, all image blobs, labels, platform, and Docker compatibility manifest. The private source/image are never committed or uploaded to the public infrastructure repository.

## Gate configuration

Preserve the existing workspace-production environment (main-only, required owner review, no admin bypass). The workflow has no production secrets in PR validation.

- DEPLOY_SSH_HOST_FINGERPRINT: environment **variable**. Historic pin is in owner-merged protected staging bootstrap PR #498 dated 2026-12-10 and agrees with the 2026-12-11 assessment. Neither staging infrastructure nor its credentials are used. Do not permit an absent fingerprint or trust new discovery by itself.
- READLY_ARTIFACT_TOKEN: environment **secret**, a short-lived fine-grained credential restricted to readly-web with Actions Read and Contents Read only. Used only on the authorized runner; not sent to the server.
- Existing DEPLOY_HOST, DEPLOY_USER, DEPLOY_PORT (defaults 22) and DEPLOY_SSH_KEY are reused without moving credentials.

The inspect operation checks only required software and Readly route/port/storage conflicts and backup tooling presence. It never reads credential contents or repairs unrelated services.

## Remaining deployment gates

The reviewed v0.3.0 has strict Host validation, secure/persistent/revocable sessions, scoped identities and exports, file-type and request-size restrictions, and a 1,000-document count cap. Source inspection found no aggregate byte quota. A dedicated capped filesystem is necessary for an owner/operator-only pilot, with no OIDC or integration settings; multi-user per-library byte policies require a separately reviewed release. Do not enable public registration.

Use a separately capped PostgreSQL instance rather than changing shared application/database access controls. Backups must snapshot PostgreSQL and document state together while the Readly writer is stopped, encrypt to an independently approved recipient, confirm delivery, and rehearse a restore before exposing the service. The existing Smarbiz backup repository supports off-host encrypted delivery but has not yet enrolled the GraviQuest host; never copy other projects' credential files or change their configurations. Do not claim an encrypted-archive restore from a plaintext-only check.

Status: release verified; host inspection/configuration and production provisioning remain separately gated.
