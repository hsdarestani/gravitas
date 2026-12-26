"""Keep the shared Essay cover in the existing per-level publication history."""
from django.conf import settings
from django.utils import timezone

from .models import ContentItem, ResearchProject, TopicEssayPublication
from .social_metadata import image_info
from .topic_essay_sources import SLOTS
from .topic_public_url import published_dedicated_topic


def _cover(data, number):
    rows = data.get('essay_covers') if isinstance(data, dict) else None
    row = rows[number - 1] if isinstance(rows, list) and len(rows) >= number else {}
    if not isinstance(row, dict):
        return {}
    return {k: row[k] for k in ('image_url', 'image_alt') if isinstance(row.get(k), str) and row[k]}


def _snapshot(data, number):
    cover = _cover(data, number)
    if cover.get('image_url'):
        image = image_info(cover['image_url'])
        if not image:
            return None
        cover['sha256'] = image.digest
    return cover


def current_snapshot(depth, project):
    if depth not in SLOTS or not project or project.pk != settings.TOPIC_01_RESEARCH_PROJECT_ID:
        return None
    topic = published_dedicated_topic()
    return _snapshot(topic.topic_data, SLOTS[depth][0]) if topic else None


def lock_project():
    # Match the project-first lock order used by manual publication and Nextcloud.
    return ResearchProject.objects.select_for_update().filter(
        pk=settings.TOPIC_01_RESEARCH_PROJECT_ID, archived=False).first()


def track_changes(project, previous, item, actor, *, skip_depth=None):
    """Call under the project and content locks, in the same admin transaction."""
    if not project or item.status != ContentItem.Status.PUBLISHED:
        return
    from .topic_essay_versions import record_publication
    changed = {n for n, _ in SLOTS.values()
               if previous is None or _cover(previous, n) != _cover(item.topic_data, n)}
    depths = [d for d, (n, _) in SLOTS.items() if n in changed and d != skip_depth]
    for pub in TopicEssayPublication.objects.select_for_update().filter(
            project=project, depth__in=depths).order_by('depth'):
        number = SLOTS[pub.depth][0]
        latest = pub.versions.first()
        if previous is not None:
            # Capture only the current observed cover, never backfill older records.
            before = _snapshot(previous, number)
            if before is not None and (not latest or latest.cover_snapshot != before):
                pub.versions.create(
                    number=latest.number + 1 if latest else 1, project=project,
                    source_path=pub.source_path, source_etag=pub.source_etag,
                    source_file_id=pub.source_file_id, asset_manifest=pub.asset_manifest,
                    markdown=pub.markdown, published_at=timezone.now(), published_by=actor,
                    publisher_name=actor.get_username(), cover_snapshot=before,
                    change_note='Cover before Workspace update')
        elif latest and latest.cover_snapshot == _snapshot(item.topic_data, number):
            continue
        record_publication(pub, depth=pub.depth, project=project, path=pub.source_path,
                           etag=pub.source_etag, markdown=pub.markdown, publisher=actor,
                           change_note='Workspace Essay cover updated')


def restore_cover(request, project, source):
    """None means unrecorded. An empty dict is a recorded absence of a cover."""
    snapshot = source.cover_snapshot
    if snapshot is None:
        return
    from .platform_runtime_v3 import core_role
    from .topic_public_url import INTERNAL_SLUG
    topic = ContentItem.objects.select_for_update().filter(
        slug=INTERNAL_SLUG, kind=ContentItem.Kind.TOPIC, status=ContentItem.Status.PUBLISHED).first()
    if not topic:
        return
    depth = source.publication.depth
    number = SLOTS[depth][0]
    previous = topic.topic_data
    wanted = {k: snapshot[k] for k in ('image_url', 'image_alt') if k in snapshot}
    if wanted.get('image_url'):
        image = image_info(wanted['image_url'])
        if not image or image.digest != snapshot.get('sha256'):
            raise ValueError('essay_cover_unavailable')
    if _cover(previous, number) == wanted:
        return
    if core_role(request.user) not in {'owner', 'admin'}:
        raise PermissionError('core_admin_required')
    rows = previous.get('essay_covers', [])
    if not isinstance(rows, list):
        raise ValueError('essay_cover_unavailable')
    rows = list(rows)
    while len(rows) < number:
        rows.append({})
    row = rows[number - 1] or {}
    if not isinstance(row, dict):
        raise ValueError('essay_cover_unavailable')
    rows[number - 1] = {**{k: v for k, v in row.items() if k not in ('image_url', 'image_alt')}, **wanted}
    topic.topic_data = dict(previous, essay_covers=rows)
    topic.save(update_fields=['topic_data', 'updated_at'])
    track_changes(project, previous, topic, request.user, skip_depth=depth)
