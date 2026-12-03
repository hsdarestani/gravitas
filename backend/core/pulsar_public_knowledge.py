"""Public-only knowledge projection over the application's published records.

Records are projected from the live publication tables on each read. There is
no independent copy of a draft or superseded publication to invalidate.
"""
from dataclasses import asdict, dataclass
import hashlib
import json
import re
from urllib.parse import urlencode

from django.db import connection

from . import topic_01
from .models import ContentItem, ContentTranslation, InteractiveLab, TopicEssayPublication
from .pulsar_public_context import clean_text
from .topic_essay_api import TOPIC_01_PAGE, public_essay_context
from .topic_essay_sources import SLOTS


@dataclass(frozen=True)
class Evidence:
    source_id: str
    object_id: str
    kind: str
    url: str
    topic: str
    language: str
    level: str
    section: str
    title: str
    text: str
    revision: str
    checksum: str
    updated: str
    publication: str = 'published'


def published_labs():
    from .lab_api import _public
    return [lab for lab in InteractiveLab.objects.filter(
        status='published', studio_enabled=True, published_version__gt=0,
    ).defer('files', 'config') if _public(lab)]


def topic_href(slug):
    return TOPIC_01_PAGE if slug == topic_01.SLUG else '/topic?' + urlencode({'slug': slug})


def topic_inventory():
    return dict(ContentItem.objects.filter(
        kind='topic', status='published',
    ).values_list('slug', 'title'))


def records(pages, topics, labs):
    def sections(kind, identity, url, rows, *, topic='', language='en', level='', revision='', updated=''):
        for index, row in enumerate(rows):
            title = clean_text(row.get('title'), 200)
            section = clean_text(row.get('id'), 90)
            body = clean_text(row.get('text'), 65000)
            for offset in range(0, len(body), 1050):
                text = body[max(0, offset - 100):offset + 1050]
                checksum = hashlib.sha256(f'{title}\n{text}'.encode()).hexdigest()
                yield Evidence(
                    f'{kind}:{identity}:{index}:{offset}', str(identity), kind, url, topic,
                    language, level, section, title, text, revision or checksum[:16], checksum, updated,
                )

    for path, snapshot in pages.items():
        if path == '/topic' or (path.startswith('/topic-') and path != TOPIC_01_PAGE):
            continue  # Dynamic topics are loaded from their authoritative publication records.
        if path == TOPIC_01_PAGE and topic_01.SLUG not in topics:
            # Keep historical public page rendering separate from cross-page retrieval.
            continue
        if not re.fullmatch(r'/(?:[a-z][a-z0-9-]*)?', path) or path.startswith(
            ('/workspace', '/admin', '/account', '/api', '/signup', '/login'),
        ):
            continue
        language = 'de' if path.endswith('-de') else 'en'
        topic = topic_01.SLUG if path == TOPIC_01_PAGE else ''
        yield from sections('topic' if topic else 'page', path, path, snapshot.get('sections', []),
                            language=language, topic=topic)

    for item in ContentItem.objects.filter(kind='topic', status='published', slug__in=topics).exclude(slug=topic_01.SLUG):
        snapshot = topic_01.snapshot_from_item(item)
        if snapshot:
            updated = item.updated_at.isoformat()
            yield from sections('topic', item.pk, topic_href(item.slug), snapshot['sections'],
                                topic=item.slug, revision=updated, updated=updated)

    for row in ContentTranslation.objects.filter(
        content__kind='topic', content__status='published', status='published',
    ).select_related('content'):
        url = topic_href(row.content.slug)
        yield from sections(
            'translation', row.pk, url, [{'id': '', 'title': row.title, 'text': row.summary}],
            topic=row.content.slug, language=row.locale, updated=row.updated_at.isoformat(),
        )

    for essay in TopicEssayPublication.objects.all() if topic_01.SLUG in topics else ():
        number, level = SLOTS[essay.depth]
        yield from sections(
            'essay', essay.pk, TOPIC_01_PAGE + '#essay',
            [{'id': f'essay-{number}', 'title': f'Essay {number} · {level}', 'text': public_essay_context(essay)}],
            topic=topic_01.SLUG, level=level, revision=essay.published_at.isoformat(),
            updated=essay.published_at.isoformat(),
        )

    for lab in labs:
        config = lab.published_config
        text = f'{lab.title}. {lab.summary} {lab.description} {config.get("learning_goal", "")}'
        yield from sections('lab', lab.pk, '/lab?' + urlencode({'lab': lab.slug}),
                            [{'id': '', 'title': lab.title, 'text': text}],
                            topic=lab.topic_slug, revision=str(lab.published_version))


_QUERY_ALIASES = {
    'ارجاع': ('citation', 'reference'), 'منابع': ('sources', 'evidence'),
    'پژوهش': ('research',), 'هوش مصنوعی': ('artificial', 'intelligence'),
    'مقاله': ('essay', 'paper'), 'داوری': ('peer', 'review'),
    'مغز': ('brain',), 'بینایی': ('visual', 'vision'),
    'quellen': ('sources', 'evidence'), 'forschung': ('research',),
    'zitate': ('citation', 'reference'), 'aufsatz': ('essay',),
    'künstliche intelligenz': ('artificial', 'intelligence'),
}


def terms(value):
    value = value.casefold()
    words = re.findall(r'[^\W_]{3,}', value)
    words.extend(alias for key, aliases in _QUERY_ALIASES.items() if key in value for alias in aliases)
    stop = {'the', 'and', 'that', 'how', 'what', 'this', 'does', 'can', 'from', 'about', 'with',
            'give', 'explain', 'show', 'please', 'could', 'tell', 'which', 'more', 'where', 'page', 'summarize', 'summarise', 'summary'}
    return list(dict.fromkeys(word for word in words if word not in stop))[:24]


def retrieve(rows, *, question, history, page, topic, section, level, language):
    query = terms(question)
    if len(query) < 3 or re.search(r'\b(it|that|previous|continue|more|deeper)\b', question, re.I):
        previous = next((turn['content'] for turn in reversed(history) if turn['role'] == 'user'), '')
        query = list(dict.fromkeys([*query, *terms(previous)]))[:24]
    selected = [row for row in rows if not row.level or not level
                or row.topic != topic or row.level == level]
    if not selected:
        return []
    if connection.vendor == 'postgresql' and query:
        payload = json.dumps([{'id': i, 'title': r.title, 'body': r.text} for i, r in enumerate(selected)])
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT id, ts_rank_cd(vector, query)
                FROM jsonb_to_recordset(%s::jsonb) AS source(id int, title text, body text)
                CROSS JOIN LATERAL (
                    SELECT setweight(to_tsvector('simple', title), 'A')
                        || setweight(to_tsvector('simple', body), 'B') AS vector,
                        to_tsquery('simple', %s) AS query
                ) AS search
                WHERE vector @@ query
            """, [payload, ' | '.join(query)])
            matches = dict(cursor.fetchall())
    else:
        matches = {}
        for i, row in enumerate(selected):
            title = set(terms(row.title))
            body = set(re.findall(r'[^\W_]{3,}', row.text.casefold()))
            lexical = sum(0.08 if word in title else 0.035 for word in query if word in title or word in body)
            if lexical:
                matches[i] = lexical

    def score(i, row):
        same_topic = bool(topic and row.topic == topic)
        same_page = row.url.split('#')[0] == page
        if i not in matches and not (same_topic or same_page):
            return 0
        return (min(matches.get(i, 0), 0.9) + 0.12 * same_topic + 0.07 * same_page
                + 0.26 * bool(section and row.section == section and (same_topic or same_page))
                + 0.045 * (row.language == language) + 0.02 * bool(level and row.level == level))

    ranked = sorted(((score(i, row), row) for i, row in enumerate(selected)),
                    key=lambda pair: (-pair[0], pair[1].source_id))
    result, seen = [], set()
    for rank, row in ranked:
        if rank <= 0 or row.checksum in seen:
            continue
        result.append(asdict(row))
        seen.add(row.checksum)
        if len(result) >= 5:
            break
    return result
