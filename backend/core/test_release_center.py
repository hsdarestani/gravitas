import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from lxml import html

from . import copy_remote
from .models import WorkspaceMembership
from .platform_runtime_v3 import ensure_platform_workspaces
from .release_models import ReleaseChange, ReleaseEvent, ReleaseRevision, VisualRehearsalPage
from .visual_registry import PAGES, document, fields_for, validate_edits, values_for


BASE = '/api/release-center/changes/'


class FakeResponse:
    def __init__(self, status, payload):
        self.status_code = status
        self.payload = payload
        self.content = json.dumps(payload).encode()

    def json(self):
        return self.payload


@override_settings(RELEASE_CENTER_ENABLED=True, GRAVIQUEST_STAGING=True,
                   GQ_PUBLISH_REVIEWED_COPY=True, PUBLIC_BASE_URL='https://staging.graviquest.com')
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
                with patch('core.copy_remote.call_production', return_value=(
                        {'ok':False,'error':'unsupported_destination'},409)):
                    self.step(published, self.manager, 'publish_production', 409)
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
            self.step(released, self.manager, 'publish_staging', 404)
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

    @override_settings(GRAVIQUEST_STAGING=True, PUBLIC_BASE_URL='https://staging.graviquest.com')
    @patch('core.copy_remote.call_production')
    def test_production_publication_requires_exact_independently_reviewed_revision(self, send):
        first = self.create()
        self.step(first, self.manager, 'publish_production', 409)
        released = self.step(self.approve(first), self.manager, 'rehearse')
        self.post(self.author, f"{BASE}{released['id']}/", {
            'action':'publish_production', 'sequence':released['sequence'], 'confirm':'production',
            'revision':released['revision'], 'before':released['before'], 'after':released['after'],
        }, 400)
        send.assert_not_called()
        send.return_value = ({'ok':True, 'change':{'id':888,'revision':1}}, 201)
        published = self.step(released, self.manager, 'publish_production')
        self.assertEqual(published['history'][-1]['evidence']['mode'], 'reviewed')
        self.step(published, self.manager, 'publish_production', 409)
        self.assertEqual(Client().get('/api/release-center/copy/home/').json()['values'], {})

    @override_settings(GRAVIQUEST_STAGING=True)
    def test_topic_context_is_scoped_to_published_topic(self):
        from .models import ContentItem
        item = ContentItem.objects.create(kind='topic', slug='qa-context', title='Original', status='published')
        page = f'topic-{item.pk}'
        client = self.clients[self.author.pk]
        url = f'/api/release-center/visual/{page}/preview/?target=published'
        self.assertContains(client.get(url), 'Original')
        self.assertEqual(values_for(page), {'heading': 'Original'})
        topic_change = self.post(self.author, BASE, {
            'kind':'visual', 'page':page, 'title':'Topic QA', 'edits':{'heading':'Updated'}}, 201)['change']
        topic_change = self.step(topic_change, self.author, 'publish_staging')
        with patch('core.copy_remote.call_production', return_value=(
                {'ok':False,'error':'unsupported_destination'},409)):
            self.step(topic_change, self.author, 'publish_production', 409)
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

    @override_settings(GRAVIQUEST_STAGING=True, PUBLIC_BASE_URL='https://staging.graviquest.com')
    @patch('core.copy_remote.call_production')
    def test_direct_production_requires_live_confirmation_and_text_only(self, send):
        draft = self.create()
        self.step(self.create({'cta_link':'/lab'}), self.author, 'publish_production', 409)
        self.post(self.author, f"{BASE}{draft['id']}/", {
            'action':'publish_production', 'sequence':draft['sequence'], 'confirm':'production',
            'revision':draft['revision'], 'before':draft['before'], 'after':draft['after'], 'live':False,
        }, 400)
        send.assert_not_called()
        send.return_value=({'ok':True,'change':{'id':88,'revision':1}},201)
        self.step(draft,self.author,'publish_production')
        self.assertEqual(Client().get('/api/release-center/copy/home/').json()['values'],{})

    @override_settings(GRAVIQUEST_STAGING=False, PUBLIC_BASE_URL='https://graviquest.com',
                       GQ_PUBLISH_REVIEWED_COPY=True)
    def test_core_admin_is_the_production_publisher_without_extra_grants(self):
        owner = get_user_model().objects.create_user('owner@example.test')
        core = ensure_platform_workspaces(owner)['core']
        delegated = get_user_model().objects.create_user('coreadmin@example.test')
        WorkspaceMembership.objects.create(workspace=core, user=delegated,
                                           role=WorkspaceMembership.Role.ADMIN)
        client = Client()
        client.force_login(delegated)
        self.assertEqual(client.get('/api/release-center/visual/').status_code, 404)
        verified = self.verified_publish(actor=delegated,
            before={'heading':values_for('home')['heading']}, after={'heading':'Admin copy'})
        with patch('core.copy_remote.verify_on_staging', return_value=verified):
            response = Client().post('/api/release-center/staging-publication/', {},
                                     content_type='application/json', HTTP_X_COPY_TRANSFER='signed')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(Client().get('/api/release-center/copy/home/').json()['values'], {'heading':'Admin copy'})
        self.assertEqual(client.post('/api/release-center/publisher-access/', {}).status_code, 404)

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
    @patch('core.copy_remote.verify_on_staging')
    def test_restore_production_set(self, verify):
        before = {k:values_for('home')[k] for k in ('heading','title')}
        after = {'heading':'One', 'title':'Two'}
        verified = self.verified_publish(before=before, after=after)
        verify.return_value = verified
        response = Client().post('/api/release-center/staging-publication/', {}, content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        item = response.json()['change']
        verify.return_value = {**verified, 'purpose':'restore', 'change':item['id'], 'revision':item['revision'],
                               'fields':sorted(after), 'confirm':'production','live':True}
        response = Client().post('/api/release-center/remote/restore/', {}, content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(Client().get('/api/release-center/copy/home/').json()['values'], before)

    def verified_publish(self, page='home', before=None, after=None, actor=None, change=901, revision=3):
        actor = actor or self.manager
        return {'ok':True, 'purpose':'publish', 'actor_username':actor.get_username(),
                'actor_email':actor.email, 'change':change, 'revision':revision,
                'page':page, 'title':'Staging copy', 'fields':sorted(after),
                'before':before, 'after':after, 'confirm':'production', 'live':True}

    @override_settings(GRAVIQUEST_STAGING=False, PUBLIC_BASE_URL='https://graviquest.com',
                       GQ_PUBLISH_REVIEWED_COPY=True)
    @patch('core.copy_remote.verify_on_staging')
    def test_verified_import_requires_separate_production_confirmation(self, verify):
        page, key = 'about', 'copy_lead_developer'
        before={key:values_for(page)[key]}
        after={key:'QA example'}
        self.post(self.author, '/api/release-center/promote/', {'transfer':'obsolete'},404)
        verify.return_value = self.verified_publish(page=page,before=before,after=after)
        verify.return_value['live']=False
        request = lambda: Client().post('/api/release-center/staging-publication/', {},content_type='application/json')
        self.assertEqual(request().status_code,400)
        self.assertEqual(Client().get('/api/release-center/copy/about/').json()['values'],{})
        verify.return_value['live']=True
        self.assertEqual(request().status_code,201)
        self.assertEqual(Client().get('/api/release-center/copy/about/').json()['values'],after)

    @override_settings(GRAVIQUEST_STAGING=False, PUBLIC_BASE_URL='https://graviquest.com',
                       GQ_PUBLISH_REVIEWED_COPY=True)
    @patch('core.copy_remote.verify_on_staging')
    def test_import_rejects_fields_missing_from_production_template(self, verify):
        page = 'about'
        key = 'copy_unsupported_production_field'
        before = {'heading':values_for(page)['heading'],key:'Old'}
        after = {'heading':'New headline',key:'New'}
        verify.return_value=self.verified_publish(page=page,before=before,after=after)
        response = Client().post('/api/release-center/staging-publication/', {},content_type='application/json')
        self.assertEqual(response.status_code,409,response.content)
        self.assertEqual(response.json(), {'ok':False,'error':'unsupported_copy_fields','fields':[key]})
        self.assertFalse(ReleaseChange.objects.filter(page=page).exists())
        self.assertEqual(Client().get('/api/release-center/copy/about/').json()['values'],{})

    @override_settings(GRAVIQUEST_STAGING=False, PUBLIC_BASE_URL='https://graviquest.com',
                       GQ_PUBLISH_REVIEWED_COPY=True)
    @patch('core.copy_remote.requests.get')
    def test_staging_publication_endpoint_applies_verified_copy_and_is_idempotent(self, fetch):
        before = {'heading': values_for('home')['heading']}
        after = {'heading': 'Published from staging'}
        fetch.return_value = FakeResponse(200, self.verified_publish(before=before, after=after))
        url = '/api/release-center/staging-publication/'
        client = Client()
        response = client.post(url, data='{}', content_type='application/json',
                               HTTP_X_COPY_TRANSFER='signed-staging-reference')
        self.assertEqual(response.status_code, 201, response.content)
        change = response.json()['change']
        self.assertEqual(change['state'], 'released')
        self.assertEqual(change['promotion']['change'], 901)
        self.assertEqual(Client().get('/api/release-center/copy/home/').json()['values']['heading'],
                         'Published from staging')
        event = ReleaseEvent.objects.get(change_id=change['id'], action='published_production')
        self.assertEqual(event.actor_id, self.manager.pk)
        self.assertEqual(event.evidence['method'], 'staging_publication')
        self.assertTrue(event.evidence['verified'])
        again = client.post(url, data='{}', content_type='application/json',
                            HTTP_X_COPY_TRANSFER='signed-staging-reference')
        self.assertEqual(again.status_code, 200, again.content)
        self.assertTrue(again.json()['already_published'])
        self.assertEqual(ReleaseEvent.objects.filter(
            action='published_production', evidence__staging_change=901).count(), 1)

    @override_settings(GRAVIQUEST_STAGING=False, PUBLIC_BASE_URL='https://graviquest.com',
                       GQ_PUBLISH_REVIEWED_COPY=True)
    @patch('core.copy_remote.requests.get')
    def test_staging_publication_endpoint_accepts_direct_mode_without_promotion_metadata(self, fetch):
        before = {'heading': values_for('home')['heading']}
        after = {'heading': 'Direct production heading'}
        verified = self.verified_publish(before=before, after=after, change=902)
        verified.update(mode='direct', title='Direct homepage improvement')
        fetch.return_value = FakeResponse(200, verified)
        url = '/api/release-center/staging-publication/'
        response = Client().post(url, data='{}', content_type='application/json',
                                 HTTP_X_COPY_TRANSFER='signed-staging-reference')
        self.assertEqual(response.status_code, 201, response.content)
        change = response.json()['change']
        self.assertEqual(change['title'], 'Direct homepage improvement')
        self.assertNotIn('promotion', change)
        event = ReleaseEvent.objects.get(change_id=change['id'], action='published_production')
        self.assertEqual(event.evidence['mode'], 'direct')
        again = Client().post(url, data='{}', content_type='application/json',
                              HTTP_X_COPY_TRANSFER='signed-staging-reference')
        self.assertEqual(again.status_code, 200, again.content)
        self.assertTrue(again.json()['already_published'])
        self.assertEqual(ReleaseEvent.objects.filter(
            action='published_production', evidence__staging_change=902).count(), 1)

    @override_settings(GRAVIQUEST_STAGING=False, PUBLIC_BASE_URL='https://graviquest.com',
                       GQ_PUBLISH_REVIEWED_COPY=True)
    @patch('core.copy_remote.requests.get')
    def test_staging_publication_requires_production_admin_and_supported_fields(self, fetch):
        page, key = 'about', 'copy_unsupported_production_field'
        before, after = {'heading': values_for('home')['heading']}, {'heading': 'Remote'}
        fetch.return_value = FakeResponse(
            200, self.verified_publish(before=before, after=after, actor=self.member))
        url = '/api/release-center/staging-publication/'
        response = Client().post(url, data='{}', content_type='application/json',
                                 HTTP_X_COPY_TRANSFER='signed-staging-reference')
        self.assertEqual(response.status_code, 403, response.content)
        fetch.return_value = FakeResponse(
            200, self.verified_publish(page=page, before={key:'Old'}, after={key:'New'}))
        response = Client().post(url, data='{}', content_type='application/json',
                                 HTTP_X_COPY_TRANSFER='signed-staging-reference')
        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(response.json()['error'], 'unsupported_copy_fields')
        self.assertEqual(response.json()['fields'], [key])
        fetch.return_value = FakeResponse(
            200, self.verified_publish(page='support', before={'heading_accent':'Old'},
                                       after={'heading_accent':'New'}))
        # Simulate the independently deployed production registry lacking Support.
        with patch('core.release_center_api.registered', return_value=False):
            response = Client().post(url, data='{}', content_type='application/json',
                                     HTTP_X_COPY_TRANSFER='signed-staging-reference')
        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(response.json()['error'], 'unsupported_destination')

    @override_settings(GRAVIQUEST_STAGING=False, PUBLIC_BASE_URL='https://graviquest.com',
                       GQ_PUBLISH_REVIEWED_COPY=True)
    @patch('core.copy_remote.requests.get')
    def test_staging_publication_detects_production_conflicts(self, fetch):
        before = {'heading': values_for('home')['heading']}
        after = {'heading': 'Remote heading'}
        VisualRehearsalPage.objects.create(page='site:home', values={'heading':'Changed elsewhere'})
        fetch.return_value = FakeResponse(200, self.verified_publish(before=before, after=after))
        response = Client().post('/api/release-center/staging-publication/', data='{}',
                                 content_type='application/json', HTTP_X_COPY_TRANSFER='signed-reference')
        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(response.json()['error'], 'production_conflict')
        self.assertEqual(response.json()['conflicts'], {'heading':'Changed elsewhere'})
        self.assertEqual(VisualRehearsalPage.objects.get(page='site:home').values['heading'],
                         'Changed elsewhere')

    @patch('core.copy_remote.call_production')
    def test_staging_publish_action_publishes_production_with_signed_reference(self, send):
        with self.settings(GRAVIQUEST_STAGING=True, PUBLIC_BASE_URL='https://staging.graviquest.com'):
            item = self.step(self.create(), self.author, 'publish_staging')
            send.return_value = ({'ok':True, 'change':{'id':777, 'revision':1, 'page':'home'}}, 201)
            result = self.post(self.author, f"{BASE}{item['id']}/", {
                'action':'publish_production', 'sequence':item['sequence'], 'confirm':'production',
                'revision':item['revision'], 'before':item['before'], 'after':item['after'], 'live':True})
            path, token = send.call_args.args
            self.assertEqual(path, '/api/release-center/staging-publication/')
            claims = copy_remote.load_transfer(token)
            self.assertEqual(claims['purpose'], 'publish')
            self.assertEqual(claims['mode'], 'staged')
            self.assertEqual(claims['actor'], self.author.pk)
            self.assertEqual(claims['fields'], sorted(item['after']))
            event = next(h for h in result['change']['history'] if h['action'] == 'published_production')
            self.assertEqual(event['evidence']['mode'], 'staged')
            self.assertEqual(event['evidence']['production_change'], 777)
            self.assertEqual(Client().get('/api/release-center/copy/home/').json()['values']['heading'],
                             item['after']['heading'])

    @patch('core.copy_remote.call_production')
    def test_staging_publish_relays_production_conflict_without_local_publication(self, send):
        with self.settings(GRAVIQUEST_STAGING=True, PUBLIC_BASE_URL='https://staging.graviquest.com'):
            item = self.step(self.create(), self.author, 'publish_staging')
            send.return_value = ({'ok':False, 'error':'production_conflict',
                                  'conflicts':{'heading':'Live'}, 'proposed':item['after'],
                                  'page':'home'}, 409)
            response = self.clients[self.author.pk].post(f"{BASE}{item['id']}/", {
                'action':'publish_production', 'sequence':item['sequence'], 'confirm':'production',
                'revision':item['revision'], 'before':item['before'], 'after':item['after'], 'live':True},
                content_type='application/json')
            self.assertEqual(response.status_code, 409, response.content)
            self.assertEqual(response.json()['conflicts'], {'heading':'Live'})
            item = self.clients[self.author.pk].get(f"{BASE}{item['id']}/").json()['change']
            self.assertFalse(any(e['action'] == 'published_production' for e in item['history']))

    @patch('core.copy_remote.call_production')
    def test_staging_direct_draft_publishes_to_production_without_staging_publication(self, send):
        with self.settings(GRAVIQUEST_STAGING=True, PUBLIC_BASE_URL='https://staging.graviquest.com'):
            item = self.create({'heading':'Direct from staging'})
            self.assertEqual(item['state'], 'draft')
            payload = {
                'action':'publish_production', 'sequence':item['sequence'], 'confirm':'production',
                'revision':item['revision'], 'before':item['before'], 'after':item['after'], 'live':True}
            self.post(self.manager, f"{BASE}{item['id']}/", payload, 409)
            send.assert_not_called()
            send.return_value = ({'ok':True, 'change':{'id':888, 'revision':1, 'page':'home'}}, 201)
            result = self.post(self.author, f"{BASE}{item['id']}/", payload)
            path, token = send.call_args.args
            self.assertEqual(path, '/api/release-center/staging-publication/')
            claims = copy_remote.load_transfer(token)
            self.assertEqual(claims['mode'], 'direct')
            self.assertEqual(claims['fields'], ['heading'])
            events = [h for h in result['change']['history'] if h['action'] == 'published_production']
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]['evidence']['mode'], 'direct')
            self.assertEqual(events[0]['evidence']['production_change'], 888)
            self.assertEqual(result['change']['state'], 'draft')
            self.assertFalse(any(h['action'] == 'published_staging' for h in result['change']['history']))
            self.assertEqual(Client().get('/api/release-center/copy/home/').json()['values'], {})
            fresh = self.clients[self.author.pk].get(f"{BASE}{item['id']}/").json()['change']
            self.assertEqual(fresh['state'], 'draft')
            self.assertTrue(any(p['action'] == 'published_production' for p in fresh['publications']))
            self.post(self.author, f"{BASE}{item['id']}/", payload, 409)
            self.assertEqual(send.call_count, 1)

    def test_production_transfer_resolves_only_active_staging_admin_and_current_revision(self):
        with self.settings(GRAVIQUEST_STAGING=True, PUBLIC_BASE_URL='https://staging.graviquest.com'):
            item = self.step(self.create(), self.author, 'publish_staging')
            claims = {'purpose':'publish', 'actor':self.author.pk, 'change':item['id'],
                      'revision':item['revision'], 'page':'home', 'title':item['title'],
                      'fields':sorted(item['after']), 'confirm':'production', 'live':True}
            response = Client().get('/api/release-center/production-transfer/',
                                    HTTP_X_COPY_TRANSFER=copy_remote.sign_transfer(claims))
            self.assertEqual(response.status_code, 200, response.content)
            data = response.json()
            self.assertEqual(data['actor_username'], self.author.get_username())
            self.assertEqual(data['mode'], 'staged')
            self.assertEqual(data['after'], item['after'])
            claims['actor'] = self.member.pk
            response = Client().get('/api/release-center/production-transfer/',
                                    HTTP_X_COPY_TRANSFER=copy_remote.sign_transfer(claims))
            self.assertEqual(response.status_code, 403, response.content)
            second = self.step(self.create({'heading':'Second'}), self.author, 'publish_staging')
            self.assertEqual(second['state'], 'released')
            claims['actor'] = self.author.pk
            response = Client().get('/api/release-center/production-transfer/',
                                    HTTP_X_COPY_TRANSFER=copy_remote.sign_transfer(claims))
            self.assertEqual(response.status_code, 409, response.content)
            self.assertEqual(response.json()['error'], 'superseded_publication')

    def test_production_transfer_accepts_direct_and_reviewed_modes_but_not_other_authors_drafts(self):
        with self.settings(GRAVIQUEST_STAGING=True, PUBLIC_BASE_URL='https://staging.graviquest.com'):
            item = self.create({'heading':'Direct transfer'})
            claims = {'purpose':'publish', 'actor':self.author.pk, 'change':item['id'],
                      'revision':item['revision'], 'page':'home', 'title':item['title'],
                      'fields':sorted(item['after']), 'confirm':'production', 'live':True}
            response = Client().get('/api/release-center/production-transfer/',
                                    HTTP_X_COPY_TRANSFER=copy_remote.sign_transfer(claims))
            self.assertEqual(response.status_code, 200, response.content)
            self.assertEqual(response.json()['mode'], 'direct')
            self.assertEqual(response.json()['after'], item['after'])
            claims['actor'] = self.manager.pk
            response = Client().get('/api/release-center/production-transfer/',
                                    HTTP_X_COPY_TRANSFER=copy_remote.sign_transfer(claims))
            self.assertEqual(response.status_code, 409, response.content)
            self.assertEqual(response.json()['error'], 'review_required')
            approved = self.approve(self.create({'heading':'Reviewed transfer'}))
            claims.update(actor=self.manager.pk, change=approved['id'], revision=approved['revision'],
                          title=approved['title'], fields=sorted(approved['after']))
            response = Client().get('/api/release-center/production-transfer/',
                                    HTTP_X_COPY_TRANSFER=copy_remote.sign_transfer(claims))
            self.assertEqual(response.status_code, 200, response.content)
            self.assertEqual(response.json()['mode'], 'reviewed')

    @override_settings(GRAVIQUEST_STAGING=False, PUBLIC_BASE_URL='https://graviquest.com',
                       GQ_PUBLISH_REVIEWED_COPY=True)
    @patch('core.copy_remote.requests.get')
    def test_remote_restoration_restores_selected_production_fields(self, fetch):
        page = 'home'
        before = {'heading': values_for(page)['heading'], 'copy_overview': values_for(page)['copy_overview']}
        after = {'heading':'Remote heading', 'copy_overview':'Remote overview'}
        fetch.return_value = FakeResponse(200, self.verified_publish(before=before, after=after))
        published = Client().post('/api/release-center/staging-publication/', data='{}',
                                  content_type='application/json', HTTP_X_COPY_TRANSFER='reference')
        self.assertEqual(published.status_code, 201, published.content)
        change = published.json()['change']
        restore = {'ok':True, 'purpose':'restore', 'actor_username':self.manager.get_username(),
                   'actor_email':self.manager.email, 'page':page, 'change':change['id'],
                   'revision':change['revision'], 'fields':['heading'],
                   'confirm':'production', 'live':True}
        fetch.return_value = FakeResponse(200, restore)
        response = Client().post('/api/release-center/remote/restore/', data='{}',
                                 content_type='application/json', HTTP_X_COPY_TRANSFER='reference')
        self.assertEqual(response.status_code, 201, response.content)
        values = Client().get('/api/release-center/copy/home/').json()['values']
        self.assertEqual(values['heading'], before['heading'])
        self.assertEqual(values['copy_overview'], 'Remote overview')
        self.assertTrue(ReleaseEvent.objects.filter(
            action='copy_restored', evidence__fields=['heading']).exists())

    @patch('core.copy_remote.call_production')
    def test_staging_history_and_restoration_proxy_use_signed_references(self, send):
        with self.settings(GRAVIQUEST_STAGING=True, PUBLIC_BASE_URL='https://staging.graviquest.com'):
            send.return_value = ({'ok':True, 'publications':[]}, 200)
            response = self.clients[self.author.pk].get('/api/release-center/production-history/home/')
            self.assertEqual(response.status_code, 200, response.content)
            path, token = send.call_args.args
            self.assertEqual(path, '/api/release-center/remote/history/home/')
            self.assertEqual(copy_remote.load_transfer(token)['purpose'], 'history')
            send.return_value = ({'ok':True, 'change':4, 'revision':2, 'page':'home',
                                  'before':{}, 'after':{}}, 200)
            response = self.clients[self.author.pk].get(
                '/api/release-center/production-history/home/4/2/')
            self.assertEqual(response.status_code, 200, response.content)
            path, token = send.call_args.args
            self.assertEqual(path, '/api/release-center/remote/history/home/4/2/')
            self.assertEqual(copy_remote.load_transfer(token)['purpose'], 'detail')
            send.return_value = ({'ok':True, 'change':{'id':8, 'revision':1}}, 201)
            response = self.clients[self.author.pk].post(
                '/api/release-center/production-restore/', {
                    'page':'home', 'change':4, 'revision':2, 'fields':['heading'],
                    'confirm':'production', 'live':True}, content_type='application/json')
            self.assertEqual(response.status_code, 201, response.content)
            path, token = send.call_args.args
            self.assertEqual(path, '/api/release-center/remote/restore/')
            self.assertEqual(copy_remote.load_transfer(token)['fields'], ['heading'])
            self.assertEqual(self.members.get('/api/release-center/production-history/home/').status_code, 403)

    @patch('core.copy_remote.call_production')
    def test_staging_flow_publishes_and_restores_real_production_records(self, send):
        def route(path, token, method='POST'):
            claims = copy_remote.load_transfer(token)
            actor = get_user_model().objects.get(pk=claims['actor'])
            if claims['purpose'] == 'publish':
                source = ReleaseChange.objects.get(pk=claims['change'])
                revision = source.revisions.get(number=claims['revision']).payload
                fields = claims['fields']
                verified = {
                    'ok':True, 'purpose':'publish', 'actor_username':actor.get_username(),
                    'actor_email':actor.email, 'change':source.pk, 'revision':claims['revision'],
                    'page':source.page, 'title':revision['title'], 'fields':fields,
                    'before':{key:revision['before'][key] for key in fields},
                    'after':{key:revision['after'][key] for key in fields},
                    'confirm':'production', 'live':True,
                }
                row, _ = VisualRehearsalPage.objects.get_or_create(page='site:' + source.page)
                row.values = {**row.values, **verified['before']}
                row.save()
            else:
                verified = {'ok':True, 'purpose':claims['purpose'],
                            'actor_username':actor.get_username(), 'actor_email':actor.email, **claims}
            production = self.settings(
                GRAVIQUEST_STAGING=False, PUBLIC_BASE_URL='https://graviquest.com',
                GQ_PUBLISH_REVIEWED_COPY=True)
            with production, patch('core.copy_remote.verify_on_staging', return_value=verified):
                client = Client()
                if method == 'GET':
                    response = client.get(path, HTTP_X_COPY_TRANSFER=token)
                else:
                    response = client.post(
                        path, data='{}', content_type='application/json', HTTP_X_COPY_TRANSFER=token)
            return response.json(), response.status_code

        with self.settings(GRAVIQUEST_STAGING=True, PUBLIC_BASE_URL='https://staging.graviquest.com'):
            send.side_effect = route
            item = self.step(self.create(), self.author, 'publish_staging')
            published = self.post(self.author, f"{BASE}{item['id']}/", {
                'action':'publish_production', 'sequence':item['sequence'], 'confirm':'production',
                'revision':item['revision'], 'before':item['before'], 'after':item['after'], 'live':True})
            self.assertTrue(any(h['action'] == 'published_production' for h in published['change']['history']))
            ReleaseEvent.objects.filter(change_id=item['id'], action='published_production').delete()
            with self.settings(GRAVIQUEST_STAGING=False, PUBLIC_BASE_URL='https://graviquest.com',
                               GQ_PUBLISH_REVIEWED_COPY=True):
                values = Client().get('/api/release-center/copy/home/').json()['values']
                self.assertEqual(values['heading'], item['after']['heading'])
            history = self.clients[self.author.pk].get('/api/release-center/production-history/home/')
            self.assertEqual(history.status_code, 200, history.content)
            entries = [entry for entry in history.json()['publications']
                       if entry['title'].startswith('Staging #')]
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]['title'], f"Staging #{item['id']} · {item['title']}")
            detail = self.clients[self.author.pk].get(
                f"/api/release-center/production-history/home/{entries[0]['change']}/{entries[0]['revision']}/")
            self.assertEqual(detail.status_code, 200, detail.content)
            self.assertEqual(detail.json()['after'], item['after'])
            restored = self.clients[self.author.pk].post(
                '/api/release-center/production-restore/', {
                    'page':'home', 'change':entries[0]['change'], 'revision':entries[0]['revision'],
                    'fields':['heading'], 'confirm':'production', 'live':True},
                content_type='application/json')
            self.assertEqual(restored.status_code, 201, restored.content)
            with self.settings(GRAVIQUEST_STAGING=False, PUBLIC_BASE_URL='https://graviquest.com',
                               GQ_PUBLISH_REVIEWED_COPY=True):
                values = Client().get('/api/release-center/copy/home/').json()['values']
                self.assertEqual(values['heading'], item['before']['heading'])

    @patch('core.copy_remote.call_production')
    def test_staging_direct_draft_flow_publishes_and_restores_real_production_records(self, send):
        def route(path, token, method='POST'):
            claims = copy_remote.load_transfer(token)
            actor = get_user_model().objects.get(pk=claims['actor'])
            if claims['purpose'] == 'publish':
                source = ReleaseChange.objects.get(pk=claims['change'])
                revision = source.revisions.get(number=claims['revision']).payload
                fields = claims['fields']
                verified = {
                    'ok':True, 'purpose':'publish', 'actor_username':actor.get_username(),
                    'actor_email':actor.email, 'change':source.pk, 'revision':claims['revision'],
                    'page':source.page, 'title':revision['title'], 'fields':fields,
                    'before':{key:revision['before'][key] for key in fields},
                    'after':{key:revision['after'][key] for key in fields},
                    'confirm':'production', 'live':True, 'mode':claims.get('mode', 'staged'),
                }
                row, _ = VisualRehearsalPage.objects.get_or_create(page='site:' + source.page)
                row.values = {**row.values, **verified['before']}
                row.save()
            else:
                verified = {'ok':True, 'purpose':claims['purpose'],
                            'actor_username':actor.get_username(), 'actor_email':actor.email, **claims}
            production = self.settings(
                GRAVIQUEST_STAGING=False, PUBLIC_BASE_URL='https://graviquest.com',
                GQ_PUBLISH_REVIEWED_COPY=True)
            with production, patch('core.copy_remote.verify_on_staging', return_value=verified):
                client = Client()
                if method == 'GET':
                    response = client.get(path, HTTP_X_COPY_TRANSFER=token)
                else:
                    response = client.post(
                        path, data='{}', content_type='application/json', HTTP_X_COPY_TRANSFER=token)
            return response.json(), response.status_code

        with self.settings(GRAVIQUEST_STAGING=True, PUBLIC_BASE_URL='https://staging.graviquest.com'):
            send.side_effect = route
            item = self.create({'heading':'Direct production headline'})
            self.assertEqual(item['state'], 'draft')
            published = self.post(self.author, f"{BASE}{item['id']}/", {
                'action':'publish_production', 'sequence':item['sequence'], 'confirm':'production',
                'revision':item['revision'], 'before':item['before'], 'after':item['after'], 'live':True})
            self.assertEqual(published['change']['state'], 'draft')
            self.assertTrue(any(h['action'] == 'published_production' for h in published['change']['history']))
            self.assertFalse(any(h['action'] == 'published_staging' for h in published['change']['history']))
            ReleaseEvent.objects.filter(
                change_id=item['id'], action='published_production').delete()
            with self.settings(GRAVIQUEST_STAGING=False, PUBLIC_BASE_URL='https://graviquest.com',
                               GQ_PUBLISH_REVIEWED_COPY=True):
                values = Client().get('/api/release-center/copy/home/').json()['values']
                self.assertEqual(values['heading'], 'Direct production headline')
            history = self.clients[self.author.pk].get('/api/release-center/production-history/home/')
            self.assertEqual(history.status_code, 200, history.content)
            entries = [entry for entry in history.json()['publications']
                       if entry['title'] == item['title'] and entry['change'] != item['id']]
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]['method'], 'staging_publication')
            detail = self.clients[self.author.pk].get(
                f"/api/release-center/production-history/home/{entries[0]['change']}/{entries[0]['revision']}/")
            self.assertEqual(detail.status_code, 200, detail.content)
            self.assertEqual(detail.json()['after'], item['after'])
            restored = self.clients[self.author.pk].post(
                '/api/release-center/production-restore/', {
                    'page':'home', 'change':entries[0]['change'], 'revision':entries[0]['revision'],
                    'fields':['heading'], 'confirm':'production', 'live':True},
                content_type='application/json')
            self.assertEqual(restored.status_code, 201, restored.content)
            with self.settings(GRAVIQUEST_STAGING=False, PUBLIC_BASE_URL='https://graviquest.com',
                               GQ_PUBLISH_REVIEWED_COPY=True):
                values = Client().get('/api/release-center/copy/home/').json()['values']
                self.assertEqual(values['heading'], item['before']['heading'])

    @override_settings(GRAVIQUEST_STAGING=True, PUBLIC_BASE_URL='https://staging.graviquest.com')
    def test_new_draft_from_published_copy_is_editable_without_overwriting_history(self):
        first = self.step(self.create(), self.author, 'publish_staging')
        original = ReleaseRevision.objects.get(change_id=first['id'], number=1).payload
        client = self.clients[self.author.pk]
        draft_payload = {
            'kind':'visual', 'page':'home','title':'Second correction',
            'edits':{'heading':'Second headline'}, 'staging_before':first['after'],
            'production_before':{'heading':'Different production headline'},
            'draft_request':'9ed7d9e3-7d13-49b2-8d85-407ee762d5c6',
        }
        second = self.post(self.author,BASE,draft_payload,201)['change']
        retry = self.post(self.author,BASE,draft_payload,200)['change']
        self.assertEqual(second['id'],retry['id'])
        self.assertNotEqual(second['id'],first['id'])
        self.assertEqual(second['before'],first['after'])
        self.assertEqual(second['production_before'],draft_payload['production_before'])
        response = client.patch(f"{BASE}{first['id']}/", {**draft_payload,'sequence':first['sequence']},
                                content_type='application/json')
        self.assertEqual(response.status_code,409)
        self.assertEqual(ReleaseRevision.objects.get(change_id=first['id'],number=1).payload,original)
        response = client.patch(f"{BASE}{second['id']}/", {**draft_payload,'sequence':second['sequence'],
                                'edits':{'heading':'Third headline'},
                                'production_before':{'heading':'Newer production text'}},content_type='application/json')
        self.assertEqual(response.status_code,200,response.content)
        third=response.json()['change']
        self.assertEqual(third['production_before'],second['production_before'])
        self.assertEqual(third['after'],{'heading':'Third headline'})
        self.assertEqual(Client().get('/api/release-center/copy/home/').json()['values'],first['after'])
        with patch('core.copy_remote.call_production',return_value=({'ok':True,'change':{'id':900,'revision':1}},201)):
            production=self.post(self.author,f"{BASE}{third['id']}/",{
                'action':'publish_production','sequence':third['sequence'],'confirm':'production','live':True,
                'revision':third['revision'],'before':third['production_before'],'after':third['after']},200)['change']
        self.assertTrue(production['publications'])
        response=client.patch(f"{BASE}{third['id']}/", {**draft_payload,'sequence':production['sequence']},
                              content_type='application/json')
        self.assertEqual(response.status_code,409)
        self.assertEqual(Client().get('/api/release-center/copy/home/').json()['values'],first['after'])

    @override_settings(GRAVIQUEST_STAGING=True, PUBLIC_BASE_URL='https://staging.graviquest.com')
    @patch('core.copy_remote.call_production')
    def test_compatibility_proxy_distinguishes_unsupported_and_unavailable(self, send):
        client=self.clients[self.author.pk]
        route='/api/release-center/compatibility/home/'
        send.return_value=({'ok':True,'page':'home','fields':['heading'],'values':{'heading':'Production'}},200)
        self.assertEqual(client.get(route).json()['fields'],['heading'])
        claims=copy_remote.load_transfer(send.call_args.args[1])
        self.assertEqual(claims['purpose'],'compatibility')
        self.assertEqual(claims['page'],'home')
        send.return_value=({'ok':False,'error':'unsupported_destination'},409)
        self.assertEqual(client.get(route).json()['error'],'unsupported_destination')
        send.side_effect=copy_remote.TransferError('production_unavailable')
        self.assertEqual(client.get(route).status_code,502)
        self.assertEqual(client.get(route).json()['error'],'production_unavailable')
        self.assertEqual(self.members.get(route).status_code,403)
        self.assertEqual(client.get('/api/release-center/visual/').status_code,200)

    @override_settings(GRAVIQUEST_STAGING=False, PUBLIC_BASE_URL='https://graviquest.com',
                       GQ_PUBLISH_REVIEWED_COPY=True)
    @patch('core.copy_remote.verify_on_staging')
    def test_production_receiver_discovers_actual_registry_and_blocks_editor(self, verify):
        client=self.clients[self.author.pk]
        for endpoint in ('visual/','visual/home/preview/','access/','history/home/',
                         'production-history/home/','compatibility/home/'):
            self.assertEqual(client.get('/api/release-center/'+endpoint).status_code,404,endpoint)
        self.assertEqual(client.post(BASE,{'kind':'visual','page':'home'},content_type='application/json').status_code,404)
        identity={'purpose':'compatibility','actor_username':self.author.username,'actor_email':self.author.email}
        verify.return_value={**identity,'page':'home'}
        route='/api/release-center/remote/compatibility/home/'
        response=Client().get(route,HTTP_X_COPY_TRANSFER='signed')
        self.assertEqual(response.status_code,200,response.content)
        self.assertEqual(set(response.json()['fields']),set(fields_for('home')))
        self.assertEqual(Client().get('/api/release-center/copy/home/').status_code,200)
        verify.return_value={**identity,'page':'future-page'}
        self.assertEqual(Client().get('/api/release-center/remote/compatibility/future-page/').status_code,409)
        verify.return_value={**identity,'page':'home'}
        with patch('core.release_center_api.values_for',side_effect=OSError):
            self.assertEqual(Client().get(route).status_code,503)
        self.assertEqual(Client().get(route,HTTP_X_COPY_TRANSFER='signed').status_code,200)

    @override_settings(GRAVIQUEST_STAGING=False, PUBLIC_BASE_URL='https://graviquest.com',
                       GQ_PUBLISH_REVIEWED_COPY=True)
    def test_production_restricts_visual_changes_not_other_release_records(self):
        item=self.post(self.author,BASE,{'kind':'development','title':'Existing administration'},201)['change']
        response=self.clients[self.author.pk].get(BASE).json()
        self.assertEqual([x['id'] for x in response['changes']],[item['id']])
        self.assertEqual(self.clients[self.author.pk].get(f"{BASE}{item['id']}/").status_code,200)
