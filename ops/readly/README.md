# Readly Phase 3 isolated production pilot

This directory is excluded from the Gravitas application deployment. No staging QA slots or GraviQuest application database are used.

## Reviewed release

- Application: hsdarestani/readly-web, commit 2eb9ab0b37e9aa59718a8af2bd56fe22c8f363d7.
- Tag: readly-web-v0.3.1 (verified against the commit).
- Packaging run: 48976937515; artifact 16617867454.
- Image manifest: sha256:785e489fdea1afc6e7985c80bbcb097054126f7ca9f9290238c9cc173f8f3d09.
- Configuration: sha256:a9db083a374fc61cef7f74b4e33588a536a1b12fb891e983f7fd39765012f1a1.
- Original artifact ZIP SHA-256: 9cf34a41b3b87cfbbc01e62f85e9dd28d0cfd1d5db57a143e2dfc1e3a5f6b242.

The independent verifier checked the downloaded ZIP against the Actions digest, both file checksums, the git archive's exact source-commit comment, all image blobs, labels, platform, and Docker compatibility manifest. The private source/image are never committed or uploaded to the public infrastructure repository.

## Gate configuration

Preserve the existing workspace-production environment (main-only, required owner review, no admin bypass). The workflow has no production secrets in PR validation.

- DEPLOY_SSH_HOST_FINGERPRINT: environment **variable**. Historic pin is in owner-merged protected staging bootstrap PR #498 dated 2026-12-10 and agrees with the 2026-12-11 assessment. Neither staging infrastructure nor its credentials are used. Do not permit an absent fingerprint or trust new discovery by itself.
- READLY_ARTIFACT_TOKEN: environment **secret**, a short-lived fine-grained credential restricted to readly-web with Actions Read and Contents Read only. Used only on the authorized runner; not sent to the server.
- Existing DEPLOY_HOST, DEPLOY_USER, DEPLOY_PORT (defaults 22) and DEPLOY_SSH_KEY are reused without moving credentials.

The inspect operation checks only required software and Readly route/port/storage conflicts and backup tooling presence. It never reads credential contents or repairs unrelated services.

## Remaining deployment gates

The reviewed v0.3.1 has strict Host validation, secure/persistent/revocable sessions, scoped identities and exports, file-type and request-size restrictions, and a 1,000-document count cap. Source inspection found no aggregate byte quota. The dedicated filesystem enforces the pilot-wide 10 GiB storage limit. Separate per-library byte quotas require a future release. Public registration and project integration stay disabled.

The pilot uses a dedicated PostgreSQL instance and a persistent 10 GiB filesystem shared only by its database and document data. Automated backups and restore verification are deferred by the owner for this pilot. A host or disk failure can permanently lose pilot data. Rollback disables the Readly route and services and retains the pilot filesystem.

Protected host inspection succeeded before provisioning. The old fixed port 18081 was unavailable. Provisioning selects an unused port in 18081–18089, binds it only to loopback, and records the binding for the health check and Nginx route.

## Protected operations in order

Run operations on `main` and obtain owner approval in `workspace-production`. The concurrency group is shared with the existing production deployment.

| Operation | Purpose |
|---|---|
| inspect | Confirm software, route, port and storage prerequisites against the trusted host pin. |
| verify-release | Download the pinned artifact privately and verify its ZIP, image, config and source identities. Provision repeats this verification before use. |
| provision | Run the disposable runtime check, then start the unpublished Readly application, isolated PostgreSQL and five-minute host health checks. |
| sync-testers | Apply the current approved GitHub ID list and restart only Readly Web. Removed IDs immediately lose their Readly sessions and their libraries are retained. |
| activate | Verify the persisted Docker loopback binding, readiness and host monitor before enabling authenticated HTTPS with a renewable certificate. |
| refresh-ingress | Report recent Readly HTTP rejections, update the active Readly vhost and verify TLS, access controls and sibling service baselines. A failed ingress verification restores the previous vhost. |
| health | Verify liveness, loopback-only readiness, database connectivity, resource limits, free disk and swap. After activation also check TLS and recent HTTP errors. Host failures appear in the Readly systemd unit and journal. |
| rollback | Disable the Readly ingress, health timer and services while retaining persistent data. |

Required settings in [workspace-production](https://github.com/hsdarestani/gravitas/settings/environments/30256744517/edit):

- Secret READLY_ADMIN_PASSWORD: dedicated owner-generated URL-safe random secret, 24–128 characters. The operator password is separate from tester access.
- Variables READLY_GITHUB_CLIENT_ID and READLY_GITHUB_USER_IDS, plus secret READLY_GITHUB_CLIENT_SECRET: a dedicated GitHub OAuth application and the list of approved immutable numeric GitHub user IDs. Set the OAuth callback to `https://readly.graviquest.com/login/github/callback` and leave device flow disabled. Initial approved user IDs are `45485005` (hsdarestani) and `82913908` (SajadAghapour), confirmed against GitHub's user API.
- Testers use their own GitHub accounts from any network. Readly requests no scopes, checks its ID allowlist before issuing a session, and keeps personal libraries separate. The operator credential stays with the owner. Public registration and GraviQuest integration are disabled for the pilot.
- The production workflow checks public HTTPS liveness and certificate validity every 30 minutes. Set `READLY_MONITOR_ENABLED=false` to pause the schedule. The `external-monitor` dispatch option runs the same check without production secrets or an environment approval. Review failures in the Actions run history.

The workflow pins run 48976937515, artifact 16617867454 and its exact ZIP digest. The official PostgreSQL 18 image is resolved in disposable CI and its immutable digest is persisted on the dedicated host.

The pilot requires real runner/host acceptance before exposure; local syntax and synthetic archive checks do not prove runtime provisioning, HTTPS, or live browser behavior.
