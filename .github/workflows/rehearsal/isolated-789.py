"""PR 789: exact candidate's production-style, disposable, network-isolated QA.
Executed inside an internal Docker network; never imports live data or credentials.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.parse import urlsplit

from lxml import html
from PIL import Image, ImageDraw
import requests

ROOT = Path('/candidate')
WORK = Path('/tmp/gq-rehearsal')
MEDIA = WORK / 'media'
OUT = Path('/evidence')
ORIGIN = 'https://graviquest.com'
TRANSPORT = 'https://127.0.0.1:18443'
REVISION = os.environ['CANDIDATE_SHA']
TREE = os.environ['CANDIDATE_TREE']
UA = 'TelegramBot (like TwitterBot)'
TOPIC = '/topic-is-ai-reliable-in-research'
assert re.fullmatch(r'[0-9a-f]{40}', REVISION)
assert re.fullmatch(r'[0-9a-f]{40}', TREE)
assert os.environ['DJANGO_DB_HOST'] == 'qa-db'
assert os.environ['DJANGO_DB_NAME'] == 'isolated_qa'
assert os.environ['PUBLIC_BASE_URL'] == ORIGIN

def run(*args, **kw):
    return subprocess.run(args, check=True, **kw)

def digest(data):
    return hashlib.sha256(data).hexdigest()

def fixture(char, fmt, size, color):
    suffix = {'JPEG': 'jpg', 'WEBP': 'webp', 'PNG': 'png'}[fmt]
    filename = char * 32 + '.' + suffix
    path = MEDIA / filename
    img = Image.new('RGB', size, color)
    draw = ImageDraw.Draw(img)
    draw.rectangle((0, 0, size[0] // 3, size[1] // 4), fill=(240, 240, 240))
    img.save(path, format=fmt)
    return '/api/content/media/' + filename + '/'

def main():
    WORK.mkdir()
    MEDIA.mkdir()
    (WORK / 'lms').mkdir()
    # Candidate settings, migrations, Gunicorn, URLconf, and site files are
    # untouched. Only the local DB, media and runtime paths are supplied.
    sys.path.insert(0, str(ROOT / 'backend'))
    os.chdir(ROOT / 'backend')
    import django
    django.setup()
    from django.core.management import call_command
    from django.contrib.auth import get_user_model
    from django.test import Client
    from core.models import ContentItem, ResearchProject, Workspace, TopicEssayPublication
    from core.topic_essay_versions import record_publication

    call_command('migrate', interactive=False, verbosity=0)
    call_command('check')
    from django.db import connection
    with connection.cursor() as cur:
        cur.execute('SELECT current_database(), version()')
        database, version = cur.fetchone()
    assert database == 'isolated_qa' and 'PostgreSQL 18.' in version, (database, version)
    from django.db.migrations.recorder import MigrationRecorder
    assert MigrationRecorder.Migration.objects.filter(app='core', name='0149_essay_cover_snapshot').exists()

    topic = ContentItem.objects.get(slug='answer-that-looked-right')
    poster = fixture('a', 'WEBP', (1280, 720), (44, 80, 120))
    cover1 = fixture('b', 'JPEG', (2400, 1350), (95, 55, 39))
    cover2 = fixture('c', 'JPEG', (2400, 1350), (39, 101, 80))
    replacement = fixture('d', 'PNG', (1200, 630), (71, 45, 99))
    topic.title = 'Isolated rehearsal Topic'
    topic.summary = 'Synthetic published fixture; never a live record.'
    topic.status = ContentItem.Status.PUBLISHED
    topic.topic_data = {
        'public_slug': 'is-ai-reliable-in-research',
        'videos': [{'role': 'teaser', 'poster_url': poster}],
        'essay_covers': [{'image_url': cover1}, {'image_url': cover2}],
    }
    topic.save()
    admin = get_user_model().objects.create_superuser(username='isolated-qa-admin', password=None)
    project = ResearchProject.objects.create(pk=813, owner=admin, title='Isolated QA',
        workspace=Workspace.objects.create(name='Isolated QA', owner=admin))
    first = record_publication(None, depth='overview', project=project, path='fixture-1.md',
        etag='isolated-1', markdown='# Essay one fixture\n\nSynthetic abstract 1.', publisher=admin)
    record_publication(None, depth='deep', project=project, path='fixture-2.md',
        etag='isolated-2', markdown='# Essay two fixture\n\nSynthetic abstract 2.', publisher=admin)
    editor = Client(HTTP_HOST='graviquest.com')
    editor.force_login(admin)

    # Local TLS cert and the candidate's actual production TLS nginx server
    # block. Remove only deployment-host cert/storage includes; retain routes,
    # forwarding headers and file behavior exactly as in the candidate.
    original = (ROOT / 'ops/bootstrap-production.sh').read_text()
    match = re.search(r'cat > /tmp/gravitas-nginx\.conf <<NGINX\n(.*?)\nNGINX', original, re.S)
    assert match, 'production nginx template missing'
    template = match.group(1)
    start = template.index('server {\n    listen 443 ssl;')
    tls = template[start:]
    tls = tls.replace('listen 443 ssl;', 'listen 127.0.0.1:18443 ssl;')
    tls = tls.replace('    listen [::]:443 ssl;\n', '')
    tls = tls.replace('$DOMAIN', 'graviquest.com').replace('$DEPLOY_PATH', str(ROOT))
    tls = tls.replace('$CERT_DIR', str(WORK)).replace(r'\$', '$')
    tls = '\n'.join(line for line in tls.splitlines() if not any(x in line for x in (
        'include /etc/letsencrypt/', 'ssl_dhparam /etc/letsencrypt/',
        'include /etc/nginx/snippets/graviquest-storage')))
    assert 'location = /topic {' in tls and 'location ~ ^/topic-' in tls
    assert 'location ^~ /api/ {' in tls
    assert not re.search(r'listen\s+(?!127\.0\.0\.1:18443\s+ssl;)', tls)
    assert '/api/content/topic-page/$1/ break;' in tls
    run('openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
        '-subj', '/CN=127.0.0.1', '-addext', 'subjectAltName=IP:127.0.0.1',
        '-keyout', str(WORK/'privkey.pem'), '-out', str(WORK/'fullchain.pem'),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    config = ('pid /tmp/gq-rehearsal/nginx.pid;\nerror_log stderr;\n'
              'events { worker_connections 128; }\nhttp {\n'
              'include /etc/nginx/mime.types;\naccess_log off;\n'
              + '\n'.join(f'{name}_temp_path {WORK}/{name};' for name in
                ('client_body', 'proxy', 'fastcgi', 'uwsgi', 'scgi')) + '\n' + tls + '\n}\n')
    conf = WORK / 'nginx.conf'
    conf.write_text(config)
    run('nginx', '-e', 'stderr', '-t', '-c', str(conf), '-p', str(WORK))
    gunicorn = subprocess.Popen([sys.executable, '-m', 'gunicorn', '--bind', '127.0.0.1:8000',
        '--workers', '1', 'gravitas_backend.wsgi:application'])
    nginx = subprocess.Popen(['nginx', '-e', 'stderr', '-c', str(conf), '-p', str(WORK), '-g', 'daemon off;'])
    client = requests.Session()
    client.trust_env = False
    client.headers.update({'Host': 'graviquest.com', 'User-Agent': UA})
    client.verify = str(WORK/'fullchain.pem')
    results = {}

    def get(path, status=200):
        assert path.startswith('/') and not path.startswith('//'), path
        client.cookies.clear()
        resp = client.get(TRANSPORT + path, timeout=15, allow_redirects=False)
        assert resp.status_code == status, (path, resp.status_code, resp.text[:300])
        return resp

    def metadata(path):
        response = get(path)
        doc = html.fromstring(response.content)
        meta = {}
        for tag in doc.xpath('//head/meta[starts-with(@property,"og:") or starts-with(@name,"twitter:")]'):
            key = tag.get('property') or tag.get('name')
            assert key not in meta, key
            meta[key] = tag.get('content')
        assert meta['og:image'] == meta['twitter:image']
        assert meta['og:url'] == ORIGIN + path
        assert doc.xpath('//head/link[@rel="canonical"]/@href') == [meta['og:url']]
        assert 'no-store' in response.headers['Cache-Control']
        return meta

    def local_path(url):
        u = urlsplit(url)
        if u.netloc:
            assert u.scheme == 'https' and u.netloc == 'graviquest.com', url
        return u.path + ('?' + u.query if u.query else '')

    def verify(path, source, result_key):
        import io
        meta = metadata(path)
        original = get(local_path(source))
        image = get(local_path(meta['og:image']))
        assert image.content == original.content
        with Image.open(io.BytesIO(image.content)) as img:
            size, mime = img.size, Image.MIME[img.format]
            img.verify()
        checksum = digest(image.content)
        assert (int(meta['og:image:width']), int(meta['og:image:height'])) == size
        assert image.headers['Content-Type'] == original.headers['Content-Type'] == meta['og:image:type'] == mime
        assert urlsplit(meta['og:image']).path.endswith(checksum + '/')
        results[result_key] = {'url': path, 'image': meta['og:image'], 'source': source,
            'sha256': checksum, 'width': size[0], 'height': size[1], 'mime': mime}
        print(result_key, json.dumps(results[result_key]), flush=True)
        return meta['og:image']

    def change(data):
        response = editor.patch(f'/api/platform/admin/site/content/{topic.pk}/',
            {'topic_data': data}, content_type='application/json', secure=True)
        assert response.status_code == 200, (response.status_code, response.content[:500])
        topic.refresh_from_db()

    try:
        for i in range(60):
            assert gunicorn.poll() is None and nginx.poll() is None
            try:
                if get('/api/health/').json().get('status') == 'ok':
                    break
            except (requests.RequestException, AssertionError):
                time.sleep(1)
        else:
            raise RuntimeError('local HTTPS application did not become ready')
        published = get('/api/content/answer-that-looked-right/').json()['item']['topic_data']
        assert published['videos'][0]['poster_url'] == poster
        assert [c['image_url'] for c in published['essay_covers']] == [cover1, cover2]
        original_topic = verify(TOPIC, poster, 'topic')
        original_essay = verify(TOPIC+'?essay=1', cover1, 'essay_1')
        verify(TOPIC+'?essay=2', cover2, 'essay_2')
        for query in ('', '?essay=1', '?essay=2'):
            redirect = get('/topic-answer-that-looked-right'+query, 301)
            assert local_path(redirect.headers['Location']) == TOPIC+query

        original_data = dict(topic.topic_data)
        change(dict(original_data, videos=[{'role': 'teaser', 'poster_url': replacement}]))
        changed_topic = verify(TOPIC, replacement, 'topic_replacement')
        assert changed_topic != original_topic
        get(local_path(original_topic), 404)
        change(original_data)
        assert verify(TOPIC, poster, 'topic_restored') == original_topic

        change(dict(original_data, essay_covers=[{'image_url': replacement}, {'image_url': cover2}]))
        changed_essay = verify(TOPIC+'?essay=1', replacement, 'essay_1_replacement')
        assert changed_essay != original_essay
        pub = TopicEssayPublication.objects.get(depth='overview')
        response = editor.post('/api/platform/projects/813/topic-essays/overview/versions/',
            {'number': first.number, 'version': pub.published_at.isoformat(), 'confirm': True},
            content_type='application/json', secure=True)
        assert response.status_code == 200, (response.status_code, response.content[:500])
        topic.refresh_from_db()
        assert verify(TOPIC+'?essay=1', cover1, 'essay_1_history_restored') == original_essay
        verify(TOPIC+'?essay=2', cover2, 'essay_2_after_restore')
        assert TopicEssayPublication.objects.get(depth='overview').versions.first().restored_from == first.number

        # No cover: documented Topic/Essay fallback behavior. Generic Topic
        # without an eligible poster serves the brand fallback.
        change(dict(topic.topic_data, essay_covers=[{}, {'image_url': cover2}]))
        fallback = verify(TOPIC+'?essay=1', '/assets/img/brand/og-home-v2.png', 'essay_1_fallback')
        assert fallback != original_essay
        generic = ContentItem.objects.create(kind='topic', status='published', slug='isolated-fallback',
                title='Fallback fixture', topic_data={})
        verify('/topic?slug='+generic.slug, '/assets/img/brand/og-home-v2.png', 'generic_fallback')
        receipt = {'schema': 1, 'status': 'passed', 'revision': REVISION, 'tree': TREE,
            'isolation': 'ephemeral-internal-docker-network', 'data': 'synthetic-only',
            'postgres': version, 'migration': '0149_essay_cover_snapshot',
            'nginx_template_sha256': digest(template.encode()), 'checks': results,
            'legacy_redirects': 'passed', 'anonymous_user_agent': UA}
        (OUT/'rehearsal.json').write_text(json.dumps(receipt, indent=2)+'\n')
        print('isolated_exact_revision=' + REVISION, flush=True)
    finally:
        client.close()
        for proc in (nginx, gunicorn):
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()

if __name__ == '__main__':
    main()
