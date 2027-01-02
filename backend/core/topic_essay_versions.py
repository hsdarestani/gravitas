"""Persist the public projection and its immutable Markdown snapshots together."""
from django.utils import timezone

from .models import TopicEssayPublication, TopicEssayVersion


def record_publication(current, *, depth, project, path, etag, markdown,
                       publisher=None, publisher_name=None, source_file_id=None,
                       asset_manifest=None, change_note='', restored_from=None):
    """Call inside the transaction holding the Topic 01 project row lock."""
    from .topic_essay_covers import current_snapshot
    latest = current.versions.values_list('number', flat=True).first() if current else None
    publication = current or TopicEssayPublication(depth=depth)
    publication.project = project
    publication.source_path = path
    publication.source_etag = etag
    publication.markdown = markdown
    publication.published_at = timezone.now()
    if publisher is not None or current is None:
        publication.published_by = publisher
    if source_file_id is not None:
        publication.source_file_id = source_file_id
    publication.asset_manifest = asset_manifest if asset_manifest is not None else (
        current.asset_manifest if current else {}
    )
    publication.save()
    return TopicEssayVersion.objects.create(
        publication=publication, number=(latest or 0) + 1, project=project,
        source_path=path, source_etag=etag, source_file_id=publication.source_file_id,
        markdown=markdown, asset_manifest=publication.asset_manifest,
        published_at=publication.published_at, published_by=publisher,
        publisher_name=publisher_name or (publisher.get_username() if publisher else ''),
        change_note=change_note, restored_from=restored_from,
        cover_snapshot=current_snapshot(depth, project),
    )
