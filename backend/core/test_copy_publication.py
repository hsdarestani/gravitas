from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from lxml import html

from .models import WorkspaceMembership
from .platform_runtime_v3 import ensure_platform_workspaces
from .release_models import ReleaseChange, ReleaseEvent, ReleaseRevision
from .visual_registry import PAGES, document, fields_for, validate_edits, values_for


BASE = '/api/release-center/changes/'


@override_settings(RELEASE_CENTER_ENABLED=True, GRAVIQUEST_STAGING=False,
                   GQ_PUBLISH_REVIEWED_COPY=True, PUBLIC_BASE_URL='https://graviquest.com')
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

    def test_every_registry_entry_matches_exactly_one_source_element(self):
        for page in PAGES:
            self.assertEqual(set(values_for(page)), set(fields_for(page)))

    def test_core_admin_is_the_production_publisher_without_extra_grants(self):
        owner = get_user_model().objects.create_user('owner@example.test')
        core = ensure_platform_workspaces(owner)['core']
        delegated = get_user_model().objects.create_user('coreadmin@example.test')
        WorkspaceMembership.objects.create(workspace=core, user=delegated,
                                           role=WorkspaceMembership.Role.ADMIN)
        client = Client()
        client.force_login(delegated)
        catalog = client.get('/api/release-center/visual/').json()
        self.assertTrue(catalog['production_admin'])
        self.assertFalse(catalog['staging_admin'])
        self.assertNotIn('access_target', catalog)
        response = self.clients[self.author.pk].post(
            '/api/release-center/publisher-access/', {'username':'ordinary@example.test', 'action':'grant'},
            content_type='application/json')
        self.assertEqual(response.status_code, 404)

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
            self.step(released, self.manager, 'publish_production', 404)
        with self.settings(GQ_PUBLISH_REVIEWED_COPY=False):
            self.step(released, self.manager, 'publish_production', 404)
        published = self.step(released, self.manager, 'publish_production')
        self.assertEqual(Client().get(public).json()['values'], {'heading': 'A changed hero'})
        self.step(published, self.manager, 'publish_production', 409)
        restoration = self.step(published, self.author, 'restore', 201)
        reverted = self.step(self.approve(restoration), self.manager, 'rehearse')
        self.step(reverted, self.manager, 'publish_production')
        self.assertEqual(Client().get(public).json()['values']['heading'], values_for('home')['heading'])

    def restore_fields(self, source, fields, target='staging', code=201):
        return self.post(self.author, f"{BASE}{source['id']}/", {
            'action':'restore_publication', 'sequence':source['sequence'], 'revision':source['revision'],
            'fields':fields, 'confirm':target, 'live':target=='production',
            'before':{k:source['after'][k] for k in fields},
            'after':{k:source['before'][k] for k in fields},
        }, code)

    def test_restore_production_set(self):
        item = self.step(self.create({'heading':'One', 'title':'Two'}), self.author, 'publish_production')
        self.restore_fields(item, ['heading','title'], 'staging',403)
        self.restore_fields(item, ['heading','title'], 'production')
        self.assertEqual(Client().get('/api/release-center/copy/home/').json()['values'],item['before'])

    def test_direct_and_scoped_restore(self):
        item = self.create({'heading':'One', 'title':'Two'})
        url = f"{BASE}{item['id']}/"
        self.post(self.author, url, {'action':'publish_production','sequence':item['sequence']},400)
        self.step(item, self.manager, 'publish_production',409)
        self.assertEqual(self.members.get(BASE).status_code,403)
        self.assertEqual(Client().get('/api/release-center/copy/home/').json()['values'],{})
        published = self.step(item,self.author,'publish_production')
        self.restore_fields(published,['heading'],'production')
        fresh = self.clients[self.author.pk].get(url).json()['change']
        self.restore_fields(fresh,['heading','title'],'production',409)
        self.assertEqual(Client().get('/api/release-center/copy/home/').json()['values']['title'],'Two')
        self.restore_fields(fresh,['title'],'production')
        self.assertEqual(Client().get('/api/release-center/copy/home/').json()['values'],item['before'])

    @patch('requests.get')
    def test_verified_import_requires_separate_production_confirmation(self, fetch):
        page = 'about'
        key = 'copy_lead_developer'
        before = {key:values_for(page)[key]}
        response = fetch.return_value
        response.status_code = 200
        response.content = b'{}'
        response.json.return_value = dict(ok=True, page=page, before=before, after={key:'QA example'},
                                          change=101, revision=3)
        data = {'transfer':'test-transfer-reference'}
        route = '/api/release-center/promote/'
        self.post(self.author, route, {},400)
        self.assertEqual(self.members.post(route,data,content_type='application/json').status_code,403)
        fetch.assert_not_called()
        item = self.post(self.author,route,data,201)['change']
        self.assertEqual(item['promotion'],{'change':101,'revision':3})
        self.assertEqual(Client().get('/api/release-center/copy/about/').json()['values'],{})
        self.step(item,self.author,'publish_production')
        self.assertEqual(Client().get('/api/release-center/copy/about/').json()['values'],{key:'QA example'})
        self.post(self.author,route,data,409)

    @patch('requests.get')
    def test_import_rejects_fields_missing_from_production_template(self, fetch):
        page = 'about'
        key = 'copy_unsupported_production_field'
        response = fetch.return_value
        response.status_code = 200
        response.content = b'{}'
        response.json.return_value = dict(ok=True, page=page, before={key:'Old'},
                                          after={key:'New'}, change=102, revision=4)
        response = self.clients[self.author.pk].post(
            '/api/release-center/promote/', {'transfer':'test-transfer-reference'},
            content_type='application/json')
        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(response.json(), {'ok':False, 'error':'unsupported_copy_fields', 'fields':[key]})
        self.assertEqual(ReleaseChange.objects.filter(page=page).count(), 0)
