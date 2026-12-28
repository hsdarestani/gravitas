# Global SSO LMS acceptance checkpoint

Status: implementation remains protected by the existing production release controls. This checkpoint records the LMS redirect diagnosis and the owner-only acceptance step that is still required. It does not mark Global SSO complete.

## Scope

This runbook covers the Production LMS at `learn.graviquest.com` and the GraviQuest issuer at `https://graviquest.com/api/oidc`. It does not change Staging configuration, account mappings, cookie policy, logout behavior, or the existing Forum and Nextcloud integrations.

## Callback and session contract

| Phase | Source | Required result |
| --- | --- | --- |
| LMS launch | `backend/core/openedx_sso.py`, `launch_url` | The LMS starts the registered OIDC client and keeps the course path as a local `next` value. |
| Core authorization | `backend/core/oidc_provider.py`, `oidc_authorize` | An authenticated, verified Core user receives a one-time code bound to the current Core session. |
| Token exchange | `backend/core/oidc_provider.py`, `oidc_token` | The LMS receives a signed ID token with `sub=gravitas:<core-user-id>` and a 64-character session identifier. The token is bound to the same Core login. |
| LMS account binding | `ops/openedx/graviquest_identity.py`, `protect_link` | An existing OIDC mapping must point to the same LMS user. A first link is accepted only from an authenticated existing learner through the Account Settings entry. Email matching alone is rejected. |
| LMS session creation | `ops/openedx/graviquest_identity.py`, `bind_session` | The LMS session stores the learner ID, stable GraviQuest subject, and session identifier under `graviquest_oidc_session`. |
| Request validation | `ops/openedx/graviquest_identity.py`, `SessionCheck` | Each authenticated LMS request checks the session identifier against Core. A revoked or expired Core session logs the learner out and returns an explicit 401 response. |

The existing exchange test covers the signed token, client isolation, explicit account linking, session binding, request validation, and logout revocation contract in `ops/openedx/exchange_test.py`.

## Redirect diagnosis

The public LMS behavior has two separate meanings.

1. `apps.learn.graviquest.com/catalog` is a public catalog. Reaching it does not demonstrate that an LMS session exists.
2. An unauthenticated request to `https://learn.graviquest.com/dashboard` returns a redirect to `/login?next=/dashboard`. This is the LMS native login guard.

The code identifies the following redirect causes.

- When the GraviQuest subject has no existing LMS `UserSocialAuth` row, `protect_link` raises `PermissionDenied`. The LMS provider cannot create or link an account from the GraviQuest email alone, so the browser returns to the LMS login flow.
- When the mapping exists but the LMS session is absent, the native dashboard guard returns `/login?next=/dashboard`.
- When the mapping exists and the LMS session is present but Core has revoked the session, `SessionCheck` calls `/api/oidc/openedx/`, logs the learner out, and returns 401. This is a revocation result, not a silent account substitution.

The catalog redirect observation by itself cannot distinguish the first two cases. The owner account must complete the explicit LMS Account Settings link or the protected LMS host diagnostic must inspect the existing mapping. No automatic email linking, duplicate learner creation, or cookie-security relaxation is permitted.

## Owner acceptance sequence

Use the existing owner account in the Production browser.

1. Sign in to the existing LMS learner account through the native LMS login. Use the already delivered recovery path if the learner password is not available.
2. Open LMS Account Settings and choose the GraviQuest provider. This is the explicit account-link action recognized by `protect_link`.
3. Return to `https://learn.graviquest.com/dashboard`, refresh once, and open the enrolled course.
4. Open the dashboard in a second tab and after a normal refresh. The same LMS learner identity must remain active.
5. From GraviQuest, Forum, Nextcloud, Readly, and LMS, verify that the displayed account maps to the same stable Core subject. Verify Studio only for an authorized role.
6. Perform unified logout and confirm that LMS, Studio, Forum, Nextcloud, Readly, and Core no longer accept the session. A later navigation must not silently authenticate again.

The contributor acceptance with Sajad remains separate and must not be inferred from the owner check.

## Protected diagnostic output

Run the existing `inspect-lms-owner` operation from the protected `sso-readiness.yml` workflow before any account mutation. It is read-only and reports only sanitized learner state and allowlisted delivery flags. The operation must confirm one existing, active, non-privileged learner and a single stable OIDC mapping before the acceptance sequence is considered complete.

Do not print learner email addresses, passwords, OIDC secrets, session tokens, raw SMTP lines, or private course content. Do not run `repair-lms-mail`, `activate-lms`, or any account mutation as a substitute for the explicit Account Settings link.

## Checkpoint evidence

The following checks passed against the SSO branch baseline before this runbook was added.

```text
DJANGO_SETTINGS_MODULE=gravitas_backend.test_settings \
python -m django test core.test_oidc_sso --noinput -v 1
30 tests passed

python -m py_compile \
  backend/core/openedx_sso.py \
  backend/core/oidc_provider.py \
  ops/openedx/graviquest_identity.py \
  ops/openedx/exchange_test.py
```

The LMS-specific exchange test requires the Open edX social-auth dependencies and should run inside the pinned Tutor LMS validation environment. Its local absence from the generic GraviQuest test image is an environment limitation, not a test failure in the LMS image.

## Completion gate

Global SSO can be marked complete only after the owner has completed the explicit learner link and the live dashboard, Studio authorization, session persistence, refresh, expiry recovery, and unified logout checks. A successful catalog redirect, a green Core OIDC test suite, or a merged branch does not satisfy this gate.
