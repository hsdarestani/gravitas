from datetime import timedelta
from io import StringIO
import json
from unittest.mock import Mock, patch

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from . import test_workspace_studio as base
from .email_verification import mark_email_verified
from .layer_models import ModuleGrant
from .models import (KnowledgeResource, NextcloudIdentity, StudioBankThread, StudioMaterial,
                     StudioNoteSource, WorkspaceMembership)
from .nextcloud_notes import NotesError, reconcile_notes
from .studio_note_sync import ROOT, sync_ideas


@override_settings(WORKSPACE_STUDIO_ENABLED=True, GRAVIQUEST_STAGING=False,
                   PUBLIC_BASE_URL='https://graviquest.com', NEXTCLOUD_PUBLIC_URL='https://cloud.graviquest.com',
                   NEXTCLOUD_INTERNAL_URL='http://127.0.0.1:8081')
class StudioNoteSyncTests(TestCase):
    state = base.WorkspaceStudioTests.state
    post = base.WorkspaceStudioTests.post

    def setUp(self):
        base.WorkspaceStudioTests.setUp(self)
        mark_email_verified(self.member)
        self.identity = self.link(self.member)
        self.note = dict(id=45, category=ROOT + '/Science/Physics', title='Early galaxies',
                         content='Which observation should we look at?', modified=23, readonly=False)

    def link(self, user):
        return NextcloudIdentity.objects.create(user=user, username=f'gravitas-u-{user.pk}',
                                                encrypted_password='unused')

    def sync(self, *notes, **options):
        return sync_ideas(options.pop('user', self.member), options.pop('identity', self.identity),
                          list(notes), observed_at=options.pop('observed_at', timezone.now()),
                          reserved_ids=options.pop('reserved_ids', set()),
                          get_note=options.pop('get_note', Mock(side_effect=AssertionError)), **options)

    def test_existing_timer_to_bank_and_project(self):
        out = StringIO()
        with patch('core.nextcloud_notes._request', return_value=(200, [self.note], {})) as native:
            call_command('reconcile_nextcloud_native', notes_only=True, stdout=out)
            self.assertEqual(native.call_count, 1)
            self.assertEqual(native.call_args.args, ('GET', '/notes'))
            self.assertEqual(native.call_args.kwargs['identity'].pk, self.identity.pk)
        self.assertEqual(json.loads(out.getvalue())['notes']['changes']['ideas_created'], 1)
        self.assertNotIn(self.note['content'], out.getvalue())
        # A second team account loads the actual Studio payload twice.
        bank = self.state()['content_bank']['workspace']
        self.assertEqual(bank, self.state()['content_bank']['workspace'])
        parent, child = bank['threads']
        self.assertEqual((parent['title'], child['parent'], child['title']), ('Science', parent['id'], 'Physics'))
        card, = bank['cards']
        self.assertEqual((card['thread'], card['author'], card['body'], card['title']),
                         (child['id'], self.member.pk, self.note['content'], self.note['title']))
        payload = dict(scope='workspace', action='add-to-project', id=card['id'], project=str(self.project.pk))
        first = self.post('content-bank/', payload)
        self.assertEqual(first.status_code, 201)
        self.assertEqual(self.post('content-bank/', payload).json()['id'], first.json()['id'])
        self.client.force_login(self.external)
        self.assertEqual(self.client.get(base.STUDIO + 'state/').status_code, 403)

    def test_ignore_other_categories_and_restricted_notes(self):
        for i, category in enumerate(['Private', 'Gravitas/Core', ROOT + ' personal', 'ideas', ROOT.lower()]):
            self.sync(dict(self.note, id=i+1, category=category))
        for flag in ('readonly', 'shared', 'error'):
            self.sync(dict(self.note, **{flag: True}))
        self.sync(self.note, reserved_ids={45})
        self.assertFalse(StudioBankThread.objects.exists())
        self.assertFalse(StudioMaterial.objects.exists())

    def test_exact_native_identity_and_core_authorization(self):
        mark_email_verified(self.external)
        cloud = self.link(self.external)
        self.sync(self.note, identity=cloud, user=self.external)
        self.sync(self.note, identity=cloud)
        self.identity.username = 'foreign'
        self.sync(self.note)
        self.identity.refresh_from_db()
        self.member.is_active = False
        self.member.save(update_fields=['is_active'])
        self.sync(self.note)
        self.member.is_active = True
        self.member.save(update_fields=['is_active'])
        for enabled in (False, True):
            ModuleGrant.objects.update_or_create(user=self.member, module='core',
                                               defaults={'enabled': enabled, 'access_level': 'view'})
            self.sync(self.note)
        self.assertFalse(StudioMaterial.objects.exists())

    def test_unverified_or_revoked_member(self):
        self.member.groups.clear()
        self.sync(self.note)
        mark_email_verified(self.member)
        WorkspaceMembership.objects.filter(user=self.member, workspace=self.workspace).delete()
        self.sync(self.note)
        self.assertFalse(StudioMaterial.objects.exists())

    def test_replay_move_and_stale_response(self):
        old = timezone.now() - timedelta(minutes=5)
        self.sync(self.note, self.note, observed_at=old)
        self.sync(self.note)
        original = StudioMaterial.objects.get()
        self.sync(dict(self.note, title='Updated', content='جدید', category=ROOT))
        self.assertEqual(self.sync(self.note, observed_at=old)['stale'], 1)
        card = StudioMaterial.objects.get()
        self.assertEqual((card.pk,card.title,card.body,card.thread.title),
                         (original.pk,'Updated','جدید','Nextcloud ideas'))
        self.assertEqual(StudioNoteSource.objects.count(), 1)
        self.assertFalse(KnowledgeResource.objects.filter(title='Updated').exists())

    def test_native_id_cannot_be_reassigned_to_another_author(self):
        self.sync(self.note)
        mark_email_verified(self.admin)
        self.sync(dict(self.note, title='Different author'), user=self.admin, identity=self.link(self.admin))
        card = StudioMaterial.objects.get()
        self.assertEqual((card.title, card.author), (self.note['title'], self.member))

    def test_missing_list_entry_needs_confirmation_and_can_be_restored(self):
        self.sync(self.note)
        card = StudioMaterial.objects.get()
        failed = Mock(side_effect=NotesError('private diagnostic'))
        with self.assertLogs('core.studio_note_sync', level='WARNING') as logs:
            self.assertEqual(self.sync(get_note=failed)['errors'], 1)
        self.assertNotIn('private diagnostic', str(logs.output))
        self.sync(get_note=Mock(return_value=self.note))
        self.assertFalse(StudioMaterial.objects.get().retired)
        self.sync(get_note=Mock(return_value=None))
        self.assertTrue(StudioMaterial.objects.get().retired)
        self.sync(self.note)
        self.assertEqual(StudioMaterial.objects.get(retired=False).pk, card.pk)
        self.sync(dict(self.note, category='Personal', content='do not import'))
        card.refresh_from_db()
        self.assertTrue(card.retired)
        self.assertNotIn('do not import', card.body)

    def test_local_changes_survive_and_removal_sticks(self):
        self.sync(self.note)
        card = StudioMaterial.objects.get()
        card.body = 'Edited in the bank'
        card.save()
        self.assertEqual(self.sync(dict(self.note, content='Changed'))['conflicts'], 1)
        card.refresh_from_db()
        self.assertEqual(card.body, 'Edited in the bank')
        card.retired = True
        card.save()
        self.sync(self.note)
        self.assertFalse(StudioMaterial.objects.filter(retired=False).exists())

    def test_invalid_item_does_not_block_another(self):
        notes = [dict(self.note, id=i+1, category=ROOT+'/'+part)
                 for i,part in enumerate(['../x','x/y/z','a//b','', 'x'*71])]
        notes.extend([dict(self.note,id=8,content=''),dict(self.note,id=9,content='x'*163841),
                      dict(self.note,id=10,title='x'*121),dict(self.note,id=11,content='x'*6100)])
        result = self.sync(*notes)
        self.assertEqual(result['invalid'],8)
        self.assertEqual(StudioMaterial.objects.get().kind,'markdown')

    def test_ambiguous_threads_and_limits(self):
        create = lambda title: StudioBankThread(workspace=self.workspace, author=self.admin, title=title,
                                               icon='book', tone='blue')
        StudioBankThread.objects.bulk_create([create('Science'),create('Science')])
        self.sync(self.note)
        StudioBankThread.objects.bulk_create([create(str(i)) for i in range(47)])
        self.sync(dict(self.note,category=ROOT+'/New/Child'))
        self.assertEqual(StudioBankThread.objects.count(),49)
        self.assertFalse(StudioMaterial.objects.exists())

    def test_strict_environment_isolation(self):
        for values in ({'GRAVIQUEST_STAGING':True}, {'WORKSPACE_STUDIO_ENABLED':False},
                       {'NEXTCLOUD_INTERNAL_URL':'http://127.0.0.1:18081'},
                       {'NEXTCLOUD_PUBLIC_URL':'https://staging.graviquest.com/nextcloud'}):
            with override_settings(**values):
                self.sync(self.note)
        self.assertFalse(StudioMaterial.objects.exists())
        with override_settings(GRAVIQUEST_STAGING=True, PUBLIC_BASE_URL='https://staging.graviquest.com',
                               NEXTCLOUD_PUBLIC_URL='https://staging.graviquest.com/nextcloud',
                               NEXTCLOUD_INTERNAL_URL='http://127.0.0.1:18081'):
            self.assertEqual(self.sync(self.note)['created'], 1)

    def test_private_note_not_mirrored_into_workspace_by_regular_sync(self):
        with patch('core.nextcloud_notes._list_remote', return_value=[
            dict(self.note, category='Journal', content='never publish'), self.note | {'id': 87},
        ]):
            result = reconcile_notes(self.member)
        self.assertEqual(result['counts']['ideas_created'], 1)
        self.assertEqual(result['counts']['adopted'], 0)
        self.assertEqual(StudioMaterial.objects.get().body,self.note['content'])

    def test_bad_native_file_ids_are_isolated_before_reconciliation(self):
        bad = [dict(self.note, id=value) for value in (0, -1, True, 12.5, 'untrusted', 2**63)]
        with patch('core.nextcloud_notes._request', return_value=(200, bad + [self.note], {})):
            result = reconcile_notes(self.member)
        self.assertEqual(result['counts']['errors'], len(bad))
        self.assertEqual(StudioNoteSource.objects.get().file_id, self.note['id'])

    def test_mismatched_confirmation_cannot_overwrite_a_card(self):
        self.sync(self.note)
        wrong = dict(self.note, id=48, content='unrelated')
        with self.assertLogs('core.studio_note_sync', level='WARNING'):
            self.assertEqual(self.sync(get_note=Mock(return_value=wrong))['errors'], 1)
        self.assertEqual(StudioMaterial.objects.get(retired=False).body, self.note['content'])

    def test_locked_native_mirror_does_not_hide_or_duplicate_root_idea(self):
        mark_email_verified(self.admin)
        self.link(self.admin)
        idea = dict(self.note, category=ROOT)
        locked = KnowledgeResource.objects.create(
            workspace=self.workspace, owner=self.admin, kind=KnowledgeResource.Kind.NOTE,
            title='Separate note', body='Keep this', metadata={
                'ws_space': 'core', 'nextcloud_notes': {'id': 46},
            },
        )

        def response(method, path, **kwargs):
            self.assertEqual(method, 'GET')
            if path == '/notes':
                return 200, [idea, {'id': 46, 'category': 'Gravitas/Core'}], {}
            self.assertEqual(path, '/notes/46')
            raise NotesError('Cloud storage returned HTTP 423')

        with patch('core.nextcloud_notes._request', side_effect=response):
            for outcome in ('created', 'unchanged', 'updated', 'withdrawn', 'updated'):
                if outcome == 'withdrawn':
                    idea['category'] = ''
                elif outcome == 'updated':
                    idea.update(category=ROOT, content='Revised')
                counts = reconcile_notes(self.admin)['counts']
                self.assertEqual(counts['errors'], 1)
                self.assertEqual(counts['ideas_' + outcome], 1)
                self.assertNotIn('ideas_errors', counts)
                bank = self.state()['content_bank']['workspace']
                if outcome == 'created':
                    card_id = bank['cards'][0]['id']
                if outcome == 'withdrawn':
                    self.assertEqual(bank['cards'], [])
                else:
                    card, = bank['cards']
                    self.assertEqual((card['id'], card['author'], card['body']),
                                     (card_id, self.admin.pk, idea['content']))
        locked.refresh_from_db()
        self.assertEqual(locked.body, 'Keep this')
        self.assertEqual(locked.metadata['nextcloud_notes']['state'], 'error')
