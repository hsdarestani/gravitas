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

    def verified_publish(self, page='home', before=None, after=None, actor=None, change=901, revision=3):
        actor = actor or self.manager
        return {'ok':True, 'purpose':'publish', 'actor_username':actor.get_username(),
                'actor_email':actor.email, 'change':change, 'revision':revision,
                'page':page, 'title':'Staging copy', 'fields':sorted(after),
                'before':before, 'after':after, 'confirm':'production', 'live':True}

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
