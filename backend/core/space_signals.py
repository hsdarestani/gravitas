import logging
import queue
import threading

from django.core.exceptions import ImproperlyConfigured
from django.db import close_old_connections, transaction
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from . import cloud
from .models import KnowledgeResource, ResearchProject
from .space_fs import SpaceConflict
from .space_models import ProjectSpaceLink
from .space_moves import sync_note_moveaware, sync_project_moveaware

logger = logging.getLogger(__name__)

# Saving user-facing objects must not wait for Nextcloud round trips. A single
# bounded worker mirrors each note to both the durable Space/WebDAV tree and
# the native Notes app. The periodic reconciler is the second line of defence
# for process restarts or a temporarily unavailable cloud.
_NOTE_SYNC_QUEUE = queue.Queue(maxsize=256)
_NOTE_SYNC_WORKER_STARTED = False
_NOTE_SYNC_WORKER_LOCK = threading.Lock()

_PROJECT_SYNC_QUEUE = queue.Queue(maxsize=128)
_PROJECT_SYNC_WORKER_STARTED = False
_PROJECT_SYNC_WORKER_LOCK = threading.Lock()


def _sync_project(project_id):
    project = ResearchProject.objects.select_related('owner', 'workspace').filter(pk=project_id).first()
    if not project:
        return
    from .canonical_projects import active
    if active(project):
        return
    users = {project.owner_id: project.owner}
    for link in ProjectSpaceLink.objects.filter(project=project).select_related('user'):
        users[link.user_id] = link.user
    for user in users.values():
        try:
            sync_project_moveaware(project, user)
        except SpaceConflict:
            logger.info(
                'Project %s Space copy for user %s has a Nextcloud metadata conflict; confirmation required',
                project_id, user.pk,
            )
        except (cloud.CloudError, ValueError):
            logger.exception('Project %s Space sync for user %s deferred', project_id, user.pk)


def _sync_note(resource_id):
    resource = KnowledgeResource.objects.select_related('owner', 'project').filter(pk=resource_id, kind='note').first()
    if not resource:
        return
    from .canonical_projects import active
    from .studio_storage import team_folder_pending
    if resource.project_id and (active(resource.project) or (
            resource.metadata.get('studio_note') and team_folder_pending(resource.project_id))):
        return

    # Keep the filesystem mirror because project folders, attachments, desktop
    # clients and backups depend on it.
    try:
        sync_note_moveaware(resource)
    except SpaceConflict:
        logger.info('Note %s has a Nextcloud metadata conflict; user confirmation required', resource_id)
    except (cloud.CloudError, ValueError):
        logger.exception('Note %s Space sync deferred', resource_id)

    # The Notes app is the native writing surface. Import lazily to avoid a
    # model/signal import cycle during Django app startup.
    try:
        from .nextcloud_notes import NotesConflict, NotesError, sync_note_to_nextcloud
        sync_note_to_nextcloud(resource)
    except NotesConflict:
        logger.info('Note %s changed in Gravitas and Nextcloud Notes; preserving both versions', resource_id)
    except (NotesError, cloud.CloudError, ValueError, ImproperlyConfigured):
        logger.exception('Note %s native Notes sync deferred', resource_id)
    except Exception:
        logger.exception('Note %s native Notes sync failed unexpectedly', resource_id)


def _note_sync_worker():
    while True:
        resource_id = _NOTE_SYNC_QUEUE.get()
        try:
            close_old_connections()
            _sync_note(resource_id)
        except Exception:
            logger.exception('Unexpected background Space sync failure for note %s', resource_id)
        finally:
            close_old_connections()
            _NOTE_SYNC_QUEUE.task_done()


def _project_sync_worker():
    while True:
        project_id = _PROJECT_SYNC_QUEUE.get()
        try:
            close_old_connections()
            _sync_project(project_id)
        except Exception:
            logger.exception('Unexpected background Space sync failure for project %s', project_id)
        finally:
            close_old_connections()
            _PROJECT_SYNC_QUEUE.task_done()


def _ensure_note_sync_worker():
    global _NOTE_SYNC_WORKER_STARTED
    if _NOTE_SYNC_WORKER_STARTED:
        return
    with _NOTE_SYNC_WORKER_LOCK:
        if _NOTE_SYNC_WORKER_STARTED:
            return
        worker = threading.Thread(
            target=_note_sync_worker,
            name='gravitas-note-nextcloud-sync',
            daemon=True,
        )
        worker.start()
        _NOTE_SYNC_WORKER_STARTED = True


def _ensure_project_sync_worker():
    global _PROJECT_SYNC_WORKER_STARTED
    if _PROJECT_SYNC_WORKER_STARTED:
        return
    with _PROJECT_SYNC_WORKER_LOCK:
        if _PROJECT_SYNC_WORKER_STARTED:
            return
        worker = threading.Thread(
            target=_project_sync_worker,
            name='gravitas-project-space-sync',
            daemon=True,
        )
        worker.start()
        _PROJECT_SYNC_WORKER_STARTED = True


def _queue_note_sync(resource_id):
    _ensure_note_sync_worker()
    try:
        _NOTE_SYNC_QUEUE.put_nowait(resource_id)
    except queue.Full:
        logger.warning('Background Nextcloud sync queue full; note %s remains pending', resource_id)


def _queue_project_sync(project_id):
    _ensure_project_sync_worker()
    try:
        _PROJECT_SYNC_QUEUE.put_nowait(project_id)
    except queue.Full:
        logger.warning('Background Space sync queue full; project %s remains pending', project_id)


@receiver(post_save, sender=ResearchProject)
def sync_project_markdown_after_save(sender, instance, **kwargs):
    transaction.on_commit(lambda: _queue_project_sync(instance.pk))


@receiver(post_save, sender=KnowledgeResource)
def sync_note_markdown_after_save(sender, instance, **kwargs):
    from .canonical_projects import active
    if instance.kind == KnowledgeResource.Kind.NOTE and not (instance.project_id and active(instance.project)):
        transaction.on_commit(lambda: _queue_note_sync(instance.pk))


@receiver(post_delete, sender=KnowledgeResource)
def tombstone_native_note_after_delete(sender, instance, **kwargs):
    """Keep native Notes deletion eventual even through legacy delete paths.

    The ordinary workspace resource endpoint predates the native Notes mirror.
    Recording the tombstone here means every local note deletion (old or new UI)
    is reconciled without allowing the remote copy to be re-adopted later.
    """
    if instance.kind != KnowledgeResource.Kind.NOTE:
        return
    try:
        from .nextcloud_notes import record_note_delete_tombstone
        record_note_delete_tombstone(instance)
    except Exception:
        # The database deletion must not be rolled back because the cloud is
        # unavailable. A persisted tombstone is best-effort here; the native
        # DELETE endpoint itself performs the cloud deletion synchronously.
        logger.exception('Could not record Nextcloud Notes deletion tombstone for note %s', instance.pk)
