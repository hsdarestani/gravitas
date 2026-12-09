import json
from hashlib import sha256
from unittest.mock import patch
from django.test import TransactionTestCase
from .test_canonical_projects import MemoryDAV
from .canonical_journal import (
    WriteBatch, RecoveryRequired, commit_witness, reconcile_acl_journal,
    recover_journal, recover_project, write_batch,
)
from .canonical_models import CanonicalWriteCommit


class CanonicalJournalTests(TransactionTestCase):
    def setUp(self):
        from types import SimpleNamespace
        self.project = SimpleNamespace(pk=71)
        self.dav = MemoryDAV()
        for target, kwargs in [
            ('core.canonical_projects.dav_read', {'side_effect': self.dav.read}),
            ('core.canonical_projects.dav_write', {'side_effect': self.dav.write}),
            ('core.canonical_journal.dav_delete', {'side_effect': self.dav.delete}),
            ('core.canonical_journal.cloud.project_mountpoint', {'return_value': 'project'}),
            ('core.canonical_journal.cloud._admin_auth', {'return_value': ('service', 'fixture')}),
            ('core.canonical_journal.cloud._admin_dav_url', {'side_effect': lambda path: path}),
            ('core.canonical_journal.cloud.project_group_id', {'return_value': 'group'}),
            ('core.canonical_journal.cloud.admin_make_folder', {}),
            ('core.canonical_journal.cloud.set_team_folder_acl', {}),
            ('core.canonical_acl.protect_service_folder', {}),
        ]:
            p = patch(target, **kwargs); p.start(); self.addCleanup(p.stop)

    def test_recovery_preserves_active_batch_and_recovers_previous_crashed_batch(self):
        from types import SimpleNamespace
        from xml.sax.saxutils import escape
        old_path = 'project/02_Working/Research/notes/previous.md'
        before = self.dav.write(old_path, 'original')
        crashed = WriteBatch()
        crashed.put(self.project, old_path, 'crashed edit', before['etag'])
        with write_batch() as active:
            current_path = 'project/project.md'
            active.put(self.project, current_path, 'current edit', None)
            paths = [crashed.journals[71]['path'], active.journals[71]['path']]
            listing = '<d:multistatus xmlns:d="DAV:">' + ''.join(
                '<d:response><d:href>' + escape(path) + '</d:href></d:response>'
                for path in paths) + '</d:multistatus>'
            with patch('core.canonical_journal.cloud._request', return_value=SimpleNamespace(
                    status_code=207, content=listing.encode())):
                recover_project(self.project)
            self.assertEqual(self.dav.files[old_path]['content'], 'original')
            self.assertEqual(self.dav.files[current_path]['content'], 'current edit')
            self.assertEqual(json.loads(self.dav.files[paths[0]]['content'])['state'], 'rolled_back')
            self.assertEqual(json.loads(self.dav.files[paths[1]]['content'])['state'], 'pending')
            active.persist(active.journals[71])
            commit_witness(active)
        self.assertEqual(json.loads(self.dav.files[paths[1]]['content'])['state'], 'committed')

    def test_native_acl_revision_can_rebase_only_unchanged_persisted_journal(self):
        batch = WriteBatch(); journal = batch.journal(self.project)
        batch.persist(journal)
        self.dav.files[journal['path']]['etag'] = '"acl-revision"'
        journal['manifest']['review'] = 'next operation'
        batch.persist(journal)
        self.assertEqual(json.loads(self.dav.files[journal['path']]['content'])['review'], 'next operation')

    def test_rebased_journal_rejects_changed_manifest_and_replaced_native_identity(self):
        for change in ({'content': '{}', 'etag': '"external"'}, {'file_id': 'replaced', 'etag': '"external"'}):
            with self.subTest(change=change):
                batch = WriteBatch(); journal = batch.journal(self.project)
                batch.persist(journal)
                self.dav.files[journal['path']].update(change)
                journal['manifest']['review'] = 'next operation'
                with self.assertRaises(RecoveryRequired): batch.persist(journal)

    def test_rebased_journal_keeps_conditional_write_race_closed(self):
        batch = WriteBatch(); journal = batch.journal(self.project)
        batch.persist(journal)
        self.dav.files[journal['path']]['etag'] = '"acl-revision"'
        with patch('core.canonical_projects.dav_write', return_value=None) as write:
            with self.assertRaises(RecoveryRequired): batch.persist(journal)
        self.assertEqual(write.call_args.args[2], '"acl-revision"')

    def test_failed_second_file_restores_first_after_database_rollback(self):
        before = self.dav.write('project/project.md', 'original')
        batch = WriteBatch()
        batch.put(self.project, 'project/project.md', 'edited', before['etag'])
        second = self.dav.write('project/02_Working/Research/notes/other.md', 'b')
        self.assertIsNone(batch.put(self.project, 'project/02_Working/Research/notes/other.md', 'wrong', 'stale-etag'))
        batch.finalize()
        self.assertEqual(self.dav.files['project/project.md']['content'], 'original')
        manifest = json.loads(self.dav.files[batch.journals[71]['path']]['content'])
        self.assertEqual(manifest['state'], 'rolled_back')

    def test_commit_witness_rolls_back_with_database_transaction(self):
        from django.db import transaction
        before = self.dav.write('project/project.md', 'original')
        with self.assertRaisesMessage(ValueError, 'later operation failed'):
            with write_batch() as batch, transaction.atomic():
                batch.put(self.project, 'project/project.md', 'edited', before['etag'])
                commit_witness(batch)
                raise ValueError('later operation failed')
        self.assertFalse(CanonicalWriteCommit.objects.filter(pk=batch.id).exists())
        self.assertEqual(self.dav.files['project/project.md']['content'], 'original')

    def test_outer_transaction_rollback_leaves_pending_journal_for_recovery(self):
        from django.db import transaction
        path = 'project/project.md'
        before = self.dav.write(path, 'original')
        with self.assertRaises(ValueError):
            with transaction.atomic():
                with write_batch() as batch, transaction.atomic():
                    batch.put(self.project, path, 'edited', before['etag'])
                    commit_witness(batch)
                manifest = json.loads(self.dav.files[batch.journals[71]['path']]['content'])
                self.assertEqual(manifest['state'], 'pending')
                raise ValueError('outer failure')
        self.assertFalse(CanonicalWriteCommit.objects.filter(pk=batch.id).exists())
        batch.finalize()
        self.assertEqual(self.dav.files[path]['content'], 'original')

    def test_committed_database_witness_preserves_remote_and_replay(self):
        before = self.dav.write('project/project.md', 'original')
        batch = WriteBatch(); batch.put(self.project, 'project/project.md', 'edited', before['etag'])
        commit_witness(batch); batch.finalize(); batch.finalize()
        self.assertEqual(self.dav.files['project/project.md']['content'], 'edited')
        self.assertTrue(CanonicalWriteCommit.objects.filter(pk=batch.id).exists())

    def test_new_file_is_conditionally_removed_on_rollback(self):
        batch = WriteBatch(); batch.put(self.project, 'project/project.md', 'new', None)
        batch.finalize()
        self.assertNotIn('project/project.md', self.dav.files)

    def acl_store(self):
        from .canonical_acl import normalize
        path = 'project/02_Working/Research/notes/item'
        old = [{'type': 'group', 'id': 'group', 'mask': 31, 'permissions': 1}]
        state = {'rules': normalize(old), 'etag': '"acl1"'}
        def read(target):
            self.assertEqual(target, path)
            return {'rules': [dict(r) for r in state['rules']], 'etag': state['etag']}
        def write(target, rules, expected):
            self.assertEqual(target, path)
            if expected != state:
                return None
            state['rules'] = normalize(rules)
            state['etag'] += 'n'
            return read(target)
        for target, fn in [('core.canonical_acl.read_acl', read), ('core.canonical_acl.write_acl', write)]:
            p = patch(target, side_effect=fn); p.start(); self.addCleanup(p.stop)
        return path, old, state

    def test_acl_rollback_restores_previous_permissions_and_commit_retains_new(self):
        path, old, state = self.acl_store()
        batch = WriteBatch(); batch.acl(self.project, path, [])
        self.assertEqual(state['rules'], [])
        batch.finalize(); batch.finalize()
        self.assertEqual(state['rules'], old)
        batch = WriteBatch(); batch.acl(self.project, path, [])
        commit_witness(batch); batch.finalize()
        self.assertEqual(state['rules'], [])

    def test_external_acl_change_is_preserved_during_recovery(self):
        path, old, state = self.acl_store()
        batch = WriteBatch(); batch.acl(self.project, path, [])
        state['rules'] = [{'type': 'user', 'id': 'external-owner', 'mask': 31, 'permissions': 31}]
        with self.assertRaises(RecoveryRequired):
            batch.finalize()
        self.assertEqual(state['rules'][0]['id'], 'external-owner')

    def test_root_acl_uses_etag_after_its_descendant_journal_write(self):
        before = {'rules': [{'type': 'group', 'id': 'group', 'mask': 31, 'permissions': 1}], 'etag': 'old'}
        current = dict(before, etag='after-journal')
        with patch('core.canonical_acl.read_acl', side_effect=[before, current]), patch('core.canonical_acl.write_acl', return_value={'rules': [], 'etag': 'written'}) as write:
            WriteBatch().acl(self.project, 'project', [])
        write.assert_called_once_with('project', [], current)

    def test_external_acl_change_between_journal_and_write_is_preserved(self):
        before = {'rules': [], 'etag': 'old'}
        external = {'rules': [{'type': 'user', 'id': 'external', 'mask': 31, 'permissions': 31}], 'etag': 'changed'}
        with patch('core.canonical_acl.read_acl', side_effect=[before, external]), patch('core.canonical_acl.write_acl') as write:
            with self.assertRaises(RecoveryRequired):
                WriteBatch().acl(self.project, 'project', [{'type': 'group', 'id': 'group', 'mask': 31, 'permissions': 1}])
        write.assert_not_called()

    def test_ambiguous_acl_write_stops_for_review(self):
        path, old, state = self.acl_store()
        batch = WriteBatch()
        from .canonical_acl import write_acl
        def crash(*args):
            write_acl(*args)
            raise RuntimeError('crash after ACL write')
        with patch('core.canonical_acl.write_acl', side_effect=crash):
            with self.assertRaises(RuntimeError):
                batch.acl(self.project, path, [])
        with self.assertRaises(RecoveryRequired):
            batch.finalize()

    def test_acknowledged_acl_survives_temporary_readback_failure(self):
        from .canonical_acl import NativeAclReadbackPending
        path, old, state = self.acl_store()
        from .canonical_acl import write_acl
        batch = WriteBatch()

        def delayed_receipt(*args):
            write_acl(*args)
            raise NativeAclReadbackPending()

        with patch('core.canonical_acl.write_acl', side_effect=delayed_receipt):
            with self.assertRaises(NativeAclReadbackPending):
                batch.acl(self.project, path, [])
        journal = batch.journals[self.project.pk]['path']
        self.assertEqual(json.loads(self.dav.files[journal]['content'])['operations'][0]['written'], {'rules': []})
        self.assertEqual(recover_journal(journal), 'rolled_back')
        self.assertEqual(state['rules'], old)

    def test_terminal_listing_cache_requires_both_native_identity_and_revision(self):
        from types import SimpleNamespace
        from xml.sax.saxutils import escape
        batch = WriteBatch()
        batch.put(self.project, 'project/project.md', 'content', None)
        commit_witness(batch)
        batch.finalize()
        path = batch.journals[self.project.pk]['path']
        remote = self.dav.files[path]
        remote['file_id'] = '123'

        def listing(file_id):
            return SimpleNamespace(status_code=207, content=(
                '<d:multistatus xmlns:d="DAV:" xmlns:o="http://owncloud.org/ns"><d:response>'
                f'<d:href>{escape(path)}</d:href><d:propstat><d:prop>'
                f'<d:getetag>{escape(remote["etag"])}</d:getetag><o:id>{file_id}</o:id>'
                '</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response></d:multistatus>'
            ).encode())

        confirmed = {}
        with patch('core.canonical_journal.cloud._request', return_value=listing('123')) as request, \
                patch('core.canonical_projects.dav_read', wraps=self.dav.read) as read:
            recover_project(self.project, confirmed=confirmed)
            recover_project(self.project, confirmed=confirmed)
            self.assertEqual(read.call_count, 1)
            request.return_value = listing('124')
            recover_project(self.project, confirmed=confirmed)
            self.assertEqual(read.call_count, 2)

    def test_reviewed_acl_reconciliation_keeps_effective_access_and_is_pinned(self):
        path, old, state = self.acl_store()
        from .canonical_acl import write_acl
        batch = WriteBatch()

        def ambiguous_write(*args):
            write_acl(*args)
            raise RuntimeError('response lost')

        with patch('core.canonical_acl.write_acl', side_effect=ambiguous_write):
            with self.assertRaises(RuntimeError):
                batch.acl(self.project, path, [])
        journal = batch.journals[self.project.pk]['path']
        digest = sha256(self.dav.files[journal]['content'].encode()).hexdigest()
        acl_digest = sha256(json.dumps([], sort_keys=True).encode()).hexdigest()
        with patch('core.canonical_models.CanonicalProject.objects.select_for_update'), \
                patch('core.canonical_acl.write_acl') as write:
            with self.assertRaisesMessage(RecoveryRequired, 'canonical_reviewed_journal_changed'):
                reconcile_acl_journal(self.project, batch.id, 'stale', acl_digest)
            state['rules'] = old
            with self.assertRaisesMessage(RecoveryRequired, 'canonical_reviewed_acl_changed'):
                reconcile_acl_journal(self.project, batch.id, digest, acl_digest)
            state['rules'] = []
            self.assertEqual(reconcile_acl_journal(self.project, batch.id, digest, acl_digest), 'reconciled')
            self.assertEqual(recover_journal(journal), 'reconciled')
            self.assertEqual(state['rules'], [])
            write.assert_not_called()
        self.assertFalse(CanonicalWriteCommit.objects.filter(pk=batch.id).exists())

    def test_deleted_file_restored_on_rollback_and_kept_deleted_on_commit(self):
        path = 'project/02_Working/Research/notes/note.md'
        before = self.dav.write(path, 'original note')
        batch = WriteBatch()
        self.assertTrue(batch.delete(self.project, path, before['etag']))
        self.assertNotIn(path, self.dav.files)
        batch.finalize()
        self.assertEqual(self.dav.files[path]['content'], 'original note')
        batch = WriteBatch()
        self.assertTrue(batch.delete(self.project, path, self.dav.files[path]['etag']))
        commit_witness(batch); batch.finalize(); batch.finalize()
        self.assertNotIn(path, self.dav.files)

    def test_delete_recovery_preserves_external_recreation(self):
        path = 'project/02_Working/Research/notes/note.md'
        before = self.dav.write(path, 'original')
        batch = WriteBatch(); batch.delete(self.project, path, before['etag'])
        self.dav.write(path, 'external recreation')
        with self.assertRaises(RecoveryRequired):
            batch.finalize()
        self.assertEqual(self.dav.files[path]['content'], 'external recreation')

    def test_unchanged_original_with_acl_etag_rebase_needs_no_rollback_write(self):
        path = 'project/project.md'
        before = self.dav.write(path, 'original')
        batch = WriteBatch()
        batch.put(self.project, path, 'temporary edit', before['etag'])
        # External/native actions restored the original bytes but changed ETag.
        # This cannot justify another write; recovery may only mark restored.
        self.dav.files[path]['content'] = 'original'
        # MemoryDAV allocates a new native ID on every PUT, unlike a real
        # overwrite. Restore the native identity to simulate an ACL-only
        # ETag rebase on the exact same original file.
        self.dav.files[path]['file_id'] = before['file_id']
        self.dav.files[path]['etag'] = '"native-acl-etag"'
        with patch('core.canonical_projects.dav_write', wraps=self.dav.write) as write:
            self.assertEqual(recover_journal(batch.journals[71]['path']), 'rolled_back')
        self.assertEqual(self.dav.files[path]['content'], 'original')
        self.assertEqual(self.dav.files[path]['etag'], '"native-acl-etag"')
        self.assertFalse(any(call.args[0] == path for call in write.call_args_list))

    def test_external_edit_is_never_overwritten_by_recovery(self):
        before = self.dav.write('project/project.md', 'original')
        batch = WriteBatch(); batch.put(self.project, 'project/project.md', 'edited', before['etag'])
        self.dav.external('project/project.md', 'external writer')
        with self.assertRaises(RecoveryRequired):
            batch.finalize()
        self.assertEqual(self.dav.files['project/project.md']['content'], 'external writer')

    def test_worker_crash_before_write_leaves_safe_replayable_journal(self):
        before = self.dav.write('project/project.md', 'original')
        batch = WriteBatch()
        original = self.dav.write
        def crashing(path, content, etag=None):
            if path == 'project/project.md':
                raise RuntimeError('worker stopped before PUT')
            return original(path, content, etag)
        with patch('core.canonical_projects.dav_write', side_effect=crashing):
            with self.assertRaises(RuntimeError):
                batch.put(self.project, 'project/project.md', 'edited', before['etag'])
        self.assertEqual(recover_journal(batch.journals[71]['path']), 'rolled_back')

    def test_ambiguous_write_without_durable_etag_requires_review(self):
        before = self.dav.write('project/project.md', 'original')
        batch = WriteBatch(); original = self.dav.write
        def crashing(path, content, etag=None):
            result = original(path, content, etag)
            if path == 'project/project.md':
                raise RuntimeError('worker stopped after PUT')
            return result
        with patch('core.canonical_projects.dav_write', side_effect=crashing):
            with self.assertRaises(RuntimeError):
                batch.put(self.project, 'project/project.md', 'edited', before['etag'])
        with self.assertRaises(RecoveryRequired):
            recover_journal(batch.journals[71]['path'])
        self.assertEqual(self.dav.files['project/project.md']['content'], 'edited')


    def test_unchanged_acl_has_no_unwritten_journal_to_recover(self):
        path, old, state = self.acl_store()
        batch = WriteBatch()
        self.assertEqual(batch.acl(self.project, path, old), state)
        self.assertEqual(batch.journals, {})
        batch.finalize()
        self.assertFalse(self.dav.files)

    def test_stale_initial_file_save_has_no_missing_journal_on_finalize(self):
        before = self.dav.write('project/project.md', 'external')
        batch = WriteBatch()
        self.assertIsNone(batch.put(self.project, 'project/project.md', 'mine', '"stale"'))
        self.assertEqual(batch.journals, {})
        batch.finalize()
        self.assertEqual(self.dav.files['project/project.md'], before)
