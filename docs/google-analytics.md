# Website analytics release / acceptance

**Status: disabled pending GTM/GA4 owner configuration and acceptance.**
Production only: `https://graviquest.com`. Container `GTM-TXJMFP72`.
Observed destination: `G-VFS0J0GFZB`. No GA events have been submitted or
verified by this change. Do not mark the integration operational yet.

## Audit (2026-12-26)

- Public frontend is static HTML (no framework or build), with shared assets,
  backend-rendered published content, dynamic public Topic aliases and nginx
  injection of the existing `assets/consent.js`. The latter is also explicitly
  loaded by Lab, with an independent `gravitas:consent:v1` choice.
- No GA, GTM or gtag installation was found in the checked-out website source or
  served production homepage. Existing Lab usage is first-party, and includes
  a distinct account-linked dataset; it was not repurposed for Google.
- A read-only download of the published container
  `https://www.googletagmanager.com/gtm.js?id=GTM-TXJMFP72` returned HTTP 200.
  Its resource names GA destination/tracking ID `G-VFS0J0GFZB` and shows
  automatic user-provided data detection (email, phone, address), history
  events, outbound clicks, forms, downloads, video, scroll and site search
  measurement enabled. Email redaction is enabled but is not a substitute for
  disabling collection. This is incompatible with the proposed manual
  page-view-only contract. A container response establishes a destination ID,
  not property ownership, configuration correctness, or actual event collection.
- No Search Console meta tag or verification file was located in the tracked
  public source or live homepage sampled; DNS verification or other settings
  may exist and are not changed. No canonical, robots, verification or nginx
  directives were edited.

## Source design

One shared deferred script in each eligible public document head and the
published content template. Google’s web container bootstrap is delayed
until explicit consent (basic mode); its async script is appended to the head.
An unconditional noscript tracking iframe is intentionally not installed,
because without JavaScript we cannot obtain or validate consent. No external
tag, pixel, DNS preconnect or consent ping is emitted before consent.

The gate `CONTAINER_REVIEWED` is false until the account owner completes the
following checklist. Once reviewed, enable it only through a separately
reviewed commit; keep the exact HTTPS origin, iframe, webdriver, public-route
and anonymous-session guards. Website consent expires after 180 days and is
stored separately from Lab. Users can withdraw through Privacy choices;
the GA destination is disabled, GA cookies cleared, and the page reloaded
to unload Google's runtime. No credentials or IDs are read for analytics.

Only canonical public page transitions emit `gq_page_view` (once per
transition; returning to a previous page is counted). Changes within a page
such as hash tabs, query filters and same-path replaceState are not page views.
Initial entry with any query string or arbitrary hash is deliberately
excluded from tag loading to reduce URL leakage risk. Published dynamic
content and unfamiliar Topic slugs are grouped under fixed labels. No raw
URL, document title, form values, referrer, identifiers or annotations enter
the event payload. Public pages viewed by signed-in users are excluded
conservatively. Forum is separate Discourse on forum.graviquest.com; workspace,
account/login/signup, brand design reference, admin, raw Lab runtime and
developer previews are not within this integration. Do not install on those
hosts/routes.

## Required Google owner actions (before enabling)

Need access to the Google Tag Manager account/container GTM-TXJMFP72
(Edit + Publish) and GA4 property/web stream G-VFS0J0GFZB
(Editor for configuration, Viewer for Realtime), or an authorized owner
to perform the steps and provide evidence. Confirm stream URL is
https://graviquest.com and that this is the intended property. The measurement
ID is already discovered, not missing.

1. In GTM, audit all tags, destinations, triggers and templates. Keep only the
   reviewed GA4 Google tag for this purpose, linked to G-VFS0J0GFZB. Disable
   Google Ads/other destinations, user data or custom HTML collectors.
2. Google tag settings: disable Allow user-provided data capabilities and all
   automatic detection (including email, phone/address), history changes,
   form interactions, site search, outbound clicks, video, downloads, scroll.
   In GA4 Admin > Data streams > Web stream, disable Enhanced measurement and
   user-provided data collection. Disable ads personalization/Google signals;
   review retention, data-sharing and processing arrangements with the owner.
   Keep email redaction enabled and redact sensitive URL keys as defense in depth.
3. Configure the Google tag to fire once on Initialization, require
   analytics_storage consent, and set `send_page_view` to false.
   Set `allow_google_signals` and `allow_ad_personalization_signals` false.
   Ensure global `page_location`, `page_title`, `page_referrer` are respected
   for all Google tag events, not overwritten with raw browser values.
4. Create three Data Layer Variables:
   `gq_page_location`, `gq_page_title`, `gq_page_referrer`.
   Create ONE GA4 Event tag, Measurement ID G-VFS0J0GFZB,
   event name `page_view`, event parameters `page_location`,
   `page_title`, `page_referrer` mapped to those variables respectively.
   Trigger: Custom Event equals `gq_page_view`, additional consent check
   analytics_storage. No All Pages/history-triggered second page_view.
   No user properties or user-provided data mapping. Review that background
   automatic events (session_start, user_engagement, etc.) use safe page
   metadata and do not capture raw referrer, URL, or user information.
5. Review the data processing terms and privacy disclosure before activation,
   including Google data retention, recipients, and transfer safeguards.
   Publish the reviewed container version and record its version and stream
   confirmation. Do not publish unreviewed account settings.
6. Approve a release-gate change and increment the cache token in public HTML
   if necessary. Test with GTM Preview / Tag Assistant and DevTools before
   approving broader release; revert/disable promptly if unexpected data is
   found. A new arbitrary tag published by a Google account administrator
   can defeat site-side privacy constraints; preserve this container contract.

Google docs:
- https://support.google.com/tagmanager/answer/14847097
- https://developers.google.com/tag-platform/security/concepts/consent-mode
- https://developers.google.com/tag-platform/security/guides/privacy
- https://support.google.com/analytics/answer/12131703
- https://support.google.com/analytics/answer/14077171
- https://support.google.com/analytics/answer/13544947
- https://support.google.com/analytics/answer/7201382

## Deployment / verification

Follow docs/qa/prelaunch-production-stabilization.md: use isolated candidate
branch, confirm staging owner releases the active slot and receipt/revision
of staging, use the protected staging release-control process (not a direct
server deploy), and only then promote the reviewed PR through protected
main / `workspace-production` environment in `deploy.yml`. Do not merge
staging-only changes into main. Staging must never collect Google events.
Before enabling, verify the disabled candidate on staging; retain exact
commit/revision and rollback evidence. The owner must approve production.

Local: `node --test tests/website-analytics.test.cjs`,
`node scripts/test-extensionless-urls.mjs`, `node --check assets/website-analytics.js`.
Tests use local fixtures and never reach Google. GA gating is simulated in
a test VM only, never by a production URL flag.

After approved enabling deploy, in a normal (not webdriver) private browser,
logged out, without blockers, use DevTools Network + Preserve log:
- Open https://graviquest.com/ with fresh storage. Before choosing and after
  rejecting, no gtm.js, g/collect, GA cookies or GA identifiers.
- Reopen Privacy choices and accept. Confirm only one asynchronous
  gtm.js?id=GTM-TXJMFP72 and exactly one GA page_view for the current page.
- https://tagassistant.google.com/ > Add domain > https://graviquest.com >
  Connect, grant website analytics; check detected GTM-TXJMFP72 and
  G-VFS0J0GFZB, Consent tab (analytics granted, ads denied), Google tag and
  exactly one custom-event page_view per eligible page. Preview connection
  may add query parameters; use a clean URL once connected.
- Navigate to About, Topics, Topic, Lab and Community; back/forward, reload,
  hash tabs/query changes. Verify one page_view per canonical page navigation
  and none for section changes or rejected consent. Inspect g/collect for
  `tid=G-VFS0J0GFZB`, `en=page_view`, safe dl/dt/dr and no user data,
  form payload, annotations, query/fragment or auth data. Use a harmless test
  marker (never actual personal data or a real token). Check all automatic
  Google requests, cookies and data layer, not merely custom page_view.
- GA4 at https://analytics.google.com/ > intended property > Reports >
  Realtime: confirm the new page_view events and routes. Admin > DebugView
  with Tag Assistant debug mode: inspect each event and params, no duplicates.
  Record timestamp, published container version, property and event evidence.
- Withdraw consent: verify Google requests cease, GA cookies removed, reload
  does not reactivate. Check staging, local preview, internal routes, signed-in
  session and webdriver tests emit no GTM/GA requests.
- Compare cold and warm page performance before/after on production using
  the existing Performance Budget workflow and browser traces; no blocking
  synchronous Google JS or requests before consent. Verify existing SEO
  checks and Search Console ownership independently.

Only once the actual Realtime/DebugView event evidence and network/privacy
checks pass should Analytics be described as operational.
