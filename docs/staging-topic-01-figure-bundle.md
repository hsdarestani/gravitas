# Topic 01 editorial bundle — staging only

The two existing Researcher publication slots, overview and deep, retain their
canonical source paths, project IDs, history and public essay identity. The
importer accepts the author's ZIP on the isolated staging host; do not commit
unpublished editorial prose or the supplied assets to the public repository.

## Order of operations

1. Resolve the current protected staging essay recovery and existing project
   mapping. Do not copy production data or choose another project in this command.
2. Stage this exact application revision through the normal reviewer-protected
   QA slot. Use the existing staging service environment and application user,
   not production settings or a production database.
3. Transfer the supplied ZIP privately to a readable temporary staging-host
   path. Run from the deployed backend:
   `python manage.py import_staging_topic_01_bundle /private/stage/Topic1.zip`.
   This validates the bundle, existing source ETags, mapping and media hashes
   without writing. If an existing source/revision differs, review its printed
   SHA256 and supply `--replace-overview-sha` or `--replace-deep-sha` as applicable.
   A canonical note must be edited with its existing editor.
4. Only after review, repeat with `--apply`. If the existing entitled owner's
   native mount is inaccessible, an approved operator can include
   `--repair-existing-project-space` to invoke the existing scoped Team Folder
   reconciliation. It never grants access outside the existing project roles.
5. The public endpoint must return both complete essay snapshots, all ten
   figure components and their captions, no technical metadata or drafting
   notes. Inspect the Researcher view on staging at desktop and 390px mobile,
   including light/dark theme, expanded deeper boxes and citation targets.
   Check the conceptual JPG HTTP responses, layout overflow, and figure
   accessibility labels. Re-run without change to verify no duplicate versions.
   Do not accept the staging candidate before real browser QA.

The author-provided SVGs are self-contained in the saved Markdown (base64 is
storage syntax, not visible prose). Rendering reconstructs only safe elements
and attributes; uploaded SVG CSS and interactive content cannot enter the
page. Approved palette rules are scoped in the Topic stylesheet. The JPGs
use the existing content-addressed Topic media endpoint on staging. All
original figure files, PNG variants and author README remain together in the
existing Nextcloud source folder. The original draft notes remain editorial
only and are omitted by the existing public renderer.

The database publication transaction locks both slots and preserves revisions.
Native DAV writes use conditional ETags and are read back; they cannot roll
back with the DB. If an import stops after writing files, inspect its partial
state and rerun with the same bundle; do not delete or overwrite changed
native assets automatically. Production is not an allowed import target.
