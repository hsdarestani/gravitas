# Website analytics release / acceptance

Production only: `https://graviquest.com`. Container `GTM-TXJMFP72`.
Observed GA4 destination: `G-VFS0J0GFZB`.
The site owner approved the existing Google tag configuration and standard
automatic event/behavioral measurement on 2026-12-26. No Google account
changes are required. Actual collection must be verified after release.

## Audit

- Static public HTML, shared assets and published content template; existing
  first-party Lab consent (`gravitas:consent:v1`) remains independent.
- No previous GA/GTM/gtag installation was found in the repository or sampled
  production homepage. The published GTM script returned HTTP 200 and references
  G-VFS0J0GFZB. Its configuration includes enhanced measurement, automatic
  user-provided data detection and email redaction.
- Consent Mode v2 uses analytics_storage granted only after explicit website
  analytics opt-in; ad_storage, ad_user_data and ad_personalization remain
  denied. No custom user ID, user_data, form values or private annotations
  are provided to Google. Google's published consent behavior disables
  advertising-related user-provided data when ad_user_data is denied.
- No canonical, robots, verification or nginx provisions were changed.
  See the SEO validation workflow; account/DNS verification is independent.

## Site implementation

One shared deferred script in each eligible public document head and the
published content template. Google’s web container bootstrap is delayed
until explicit consent (basic mode); its async script is appended to the head.
The unconditional noscript tracking iframe is omitted because without
JavaScript we cannot obtain or validate consent. No external tag, pixel,
DNS preconnect or consent ping is emitted before consent.

The published Google tag owns automatic page views, browser-history
measurement and standard behavioral events. There is no second gtag.js
installation, no manual page_view or gq_page_view events, and no
send_page_view override. The consent loader runs only once per document.

Website analytics consent expires after 180 days and is stored separately
from Lab. Privacy choices lets users withdraw; the GA destination is
disabled, GA cookies cleared and the document reloaded to unload the runtime.
The route allowlist and exact HTTPS origin exclude admin, account, workspace,
staging and previews. Signed-in sessions and webdriver browsers are excluded.
The separate Discourse forum is not included.

To protect privacy, only ordinary public route and campaign parameters with
simple slug values are eligible; unknown or sensitive URL parameters and
unsafe fragments prevent tag loading. Referrer query strings and private
same-origin referrer paths are not passed as custom analytics metadata.
History safety listeners disable the tag on unsafe navigation. These are
privacy guards, not custom tracking. The privacy notice describes automatic
interaction measurement. Verify all real Google requests for PII after release;
do not infer the contents of network requests from the data layer alone.

## Deployment and validation

- Local: `node --test tests/website-analytics.test.cjs`,
  `node scripts/test-extensionless-urls.mjs`, `node --check assets/website-analytics.js`.
  Unit tests never reach Google. Confirm GitHub CI on the exact candidate.
- Follow the protected staging-control release workflow described in
  docs/qa/prelaunch-production-stabilization.md. Preserve the active staging
  candidate until its owner releases the slot; apply only the analytics diff
  atop the preserved staging tree with successful Platform CI evidence.
  Confirm the actual live staging revision and rollback evidence. Then follow
  main branch review and `workspace-production` environment approvals.
- Staging must not send analytics traffic, even with saved consent. No
  production collection is expected until the code is deployed.

## Confirm real production collection

After approved production deployment, use a normal (not webdriver) private
browser, logged out, with blockers disabled. DevTools Network + Preserve log:
1. Before choosing and after rejecting, no gtm.js, g/collect or GA cookies.
2. Open Privacy choices and accept. Confirm one asynchronous
   gtm.js?id=GTM-TXJMFP72 and a successful GA page_view request.
3. https://tagassistant.google.com/ > Add domain > https://graviquest.com >
   Connect; grant website analytics. Check GTM-TXJMFP72, G-VFS0J0GFZB,
   analytics consent granted and ads denied. If the Preview tool adds
   query parameters, use a clean URL once connected.
4. Navigate between Home, About, Topics, Topic, Lab and Community; back/forward
   and reload. Check no duplicate page_view is fired for a single navigation.
   Standard GA browser-history events may include in-page section changes.
5. Inspect g/collect requests for tid=G-VFS0J0GFZB, en=page_view, expected
   routes and privacy. Verify all automatic events, not just page views,
   contain no personal identifiers, form values, raw private URL parameters,
   authentication data or annotations. Use harmless test markers, never real
   personal data. Stop and investigate unexpected PII or duplicates.
6. GA4 at https://analytics.google.com/ > intended property > Reports >
   Realtime: confirm events. Admin > DebugView with Tag Assistant debug mode
   can identify event parameters. Record time, destination and actual event
   evidence; no separate GA account configuration is needed.
7. Withdraw; verify requests cease, GA cookies removed, reload does not
   reactivate. Check local previews, staging, private routes and automated
   tests have no analytics requests.
8. Compare the existing Performance Budget workflow and browser traces.
   The loader is deferred/async; no third-party tag is loaded before opt-in.

Only describe analytics as operational after successful real collection and
privacy validation.

References:
- https://support.google.com/tagmanager/answer/14847097
- https://developers.google.com/tag-platform/security/concepts/consent-mode
- https://support.google.com/analytics/answer/13802165
- https://support.google.com/analytics/answer/7201382
