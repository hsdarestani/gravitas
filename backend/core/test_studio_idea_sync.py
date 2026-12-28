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
