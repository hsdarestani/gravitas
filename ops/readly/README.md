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

The reviewed v0.3.0 has strict Host validation, secure/persistent/revocable sessions, scoped identities and exports, file-type and request-size restrictions, and a 1,000-document count cap. Source inspection found no aggregate byte quota. The dedicated filesystem enforces the pilot-wide 10 GiB storage limit. Separate per-library byte quotas require a future release. Public registration and project integration stay disabled.

The pilot uses a dedicated PostgreSQL instance and a persistent 10 GiB filesystem shared only by its database and document data. Automated backups and restore verification are deferred by the owner for this pilot. A host or disk failure can permanently lose pilot data. Rollback disables the Readly route and services and retains the pilot filesystem.

Protected host inspection succeeded before provisioning. The old fixed port 18081 was unavailable. Provisioning selects an unused port in 18081–18089, binds it only to loopback, and records the binding for the health check and Nginx route.

## Protected operations in order

Run operations on `main` and obtain owner approval in `workspace-production`. The concurrency group is shared with the existing production deployment.

| Operation | Purpose |
|---|---|
| inspect | Confirm software, route, port and storage prerequisites against the trusted host pin. |
| verify-release | Download the pinned artifact privately and verify its ZIP, image, config and source identities. Provision repeats this verification before use. |
| provision | Run the disposable runtime check, then start the unpublished Readly application, isolated PostgreSQL and five-minute host health checks. |
| activate | Verify the persisted Docker loopback binding, readiness and host monitor before enabling authenticated HTTPS with a renewable certificate. |
| health | Verify liveness, loopback-only readiness, database connectivity, resource limits, free disk and swap. After activation also check TLS and recent HTTP errors. Host failures appear in the Readly systemd unit and journal. |
| rollback | Disable the Readly ingress, health timer and services while retaining persistent data. |

Required settings in [workspace-production](https://github.com/hsdarestani/gravitas/settings/environments/30256744517/edit):

- Secret READLY_ADMIN_PASSWORD: dedicated owner-generated URL-safe random secret, 24–128 characters. The operator password is separate from tester access.
- Variables READLY_OIDC_ISSUER and READLY_OIDC_CLIENT_ID, plus secret READLY_OIDC_CLIENT_SECRET: a dedicated Readly client at an approved HTTPS identity provider. It must support the app's same-origin issuer discovery, RS256, S256 PKCE and client_secret_post. Register `https://readly.graviquest.com/login/oidc/callback` at that provider.
- Restrict client assignments at the provider to named, approved testers. Record successful sign-in with an approved test identity and denied sign-in with an unassigned identity. Readly creates isolated libraries from verified issuer and subject. There is no public registration; testers use single sign-on and the operator credential stays with the owner.
- Repository variable READLY_MONITOR_ENABLED=true after activation to enable public HTTPS liveness and certificate checks every 30 minutes. Review failures in the Actions run history.

The workflow pins run 48886522323, artifact 16574434596 and its exact ZIP digest. The official PostgreSQL 18 image is resolved in disposable CI and its immutable digest is persisted on the dedicated host.

The pilot requires real runner/host acceptance before exposure; local syntax and synthetic archive checks do not prove runtime provisioning, HTTPS, or live browser behavior.
