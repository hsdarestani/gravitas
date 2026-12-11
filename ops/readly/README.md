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

## Protected operations in order

All dispatches must use main and owner approval in workspace-production. The same concurrency group as the existing production deployment prevents simultaneous changes.

| Operation | Purpose |
|---|---|
| inspect | Confirm software, route, port, storage and backup prerequisites, using the trusted host pin. |
| verify-release | Download the one pinned artifact privately, verify SHA-256 and exact manifest/config/source identity. |
| provision | Disposable production-limit smoke test, then provision an unpublished app and database on a Readly-only isolated network and 10 GiB dedicated filesystem. It refuses pre-existing paths/names. |
| configure-backup | Set up independent encrypted captures, confirmed off-host delivery and independent host health monitoring. Capture immediately. |
| backup-verify | Verify a fresh local ciphertext hash and destination receipts. |
| activate | Require a delivered encrypted backup checksum that has been independently restored, explicit pilot CIDRs, and a valid renewable HTTPS certificate. Only then enable the separate vhost. |
| health | Inspect liveness/readiness, resource limits, DB connectivity, free disk, swap, TLS and backup freshness. |
| rollback | Disable only Readly ingress and application/database/monitor timers, retaining persistent data and backups. Do not delete anything. |

Required settings in [workspace-production](https://github.com/hsdarestani/gravitas/settings/environments/30256744517/edit):

- Secret READLY_ADMIN_PASSWORD: dedicated owner-generated URL-safe random secret, 24–128 characters. Only the owner/operator library is available without a separate OIDC client.
- Variable READLY_BACKUP_RECIPIENT: independently approved age public recipient. The corresponding private recovery identity stays offline.
- Secrets READLY_BACKUP_TELEGRAM_TOKEN and READLY_BACKUP_TELEGRAM_CHAT_ID: specifically authorized private destination. Do not use unrelated bot credentials without approval. Configure separate Readly delivery; no other backup configuration is changed.
- Variable READLY_PILOT_CIDRS: comma/newline separated explicitly authorized public IPv4/IPv6 CIDRs, no universal or private networks. Initial access limited to the owner; authenticate with the operator password. No public registration, OIDC, or integration.
- Variable READLY_RESTORE_CONFIRMED_SHA256: exact ciphertext digest verified after an actual independent restore with the owner-held age identity. Never set from receipt alone.
- Repository variable READLY_MONITOR_ENABLED=true **only after activation**, for off-host checks every 30 minutes. No secret or SSH access in this scheduled job. The health timer independently monitors five-minute internal checks and alerts to the approved destination.

The reviewed release is immutable, and the workflow pins run 48886522323, artifact 16574434596, and its exact ZIP digest. The official PostgreSQL 18 image is resolved in disposable CI and its immutable digest is persisted on the dedicated host.

### Restore evidence

Download all numbered parts and the delivered manifest from the authorized private channel; verify each part hash, concatenate in part order, and verify the complete ciphertext SHA-256 against the manifest. On the established trusted offline recovery computer with encrypted scratch space, age 1.4.0+, Python 3.12+ and a local Docker engine with the exact recorded PostgreSQL image, run `restore-drill.py --archive <ciphertext> --sha256 <confirmed-digest> --identity <offline-key-path> --scratch <encrypted-private-scratch>`. It checks authenticated decryption, manifest hashes, restored filesystem, disposable PostgreSQL restoration, and catalog-to-file consistency. Recover only in the isolated container, no production connections and no published ports. The test logs aggregate counts and digest only. Owner records the actual successful restoration and configures READLY_RESTORE_CONFIRMED_SHA256; never transmit the private key or plaintext backup through GitHub, chat, or Telegram.

The pilot requires real runner/host acceptance before exposure; local syntax and synthetic archive checks do not prove runtime provisioning, off-host delivery, HTTPS, or restoration.
