"""Archive only a reviewed Core hierarchy. Store the snapshot outside the web root."""
import hashlib
import json
import os
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.models import Workspace, WorkspaceStudioProject, ResearchProject
from core.operating_models import OperatingProcess, OperatingTask
from core.workspace_studio_api import _projects_for_workspace
from core.workspace_studio_trash_models import is_trashed


def digest(state):
    return hashlib.sha256(json.dumps(state).encode()).hexdigest()


class Command(BaseCommand):
    def add_arguments(self, parser):
        parser.add_argument('action', choices=['snapshot', 'archive', 'restore'])
        parser.add_argument('area', type=int)
        parser.add_argument('sha256')
        parser.add_argument('snapshot', type=Path)

    @transaction.atomic
    def handle(self, action, area, sha256, snapshot, **options):
        w = Workspace.objects.select_for_update().get(pk=75)
        a = OperatingProcess.objects.select_for_update().get(workspace=w, name__iexact='Gravitas Core')
        if a.pk != area or is_trashed(w, 'area', area):
            raise CommandError('Area identity or trash state changed')
        links = WorkspaceStudioProject.objects.select_for_update().filter(process=a)
        ids = sorted(links.values_list('project_id', flat=True))
        projects = _projects_for_workspace(w, include_trashed=True).select_for_update(of=('self',)).filter(pk__in=ids)
        flags = sorted([pk, flag] for pk, flag in projects.values_list('pk','archived'))
        tasks = OperatingTask.objects.select_for_update().filter(project_id__in=ids)
        rows = sorted(list(row) for row in tasks.values_list('pk','project_id','parent_id','status'))
        if (len(flags) != len(ids) or tasks.exclude(workspace=w).exists()
                or OperatingTask.objects.filter(parent__in=tasks).exclude(project_id__in=ids).exists()):
            raise CommandError('Hierarchy crosses the reviewed boundary')
        state = [area, a.active, flags, rows]
        if action == 'snapshot' and not snapshot.exists():
            if digest(state) != sha256 or not a.active:
                raise CommandError('Inventory changed')
            with os.fdopen(os.open(snapshot, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'w') as stream:
                json.dump(state, stream)
                stream.flush()
                os.fsync(stream.fileno())
            fd = os.open(snapshot.parent, os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        original = json.loads(snapshot.read_text())
        if digest(original) != sha256 or original[:2] != [area, True]:
            raise CommandError('Unverified snapshot')
        archived = [area, False, [[pk, True] for pk, _ in original[2]],
                    [[*row[:3], 'archived'] for row in original[3]]]
        if state not in (original, archived):
            raise CommandError('Concurrent change or stale snapshot')
        if action == 'snapshot':
            return 'Snapshot verified'
        target = archived if action == 'archive' else original
        if state == target:
            return 'Already in requested state'
        OperatingProcess.objects.filter(pk=area).update(active=target[1])
        for value in (True, False):
            ResearchProject.objects.filter(pk__in=[pk for pk, flag in target[2] if flag == value]).update(archived=value)
        for status in {row[3] for row in target[3]}:
            OperatingTask.objects.filter(pk__in=[row[0] for row in target[3] if row[3] == status]).update(status=status)
        return 'Hierarchy updated'
