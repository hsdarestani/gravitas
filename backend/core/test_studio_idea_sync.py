from unittest.mock import patch
from django.test import TestCase, override_settings
from django.utils import timezone
from . import test_workspace_studio as base
from .email_verification import mark_email_verified
from .models import StudioBankThread, StudioMaterial, StudioIdeaConflict, StudioIdeaOutbox
from .studio_idea_sync import (
    ROOT, apply_remote_note, ensure_sync_state, record_studio_change,
    resolve_conflict, restore_revision, three_way_merge,
)


@override_settings(WORKSPACE_STUDIO_ENABLED=True, GRAVIQUEST_STAGING=False,
                   PUBLIC_BASE_URL='https://graviquest.com', NEXTCLOUD_PUBLIC_URL='https://cloud.graviquest.com',
                   NEXTCLOUD_INTERNAL_URL='http://127.0.0.1:8081', STUDIO_IDEA_SYNC_DISABLE_AUTOWORKER=True)
class StudioIdeaSyncTests(TestCase):
    setUp = base.WorkspaceStudioTests.setUp
    post = base.WorkspaceStudioTests.post

    def card(self, title='Idea', body='Initial'):
        thread = StudioBankThread.objects.create(workspace=self.workspace, author=self.admin,
                                                  title='Nextcloud ideas', icon='light', tone='blue')
        return StudioMaterial.objects.create(thread=thread, author=self.admin, title=title, body=body, kind='note')

    def test_three_way_merge_non_overlapping_and_conflict(self):
        base_snapshot = {'title':'A','body':'one','kind':'note','filename':'','url':'','mime':'','category':ROOT,'retired':False}
        merged, fields = three_way_merge(base_snapshot, {**base_snapshot,'title':'Remote'}, {**base_snapshot,'body':'Local'})
        self.assertEqual(fields, [])
        self.assertEqual((merged['title'], merged['body']), ('Remote','Local'))
        _, fields = three_way_merge(base_snapshot, {**base_snapshot,'body':'Remote'}, {**base_snapshot,'body':'Local'})
        self.assertEqual(fields, ['body'])

    def test_studio_change_creates_revision_and_durable_outbox(self):
        card = self.card()
        state, revision, outbox = record_studio_change(card, actor=self.admin)
        self.assertEqual(state.status, 'local_changes')
        self.assertEqual(state.revisions.count(), 1)
        self.assertEqual(outbox.status, 'pending')
        self.assertEqual(StudioIdeaOutbox.objects.count(), 1)

    def test_concurrent_same_idea_creates_visible_conflict(self):
        card = self.card()
        note = {'id': 884, 'category':ROOT, 'title':'Idea', 'content':'Initial', 'etag':'a', 'modified':1}
        from .studio_idea_sync import record_remote_baseline
        record_remote_baseline(card, note, actor=self.admin)
        card.refresh_from_db()
        card.body = 'Edited in Work Studio'
        card.save(update_fields=['body'])
        remote = dict(note, content='Edited in Nextcloud', etag='b', modified=2)
        result, conflict = apply_remote_note(card, remote, actor=self.admin, observed_at=timezone.now())
        self.assertEqual(result, 'conflict')
        self.assertIsNotNone(conflict)
        self.assertEqual(StudioIdeaConflict.objects.filter(status='open').count(), 1)
        card.refresh_from_db()
        self.assertEqual(card.body, 'Edited in Work Studio')

    def test_resolution_and_restore_are_new_revisions(self):
        card = self.card()
        note = {'id': 885, 'category':ROOT, 'title':'Idea', 'content':'Initial', 'etag':'a', 'modified':1}
        from .studio_idea_sync import record_remote_baseline
        record_remote_baseline(card, note, actor=self.admin)
        card.body = 'Studio'; card.save(update_fields=['body'])
        _, conflict = apply_remote_note(card, dict(note, content='Cloud', etag='b', modified=2), actor=self.admin)
        resolved = resolve_conflict(conflict.pk, actor=self.admin, strategy='keep_nextcloud')
        self.assertEqual(resolved.status, 'resolved')
        card.refresh_from_db()
        self.assertEqual(card.body, 'Cloud')
        state = card.idea_sync_state
        before = state.revisions.count()
        restored = restore_revision(state, state.common_revision_id, actor=self.admin)
        self.assertGreater(state.revisions.count(), before)
        self.assertNotEqual(str(restored.pk), str(state.common_revision_id))

    def test_content_bank_sync_endpoints_expose_history_and_conflict_state(self):
        self.client.force_login(self.admin)
        created = self.post('content-bank/', {'action':'add-thread','scope':'workspace','title':'Ideas','icon':'light','tone':'blue'})
        self.assertEqual(created.status_code, 201, created.content)
        card = self.post('content-bank/', {'action':'save-card','scope':'workspace','thread':created.json()['id'],
                                          'title':'A card','body':'Text','kind':'note'})
        self.assertEqual(card.status_code, 200, card.content)
        card_id = card.json()['id']
        self.assertEqual(self.client.get(f'/api/workspace-v2/content-bank/{card_id}/history/').status_code, 200)
        sync = self.client.post('/api/workspace-v2/content-bank/sync/', {'action':'push','id':card_id}, content_type='application/json')
        self.assertEqual(sync.status_code, 200, sync.content)

    def test_scoped_receipts_track_the_job_not_the_previous_synced_badge(self):
        card = self.card()
        state, revision, job = record_studio_change(card, actor=self.admin)
        self.assertEqual(revision.source, 'studio')
        url = '/api/workspace-v2/content-bank/sync-status/'
        query = {'jobs': str(job.pk)}
        response = self.client.get(url, query)
        self.assertEqual(response.json(), {'ok': True, 'pending': 1, 'failed': 0})
        self.assertIn('no-store', response['Cache-Control'])
        for status, pending, failed in [('processing',1,0), ('failed',0,1), ('succeeded',0,0)]:
            StudioIdeaOutbox.objects.filter(pk=job.pk).update(status=status)
            self.assertEqual(self.client.get(url, query).json(), {'ok': True, 'pending': pending, 'failed': failed})
        for invalid in ('', 'bad', ','.join([str(job.pk)]*33)):
            self.assertEqual(self.client.get(url, {'jobs': invalid}).status_code, 400)
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(url, query).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(url, query).status_code, 401)

    def test_removed_item_can_be_recovered_only_by_writer_with_fresh_revision(self):
        card = self.card()
        state, previous, _ = record_studio_change(card, actor=self.admin)
        removed = self.post('content-bank/', {
            'scope': 'workspace', 'action': 'remove-card', 'id': str(card.pk),
            'expected_revision': str(previous.pk),
        })
        self.assertEqual(removed.status_code, 200, removed.content)
        endpoint = '/api/workspace-v2/content-bank/sync-status/?deleted=1'
        deleted = self.client.get(endpoint).json()['items']
        self.assertEqual([row['id'] for row in deleted], [str(card.pk)])
        self.assertNotIn('body', deleted[0])
        latest = deleted[0]['revision']
        self.assertEqual(latest, removed.json()['revision'])
        path = f'content-bank/{card.pk}/'
        payload = {'revision_id': latest, 'expected_revision': latest}
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(endpoint).json()['items'], [])
        for suffix in ('history/', 'diff/'):
            self.assertEqual(self.client.get('/api/workspace-v2/' + path + suffix).status_code, 404)
        self.assertEqual(self.post(path + 'restore/', payload).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.post(path + 'restore/', payload).status_code, 200)
        self.assertEqual(self.post(path + 'restore/', payload).status_code, 409)
        self.assertEqual(self.client.get(endpoint).json()['items'], [])
        card.refresh_from_db()
        self.assertFalse(card.retired)
        self.assertEqual(card.body, 'Initial')
        self.assertEqual(state.revisions.count(), 3)
        self.assertEqual(state.revisions.filter(source='restore').count(), 1)

    def test_withdrawn_note_is_not_a_recoverable_tombstone(self):
        card = self.card()
        state, revision, _ = record_studio_change(card, actor=self.admin)
        StudioMaterial.objects.filter(pk=card.pk).update(retired=True)
        self.assertEqual(self.client.get('/api/workspace-v2/content-bank/sync-status/?deleted=1').json()['items'], [])
        result = self.post(f'content-bank/{card.pk}/restore/', {'revision_id': str(revision.pk)})
        self.assertEqual(result.status_code, 409)

    def test_unresolved_binding_collision_without_merge_record_blocks_replay(self):
        from .studio_idea_sync import record_remote_baseline
        card = self.card()
        state = record_remote_baseline(card, dict(id=885, category=ROOT, title='Idea', content='Initial', etag='a'))
        state.status, state.last_error = 'conflict', 'native_identity_already_bound'
        state.save()
        self.assertFalse(state.conflicts.exists())
        path = f'content-bank/{card.pk}/'
        history = self.client.get('/api/workspace-v2/'+path+'history/').json()
        self.assertFalse(history['can_restore'])
        rev = str(state.local_revision_id)
        for endpoint, body in [
            (path+'restore/', dict(revision_id=rev, expected_revision=rev)),
            ('content-bank/', dict(scope='workspace', action='remove-card', id=str(card.pk))),
            ('content-bank/', dict(scope='workspace', action='push', id=str(card.pk))),
            ('content-bank/sync/', dict(action='sync-now', id=str(card.pk))),
            ('content-bank/sync/', dict(action='pull', id=str(card.pk))),
        ]:
            response = self.post(endpoint, body)
            self.assertEqual(response.status_code, 409, response.content)
            self.assertEqual(response.json()['error'], state.last_error)
        self.assertEqual(self.post('content-bank/sync/', {'action':'sync-now'}).json()['queued'], 0)
        card.refresh_from_db()
        self.assertFalse(card.retired)
        self.assertFalse(state.outbox.exists())
        self.assertEqual(state.revisions.count(), 1)

    def test_delete_redelivery_does_not_conflict_with_explicit_restore(self):
        from .studio_idea_sync import _apply_missing_remote, record_remote_baseline
        card = self.card()
        record_remote_baseline(card, dict(id=885, category=ROOT, title='Idea', content='Initial', etag='a'))
        state = card.idea_sync_state
        state = _apply_missing_remote(state, card, actor=self.admin)
        restored = restore_revision(state, state.local_revision_id, actor=self.admin)
        state.refresh_from_db()
        card.refresh_from_db()
        result = _apply_missing_remote(state, card)
        self.assertEqual(result.local_revision_id, restored.pk)
        self.assertFalse(state.conflicts.exists())
        self.assertFalse(card.retired)

    def test_retry_cause_never_discloses_transport_details(self):
        from .studio_idea_sync import _retry_reason, NotesError, IdeaSyncUnavailable
        self.assertEqual(_retry_reason(NotesError('Cloud storage returned HTTP 423')), 'notes_http_423')
        self.assertEqual(_retry_reason(IdeaSyncUnavailable('notes_revision_missing')), 'notes_revision_missing')
        self.assertEqual(_retry_reason(NotesError('sensitive response text')), 'nextcloud_unavailable')

    def test_signed_webhook_is_idempotent(self):
        import hashlib, hmac, json, time
        from django.test import override_settings
        secret = 'a' * 64
        payload = {'event_id':'12345678-1234-4234-8234-123456789012','event_type':'written','file_id':999}
        raw = json.dumps(payload).encode(); stamp=str(int(time.time()))
        sig='sha256='+hmac.new(secret.encode(),stamp.encode()+b'.'+raw,hashlib.sha256).hexdigest()
        with override_settings(GRAVITAS_NEXTCLOUD_EVENT_SECRET=secret):
            first=self.client.post('/api/nextcloud/idea-events/',raw,content_type='application/json',
                                   HTTP_X_GRAVITAS_TIMESTAMP=stamp,HTTP_X_GRAVITAS_SIGNATURE=sig,
                                   HTTP_X_GRAVITAS_EVENT_ID=payload['event_id'])
            second=self.client.post('/api/nextcloud/idea-events/',raw,content_type='application/json',
                                    HTTP_X_GRAVITAS_TIMESTAMP=stamp,HTTP_X_GRAVITAS_SIGNATURE=sig,
                                    HTTP_X_GRAVITAS_EVENT_ID=payload['event_id'])
        self.assertEqual(first.status_code, 202)
        self.assertEqual(second.status_code, 202)
        self.assertTrue(second.json()['duplicate'])

    def _concurrent_edit(self):
        from .studio_idea_sync import record_remote_baseline
        card = self.card()
        original = dict(id=986, category=ROOT, title='Idea', content='Initial', etag='a')
        record_remote_baseline(card, original, actor=self.admin)
        card.body = 'Saved in Work Studio'
        card.save(update_fields=['body'])
        state, _, _ = record_studio_change(card, actor=self.admin)
        return card, state, original

    def test_committed_work_studio_revision_survives_native_event(self):
        card, state, original = self._concurrent_edit()
        remote = dict(original, content='Saved in Nextcloud', etag='b')
        for _ in range(2):
            result, conflict = apply_remote_note(card, remote)
            self.assertEqual(result, 'conflict')
            self.assertEqual(conflict.nextcloud_snapshot['body'], 'Saved in Nextcloud')
            self.assertEqual(conflict.studio_snapshot['body'], 'Saved in Work Studio')
        self.assertEqual(state.conflicts.filter(status='open').count(), 1)
        card.refresh_from_db()
        self.assertEqual(card.body, 'Saved in Work Studio')

    @patch('core.nextcloud_bridge.ensure_user')
    @patch('core.studio_idea_sync._request')
    @patch('core.studio_idea_sync._get_remote')
    def test_outbox_push_first_does_not_overwrite_unseen_native_edit(self, read, write, identity):
        from .studio_idea_sync import process_outbox
        card, state, original = self._concurrent_edit()
        read.return_value = dict(original, content='Saved in Nextcloud', etag='b')
        self.assertEqual(process_outbox()['failed'], 1)
        write.assert_not_called()
        self.assertEqual(state.conflicts.get().nextcloud_snapshot['body'], 'Saved in Nextcloud')
        self.assertEqual(state.conflicts.get().studio_snapshot['body'], 'Saved in Work Studio')

    @patch('core.nextcloud_bridge.ensure_user')
    @patch('core.studio_idea_sync._request')
    @patch('core.studio_idea_sync._get_remote')
    def test_disjoint_changes_need_conditional_write_and_readback(self, read, write, identity):
        from .studio_idea_sync import process_outbox
        card, state, original = self._concurrent_edit()
        remote = dict(original, title='Nextcloud title', etag='b')
        expected = dict(remote, content=card.body, etag='c')
        read.side_effect = [remote, expected]
        write.return_value = (200, expected, {})
        self.assertEqual(process_outbox()['succeeded'], 1)
        self.assertEqual(write.call_args.kwargs['headers']['If-Match'], '"b"')
        self.assertEqual(write.call_args.kwargs['body']['title'], remote['title'])
        self.assertEqual(write.call_args.kwargs['body']['content'], card.body)
        state.refresh_from_db()
        self.assertEqual(state.status, 'synced')
        self.assertEqual(state.common_revision.snapshot['body'], card.body)

    def test_private_move_does_not_add_private_revision(self):
        from .studio_idea_sync import IdeaSyncError
        card, state, original = self._concurrent_edit()
        count = state.revisions.count()
        with self.assertRaises(IdeaSyncError):
            apply_remote_note(card, dict(original, category='Personal', content='Private'))
        self.assertEqual(state.revisions.count(), count)
        self.assertFalse(state.conflicts.exists())

    @patch('core.nextcloud_bridge.ensure_user')
    @patch('core.studio_idea_sync._get_remote')
    def test_callback_never_waits_on_sending_row_and_wakes_its_own_job(self, read, identity):
        import uuid
        from .studio_idea_sync import process_outbox, record_remote_baseline, record_remote_event
        card = self.card()
        note = dict(id=785, category=ROOT, title='Idea', content='Initial', etag='a')
        state = record_remote_baseline(card, note)
        _, _, older = record_studio_change(card, actor=self.admin)
        key = str(uuid.uuid4())
        event, created = record_remote_event(
            {'event_id': key, 'file_id': 785, 'event_type': 'written'}, event_key=key,
        )
        self.assertTrue(created)
        self.assertIsNone(event.state_id)
        self.assertIsNone(event.outbox.state_id)
        state.refresh_from_db()
        self.assertEqual(state.status, 'local_changes')
        read.return_value = dict(note, content='New text', etag='b')
        self.assertEqual(process_outbox(outbox_id=event.outbox.pk)['succeeded'], 1)
        job = StudioIdeaOutbox.objects.get(event=event)
        self.assertEqual(job.state_id, state.pk)
        event.refresh_from_db()
        self.assertEqual(event.state_id, state.pk)
        self.assertEqual(event.status, 'processed')
        older.refresh_from_db()
        self.assertEqual(older.status, 'pending')
        card.refresh_from_db()
        self.assertEqual(card.body, 'New text')
        self.assertEqual(process_outbox(outbox_id=job.pk)['processed'], 0)
        read.assert_called_once()

    def test_inbox_and_outbox_share_commit(self):
        import uuid
        from .studio_idea_sync import record_remote_event, StudioIdeaEvent
        key = str(uuid.uuid4())
        with patch('core.studio_idea_sync.enqueue_outbox', side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                record_remote_event({'event_id': key, 'file_id': 74}, event_key=key)
        self.assertFalse(StudioIdeaEvent.objects.filter(event_key=key).exists())

    def test_change_stamp_is_local_scoped_and_excludes_editor_contents(self):
        self.client.force_login(self.admin)
        card = self.card(body='must not appear in the stamp')
        state, rev, _ = record_studio_change(card, actor=self.admin)
        url = '/api/workspace-v2/content-bank/sync-status/'
        query = {'card': str(card.pk)}
        with patch('core.studio_idea_sync._get_remote') as remote:
            response = self.client.get(url, query)
            remote.assert_not_called()
        self.assertIn('no-store', response['Cache-Control'])
        self.assertEqual(response.json(), {
            'ok': True, 'status': 'local_changes', 'revision': str(rev.pk),
            'sharedId': str(state.shared_id), 'lastSyncedAt': None, 'locked': False,
        })
        for raw in ('', 'bad', '1,2', '1' * 40):
            self.assertEqual(self.client.get(url, {'card': raw}).status_code, 400)
        self.assertEqual(self.client.get(url, {**query, 'jobs': '1'}).status_code, 400)
        card.retired = True
        card.save(update_fields=['retired'])
        self.assertEqual(self.client.get(url, query).json(), {'ok': True, 'removed': True})
        self.assertEqual(self.client.get(url, {'card': '99999999'}).json(), {'ok': True, 'removed': True})
        self.client.logout()
        self.assertEqual(self.client.get(url, query).status_code, 401)

    def test_native_lock_reuses_the_receipt_and_reports_pending_until_retry(self):
        from .studio_idea_sync import NotesError, process_outbox
        card = self.card()
        state, rev, job = record_studio_change(card, actor=self.admin)
        StudioIdeaOutbox.objects.filter(pk=job.pk).update(attempts=8)
        with patch('core.studio_idea_sync._process_row', side_effect=NotesError('Cloud storage returned HTTP 423')):
            process_outbox(outbox_id=job.pk)
        job.refresh_from_db()
        state.refresh_from_db()
        self.assertEqual((job.status, job.attempts, state.status, state.last_error),
                         ('pending', 9, 'pending', 'notes_http_423'))
        self.assertGreater(job.available_at, timezone.now())
        self.assertEqual(process_outbox(outbox_id=job.pk)['processed'], 0)
        StudioIdeaOutbox.objects.filter(pk=job.pk).update(available_at=timezone.now())
        with patch('core.studio_idea_sync._process_row') as retry:
            self.assertEqual(process_outbox(outbox_id=job.pk)['succeeded'], 1)
            retry.assert_called_once()
        job.refresh_from_db()
        self.assertEqual((job.status, job.last_error), ('succeeded', ''))
        self.assertEqual(StudioIdeaOutbox.objects.filter(state=state).count(), 1)

    def test_explicit_push_resumes_exhausted_lock_without_a_second_receipt(self):
        from .studio_idea_sync import NotesError, process_outbox
        card = self.card()
        state, _, original = record_studio_change(card, actor=self.admin)
        StudioIdeaOutbox.objects.filter(pk=original.pk).update(attempts=15)
        with patch('core.studio_idea_sync._process_row', side_effect=NotesError('Cloud storage returned HTTP 423')):
            process_outbox(outbox_id=original.pk)
        original.refresh_from_db()
        state.refresh_from_db()
        self.assertEqual((original.status, original.attempts, state.status), ('failed', 16, 'failed'))
        self.assertEqual(process_outbox(outbox_id=original.pk)['processed'], 0)
        data = {'action': 'push', 'id': str(card.pk)}
        with patch('core.studio_idea_sync._kick') as kick, self.captureOnCommitCallbacks(execute=True):
            for _ in range(2):
                response = self.post('content-bank/sync/', data)
                self.assertEqual(response.json()['outbox_ids'], [str(original.pk)])
        kick.assert_called_once_with(str(original.pk))
        original.refresh_from_db()
        state.refresh_from_db()
        self.assertEqual((original.status, original.attempts, state.status), ('pending', 16, 'pending'))
        self.assertEqual(StudioIdeaOutbox.objects.filter(state=state).count(), 1)
        with patch('core.studio_idea_sync._process_row', side_effect=NotesError('Cloud storage returned HTTP 423')):
            process_outbox(outbox_id=original.pk)
        original.refresh_from_db()
        self.assertEqual((original.status, original.attempts), ('failed', 17))
        with patch('core.studio_idea_sync._process_row'):
            # The general bank endpoint also requires an explicit workspace scope.
            self.assertEqual(self.post('content-bank/', data).status_code, 400)
            response = self.post('content-bank/', {**data, 'scope': 'workspace'})
            self.assertEqual(response.status_code, 200, response.content)
            self.assertEqual(response.json()['outbox_id'], str(original.pk))
            self.assertEqual(response.json()['status'], 'pending')
            self.assertEqual(process_outbox(outbox_id=original.pk)['succeeded'], 1)
        self.assertEqual(StudioIdeaOutbox.objects.filter(state=state).count(), 1)

    def test_receipt_reuse_requires_the_same_revision_actor_and_operation(self):
        from .studio_idea_sync import request_card_sync
        card = self.card()
        state, _, job = record_studio_change(card, actor=self.admin)
        self.assertNotEqual(request_card_sync(state, 'push', actor=self.member).pk, job.pk)
        self.assertNotEqual(request_card_sync(state, 'pull', actor=self.admin).pk, job.pk)
        card.body = 'A newer revision'
        card.save(update_fields=['body'])
        state, _, newer = record_studio_change(card, actor=self.admin)
        self.assertNotEqual(newer.pk, job.pk)
        StudioIdeaOutbox.objects.filter(pk=newer.pk).update(available_at=timezone.now()+timezone.timedelta(minutes=3))
        newer.refresh_from_db()
        pending = request_card_sync(state, 'push', actor=self.admin)
        self.assertEqual((pending.pk, pending.available_at), (newer.pk, newer.available_at))
