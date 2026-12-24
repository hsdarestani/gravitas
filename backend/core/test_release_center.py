from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from lxml import html

from .release_models import ReleaseChange, ReleaseEvent, ReleaseRevision
from .visual_registry import PAGES, document, fields_for, validate_edits, values_for


BASE = '/api/release-center/changes/'


@override_settings(RELEASE_CENTER_ENABLED=True)
class ReleaseCenterTest(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.author, self.reviewer, self.manager = (
            users.create_superuser(f'{role}@example.test', email=f'{role}@example.test')
            for role in ('author', 'reviewer', 'manager')
        )
        self.clients = {}
        for actor in (self.author, self.reviewer, self.manager):
            session = Client()
            session.force_login(actor)
            self.clients[actor.pk] = session
        self.member = users.create_user('ordinary@example.test')
        self.members = Client()
        self.members.force_login(self.member)

    def post(self, actor, url, data, code=200):
        response = self.clients[actor.pk].post(url, data, content_type='application/json')
        self.assertEqual(response.status_code, code, response.content)
        return response.json()

    def create(self, edits=None):
        return self.post(self.author, BASE, {
            'kind':'visual', 'page':'home', 'title':'Staging homepage improvements',
            'edits': edits or {'heading':'A changed hero'},
        }, 201)['change']

    def step(self, change, actor, action, code=200):
        response = self.post(actor, f"{BASE}{change['id']}/", {
            'action': action, 'sequence': change['sequence'], 'note':'Synthetic QA evidence',
            **({'confirm': action.removeprefix('publish_'), 'revision': change['revision'],
                'before': change['before'], 'after': change['after'], 'live': action == 'publish_production'}
               if action.startswith('publish_') else {}),
        }, code)
        return response.get('change', response)

    def approve(self, change):
        change = self.step(change, self.author, 'submit')
        for action in ('validate', 'ready', 'review', 'approve'):
            change = self.step(change, self.reviewer, action)
        return change

    def test_core_admin_gets_visual_editor_without_separate_django_permissions(self):
        from .models import WorkspaceMembership
        from .platform_runtime_v3 import ensure_platform_workspaces
        spaces = ensure_platform_workspaces(self.author)
        user = self.member
        membership = WorkspaceMembership.objects.create(workspace=spaces['core'],user=user,role='member')
        self.assertEqual(self.members.get(BASE).status_code,403)
        membership.role = 'admin'
        membership.save(update_fields=['role'])
        result = self.members.get(BASE)
        self.assertEqual(result.status_code,200,result.content)
        self.assertEqual(result.json()['capabilities'],{'author':True,'review':True,'rehearse':True})
        self.assertFalse(result.json()['production_enabled'])
        self.assertEqual(self.members.get('/api/release-center/visual/home/preview/').status_code,200)
        membership.role = 'member'
        membership.save(update_fields=['role'])
        self.assertEqual(self.members.get(BASE).status_code,403)

    def test_every_registry_entry_matches_exactly_one_source_element(self):
        for page in PAGES:
            self.assertEqual(set(values_for(page)), set(fields_for(page)))

    def test_staging_page_bindings_cover_copy_and_allow_restoring_defaults(self):
        for page in ('about', 'support'):
            root = document(page)
            keys = root.xpath('//*[@data-visual-field]/@data-visual-field')
            self.assertCountEqual(keys, fields_for(page))
            self.assertFalse(set(root.xpath('//*[@data-visual-ref]/@data-visual-ref')) - set(keys))
            values = values_for(page)
            self.assertEqual(validate_edits(page, values), values)
            for text in root.xpath('//main//text()[normalize-space() and not(ancestor::*[@data-visual-field or @data-visual-ref])]'):
                self.assertFalse(any(c.isalpha() for c in text), text)

    @override_settings(GRAVIQUEST_STAGING=True)
    def test_native_pages_publish_only_reviewed_copy_and_restore(self):
        public = Client()
        for page, edits in {
            'about': {'heading': 'Our story', 'copy_intro_mission': 'is a learning community'},
            'support': {'heading_accent': 'our project', 'checkout_cta': 'Continue securely',
                        'copy_faq_monthly_answer': 'Select monthly to begin.'},
        }.items():
            baseline = values_for(page)
            projection = f'/api/release-center/copy/{page}/'
            payload = {'kind': 'visual', 'page': page, 'title': 'Copy QA', 'edits': edits}
            self.assertEqual(public.post(BASE, payload, content_type='application/json').status_code, 401)
            self.assertEqual(self.members.post(BASE, payload, content_type='application/json').status_code, 403)
            draft = self.post(self.author, BASE, payload, 201)['change']
            url = f"/api/release-center/visual/{page}/preview/?change={draft['id']}"
            self.assertEqual(public.get(url).status_code, 401)
            preview = self.clients[self.author.pk].get(url)
            self.assertNotContains(preview, '<script')
            for value in edits.values():
                self.assertContains(preview, value)
            released = self.step(self.approve(draft), self.manager, 'rehearse')
            self.assertEqual(public.get(projection).json()['values'], {})
            if page == 'support':
                self.assertNotContains(public.get('/support'), edits['checkout_cta'])
            published = self.step(released, self.manager, 'publish_staging')
            self.assertEqual(public.get(projection).json()['values'], edits)
            self.assertEqual(published['history'][-1]['action'], 'published_staging')
            if page == 'support':
                response = public.get('/support')
                self.assertEqual(response['X-Robots-Tag'], 'noindex, nofollow')
                self.assertIn("form-action 'none'", response['Content-Security-Policy'])
                self.assertContains(response, edits['checkout_cta'])
                self.assertContains(response, edits['copy_faq_monthly_answer'])
                document = html.fromstring(response.content.decode())
                self.assertEqual(document.xpath('//*[@data-amount]/@data-amount'), ['5', '10', '25', '50'])
                self.assertTrue(document.xpath('//script[@nonce]'))
                self.assertFalse(document.xpath('//script[not(@src) and not(@nonce)]'))
            restoration = self.step(published, self.author, 'restore', 201)
            reverted = self.step(self.approve(restoration), self.manager, 'rehearse')
            self.step(reverted, self.manager, 'publish_staging')
            self.assertEqual(public.get(projection).json()['values'], {k: baseline[k] for k in edits})
        self.assertContains(public.get('/support'), baseline['copy_faq_monthly_answer'])
        self.assertNotContains(public.get('/support'), edits['copy_faq_monthly_answer'])
        self.assertEqual(public.post('/support').status_code, 405)
        with self.settings(GRAVIQUEST_STAGING=False):
            self.assertEqual(public.get('/support').status_code, 404)
            self.assertEqual(public.get(projection).status_code, 404)

    def test_support_financial_settings_are_outside_the_visual_schema(self):
        for field in ('currency', 'amount', 'stripe_key', 'checkout_url'):
            self.post(self.author, BASE, {
                'kind': 'visual', 'page': 'support', 'title': 'Unsupported setting', 'edits': {field: '10'},
            }, 400)

    def test_roles_preview_draft_approval_publication_and_versioned_restore(self):
        self.assertEqual(Client().get(BASE).status_code, 401)
        self.assertEqual(self.members.get(BASE).status_code, 403)
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.author)
        self.assertEqual(strict.post(BASE, {'kind':'development'}, content_type='application/json').status_code, 403)
        edits = {'heading':'New heading', 'cta_label':'Browse the Topics', 'hero_spacing':'compact'}
        draft = self.create(edits)
        self.assertNotIn('New heading', values_for('home').values())
        preview = f"/api/release-center/visual/home/preview/?change={draft['id']}"
        self.assertEqual(self.members.get(preview).status_code, 403)
        rendered = self.clients[self.author.pk].get(preview)
        self.assertContains(rendered, 'New heading')
        self.assertContains(rendered, 'Browse the Topics')
        self.assertNotContains(rendered, '<script')
        self.assertIn("default-src 'none'", rendered['Content-Security-Policy'])
        with self.settings(RELEASE_CENTER_ENABLED=False):
            self.assertEqual(self.clients[self.author.pk].get(BASE).status_code, 404)

        change = self.step(draft, self.author, 'submit')
        self.step(change, self.author, 'validate', 403)
        for action in ('validate','ready','review','approve'):
            change = self.step(change, self.reviewer, action)
        self.assertEqual(change['approved_revision'], 1)
        published = self.step(change, self.manager, 'rehearse')
        self.assertEqual(published['state'], 'released')
        self.step(change, self.manager, 'rehearse', 409)
        rendered = self.clients[self.author.pk].get('/api/release-center/visual/home/preview/?target=rehearsal')
        self.assertContains(rendered, 'New heading')

        restoration = self.step(published, self.author, 'restore', 201)
        self.step(published, self.author, 'restore', 409)
        self.assertEqual(restoration['restore_of'], published['id'])
        restored = self.step(self.approve(restoration), self.manager, 'rehearse')
        self.assertEqual(restored['state'], 'released')
        self.assertEqual(ReleaseChange.objects.get(pk=draft['id']).state, 'rolled_back')
        self.assertTrue(ReleaseEvent.objects.filter(change_id=draft['id'], action='rehearsal_restored').exists())
        rendered = self.clients[self.author.pk].get('/api/release-center/visual/home/preview/?target=rehearsal')
        self.assertNotContains(rendered, 'New heading')

    def test_reject_and_revise_gets_new_independent_review(self):
        draft = self.step(self.create(), self.author, 'submit')
        for action in ('validate','ready','review'):
            draft = self.step(draft, self.reviewer, action)
        rejected = self.step(draft, self.reviewer, 'reject')
        self.step(rejected, self.manager, 'rehearse', 409)
        response = self.clients[self.author.pk].patch(f"{BASE}{draft['id']}/", {
            'sequence': rejected['sequence'], 'title':'Corrected draft', 'edits':{'heading':'Another heading'},
        }, content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        revised = response.json()['change']
        self.assertEqual((revised['sequence'], revised['revision'], revised['state']),
                         (rejected['sequence'] + 1, 2, 'draft'))
        self.assertIsNone(revised['approved_revision'])
        self.assertEqual(ReleaseRevision.objects.filter(change_id=draft['id']).count(), 2)

    def test_conflicting_drafts_stale_updates_and_untrusted_values(self):
        first = self.create()
        second = self.create({'heading':'A conflicting draft'})
        compatible = self.create({'cta_label':'Independent label'})
        self.step(self.approve(first), self.manager, 'rehearse')
        self.step(self.approve(second), self.manager, 'rehearse', 409)
        self.step(self.approve(compatible), self.manager, 'rehearse')
        for edits in ({'heading':'<script>alert(1)</script>'}, {'cta_link':'javascript:alert(1)'},
                      {'hero_spacing':'url(https://example.test)'}, {'css':'display:none'}):
            self.post(self.author, BASE, {
                'kind':'visual', 'page':'home', 'title':'Rejected input', 'edits':edits,
            }, 400)

    def test_development_validation_requires_verified_exact_ci(self):
        sha = 'a' * 40
        draft = self.post(self.author, BASE, {
            'kind': 'development', 'title': 'Linked development change', 'pr': 409, 'sha': sha,
        }, 201)['change']
        draft = self.step(draft, self.author, 'submit')
        draft = self.step(draft, self.reviewer, 'validate')
        url = f"{BASE}{draft['id']}/"
        data = {'action': 'ready', 'sequence': draft['sequence'], 'note': 'QA evidence', 'ci_run': 15}
        repository = {'full_name': 'hsdarestani/gravitas'}
        run = {'repository':repository, 'head_repository':repository, 'head_sha':'b' * 40,
               'path':'.github/workflows/platform-ci.yml', 'status':'completed', 'conclusion':'success'}
        with patch('core.release_evidence.public_json', return_value=run):
            self.post(self.reviewer, url, data, 400)
            run['head_sha'] = sha
            accepted = self.post(self.reviewer, url, data)['change']
        self.assertEqual(accepted['state'], 'ready_for_qa')
        self.assertEqual(accepted['history'][-1]['evidence']['run_id'], 15)

    @override_settings(GRAVIQUEST_STAGING=True)
    def test_copy_shared_projection_conflicts_and_restoration(self):
        key = 'shared_footer_statement'
        initial = values_for('lab')[key]
        public = '/api/release-center/copy/lab/'
        first = self.create({key: 'A new footer.'})
        other = self.post(self.author, BASE, {
            'kind': 'visual', 'page': 'topics', 'title': 'Competing edit',
            'edits': {key: 'Different footer.'},
        }, 201)['change']
        self.assertEqual(Client().get(public).json()['values'], {})
        self.step(first, self.manager, 'publish_staging', 409)
        released = self.step(self.approve(first), self.manager, 'rehearse')
        self.assertEqual(Client().get(public).json()['values'], {})
        self.step(self.approve(other), self.manager, 'rehearse', 409)
        with self.settings(GRAVIQUEST_STAGING=False):
            self.step(released, self.manager, 'publish_staging', 403)
            self.assertEqual(Client().get(public).status_code, 404)
        published = self.step(released, self.manager, 'publish_staging')
        self.assertEqual(Client().get(public).json()['values'], {key: 'A new footer.'})
        self.step(published, self.manager, 'publish_staging', 409)
        restore = self.step(published, self.author, 'restore', 201)
        reverted = self.step(self.approve(restore), self.manager, 'rehearse')
        self.step(reverted, self.manager, 'publish_staging')
        self.assertEqual(Client().get(public).json()['values'][key], initial)

    def test_copy_mentions_are_field_scoped_and_do_not_grant_access(self):
        draft = self.create()
        url = f"{BASE}{draft['id']}/"
        body = dict(action='comment', field='heading', sequence=1, note='@ordinary@example.test')
        self.post(self.author, url, body, 400)
        body['note'] = 'Review @reviewer@example.test'
        self.post(self.author, url, dict(body, field='missing'), 400)
        item = self.post(self.author, url, body)['change']
        self.assertEqual(item['history'][-1]['evidence']['mentions'], [self.reviewer.pk])
        self.assertEqual(item['revision'], 1)
        self.assertEqual(item['sequence'], 2)
        self.post(self.author, url, body, 409)
        self.assertEqual(self.members.get(url).status_code, 403)
        self.assertEqual(self.clients[self.reviewer.pk].get(BASE).json()['mentions'][0]['change_id'], draft['id'])

    def test_copy_ids_and_field_bindings(self):
        catalog = self.clients[self.author.pk].get('/api/release-center/visual/').json()
        shared = {}
        for page in catalog['pages']:
            for field in page['fields']:
                if field['id'].startswith('shared_'):
                    self.assertEqual(field['content_id'], field['id'])
                    self.assertEqual(shared.setdefault(field['id'], field['value']), field['value'])
                else:
                    self.assertEqual(field['content_id'], page['id'] + '.' + field['id'])
        self.assertIn('shared_nav_topics', shared)
        self.assertIn('shared_footer_statement', shared)

    @override_settings(GRAVIQUEST_STAGING=False, PUBLIC_BASE_URL='https://graviquest.com',
                       GQ_PUBLISH_REVIEWED_COPY=True)
    def test_production_publication_requires_exact_independently_reviewed_revision(self):
        public = '/api/release-center/copy/home/'
        first = self.create()
        self.step(first, self.manager, 'publish_production', 409)
        released = self.step(self.approve(first), self.manager, 'rehearse')
        self.assertEqual(Client().get(public).json()['values'], {})
        self.post(self.author, f"{BASE}{released['id']}/", {
            'action':'publish_production', 'sequence':released['sequence'], 'confirm':'production',
            'revision':released['revision'], 'before':released['before'], 'after':released['after'],
        }, 400)
        self.step(released, self.manager, 'publish_staging', 403)
        with self.settings(GRAVIQUEST_STAGING=True):
            self.step(released, self.manager, 'publish_production', 403)
        with self.settings(GQ_PUBLISH_REVIEWED_COPY=False):
            self.step(released, self.manager, 'publish_production', 403)
        published = self.step(released, self.manager, 'publish_production')
        self.assertEqual(Client().get(public).json()['values'], {'heading': 'A changed hero'})
        self.step(published, self.manager, 'publish_production', 409)
        restoration = self.step(published, self.author, 'restore', 201)
        reverted = self.step(self.approve(restoration), self.manager, 'rehearse')
        self.step(reverted, self.manager, 'publish_production')
        self.assertEqual(Client().get(public).json()['values']['heading'], values_for('home')['heading'])

    @override_settings(GRAVIQUEST_STAGING=True)
    def test_topic_context_is_scoped_to_published_topic(self):
        from .models import ContentItem
        item = ContentItem.objects.create(kind='topic', slug='qa-context', title='Original', status='published')
        page = f'topic-{item.pk}'
        client = self.clients[self.author.pk]
        url = f'/api/release-center/visual/{page}/preview/?target=published'
        self.assertContains(client.get(url), 'Original')
        self.assertEqual(values_for(page), {'heading': 'Original'})
        item.status = 'draft'
        item.save()
        self.assertEqual(client.get(url).status_code, 404)

    @override_settings(GRAVIQUEST_STAGING=True)
    def test_direct_submitted_copy_confirmation_conflict_and_restore(self):
        public = '/api/release-center/copy/home/'
        draft = self.create()
        competing = self.create({'heading':'Other heading'})
        submitted = self.step(draft, self.author, 'submit')
        url = f"{BASE}{draft['id']}/"
        payload = {'action':'publish_staging', 'sequence':submitted['sequence']}
        self.post(self.author, url, payload, 400)
        self.post(self.author, url, dict(payload, confirm='staging', revision=1,
                  before=submitted['before'], after={'heading':'Changed after review'}), 400)
        self.step(submitted, self.manager, 'publish_staging', 409)
        self.assertEqual(Client().get(public).json()['values'], {})
        published = self.step(submitted, self.author, 'publish_staging')
        self.assertEqual(Client().get(public).json()['values'], draft['after'])
        self.assertEqual(published['history'][-1]['evidence']['method'], 'direct')
        self.assertEqual(self.clients[self.author.pk].get(url).json()['change']['publications'][0]['revision'], 1)
        self.step(competing, self.author, 'publish_staging', 409)
        restore = self.step(published, self.author, 'restore', 201)
        self.step(restore, self.author, 'publish_staging')
        self.assertEqual(Client().get(public).json()['values'], draft['before'])

    @override_settings(GRAVIQUEST_STAGING=False, PUBLIC_BASE_URL='https://graviquest.com',
                       GQ_PUBLISH_REVIEWED_COPY=True)
    def test_direct_production_requires_live_confirmation_and_text_only(self):
        draft = self.create()
        self.step(self.create({'cta_link':'/lab'}), self.author, 'publish_production', 409)
        self.step(draft, self.author, 'publish_staging', 403)
        self.post(self.author, f"{BASE}{draft['id']}/", {
            'action':'publish_production', 'sequence':draft['sequence'], 'confirm':'production',
            'revision':draft['revision'], 'before':draft['before'], 'after':draft['after'], 'live':False,
        }, 400)
        self.step(draft, self.author, 'publish_production')
        self.assertEqual(Client().get('/api/release-center/copy/home/').json()['values'], draft['after'])

    @override_settings(GRAVIQUEST_STAGING=True)
    def test_writer_requires_separate_staging_grant(self):
        from django.contrib.auth.models import Permission
        from .models import WorkspaceMembership
        from .platform_runtime_v3 import ensure_platform_workspaces
        spaces = ensure_platform_workspaces(self.author)
        WorkspaceMembership.objects.create(workspace=spaces['core'],user=self.member,role='member')
        self.clients[self.member.pk] = self.members
        def grant(code):
            self.member.user_permissions.add(Permission.objects.get(content_type__app_label='core', codename=code))
        grant('author_release_change')
        access = '/api/release-center/publisher-access/'
        data = {'target':'staging', 'action':'grant', 'username':self.member.username}
        self.post(self.member, access, data, 403)
        self.post(self.manager, access, dict(data, target='production'), 403)
        draft = self.post(self.member, BASE, {'kind':'visual','page':'home','title':'Copy',
                          'edits':{'heading':'Independent grant'}}, 201)['change']
        self.step(draft, self.member, 'publish_staging', 403)
        self.assertTrue(self.post(self.manager, access, data)['publisher'])
        self.step(draft, self.member, 'publish_staging')

        self.assertFalse(self.post(self.manager, access, dict(data, action='revoke'))['publisher'])

    def restore_fields(self, source, fields, target='staging', code=201):
        return self.post(self.author, f"{BASE}{source['id']}/", {
            'action':'restore_publication', 'sequence':source['sequence'], 'revision':source['revision'],
            'fields':fields, 'confirm':target, 'live':target=='production',
            'before':{k:source['after'][k] for k in fields},
            'after':{k:source['before'][k] for k in fields},
        }, code)

    @override_settings(GRAVIQUEST_STAGING=True)
    def test_scoped_restoration_and_transfer(self):
        item = self.step(self.create({'heading':'One', 'title':'Two'}), self.author, 'publish_staging')
        url = f"{BASE}{item['id']}/"
        transfer = self.post(self.author, url, {'action':'prepare_promotion','sequence':item['sequence']})['transfer']
        source = '/api/release-center/promotion-source/'
        self.assertEqual(Client().get(source).status_code,403)
        self.assertEqual(Client().get(source, HTTP_X_COPY_TRANSFER=transfer).json()['after'], item['after'])
        new = self.restore_fields(item, ['heading'])['change']
        self.assertNotEqual(item['id'],new['id'])
        self.assertEqual(new['after'],{'heading':item['before']['heading']})
        self.assertEqual(Client().get(source, HTTP_X_COPY_TRANSFER=transfer).status_code,409)
        item = self.clients[self.author.pk].get(url).json()['change']
        self.assertEqual(item['state'],'released')
        self.restore_fields(item, ['heading','title'], code=409)
        self.assertEqual(Client().get('/api/release-center/copy/home/').json()['values']['title'],'Two')
        self.restore_fields(item, ['title'])
        history = self.clients[self.author.pk].get('/api/release-center/history/home/').json()
        self.assertEqual(len(history['publications']),3)
        self.assertEqual(self.clients[self.author.pk].get(url).json()['change']['state'],'rolled_back')

    @override_settings(GRAVIQUEST_STAGING=False, PUBLIC_BASE_URL='https://graviquest.com',
                       GQ_PUBLISH_REVIEWED_COPY=True)
    def test_restore_production_set(self):
        item = self.step(self.create({'heading':'One', 'title':'Two'}), self.author, 'publish_production')
        self.restore_fields(item, ['heading','title'], 'staging',403)
        self.restore_fields(item, ['heading','title'], 'production')
        self.assertEqual(Client().get('/api/release-center/copy/home/').json()['values'],item['before'])
