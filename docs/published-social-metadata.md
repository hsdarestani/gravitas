# Published Topic and Essay previews

The Topic editor persists the public projection directly in ContentItem: title,
summary, videos[].poster_url (the dedicated Topic's teaser is preferred),
essays[].title/overview_html/image_url and essay_covers[].image_url. Topic 01
essay text comes from the environment-local TopicEssayPublication Markdown
projection. Each new TopicEssayVersion also records the shared cover URL,
alternate text and content digest. Saving a changed cover through Workspace
records the previous published cover if missing from current history, then
appends a revision for each published reading level of that essay. Versions
with no recorded identity retain the current cover on Markdown restore.
An empty snapshot restores the absence of a cover. Restoring a different
cover requires Core admin access as well as the usual Essay permissions.
A changed or missing original file blocks that restore without partial writes.
Media files remain in the existing store. No old snapshots are backfilled.

The public HTML and image endpoint resolve those same records, subject to
published status. Images from the existing public upload names or deployed
assets/img are inspected locally; never fetch arbitrary URLs or private
Nextcloud paths. A missing, unsupported or external image uses the existing
brand default. No new admin fields or media uploads are required. The image
endpoint validates the active published entity and content digest and serves
the exact bytes with their actual raster MIME and dimensions. HTML is no-store;
image URLs change only with image bytes and require revalidation. Previously
distributed caches and original public upload URLs are outside this resolver.

Essay share URLs carry ?essay=N (and preserve #essay-N for human readers).
Fragment-only legacy links remain human-readable but cannot influence crawler
metadata because HTTP requests omit URL fragments. Canonical and alias routing
must be tested through the real reverse proxy, not the static preview server.
Staging's protected vhost must route its existing /topic and fixed dedicated
Topic path to the Django public page handlers, retaining the staging banner and
robots restrictions; its protected operator must review that route change.

Production baseline observed 2026-12-26:
- /topic-is-ai-reliable-in-research returned hardcoded
  /assets/img/topic-01/og-topic.jpg?v=production-1797528198.
- The public record's teaser poster was
  /api/content/media/1bc68bda0cab4632b9d51a26047e6f62.jpg/.
- OG bytes: JPEG 1200x630 SHA-256
  371c1a779c8cbdefcb591235d4433f658f04af2ff4eefc1378d2110b15103ce2.
- Published teaser bytes: JPEG 1280x720 SHA-256
  38495260fe1b4b5e4fabf492539fb9a092fa61a2497bb73c4967018053993076.

Post-deployment acceptance: fetch HTML as an anonymous crawler, check exactly one
of each required canonical/OG/Twitter tag, fetch image and compare SHA-256 with
the public CMS poster; also check a generic Topic, each published essay, legacy
redirect, missing cover fallback and independent Staging image. Telegram's
external preview cache is not controlled by this application.
