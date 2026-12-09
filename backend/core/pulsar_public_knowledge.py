"""Public-only knowledge projection over the application's published records.

Records are projected from the live publication tables on each read. There is
no independent copy of a draft or superseded publication to invalidate.
"""
from dataclasses import asdict, dataclass
from functools import lru_cache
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


def fixed_chunks(body, *, paragraph_ends=()):
    for offset in range(0, len(body), 1050):
        yield offset, body[max(0, offset - 100):offset + 1050]


_SENTENCE_END = re.compile(r'[.!?؟。！？]+["”’»\)\]]*(?=\s|$)')
_ABBREVIATION = re.compile(r'(?:\b(?:mr|mrs|ms|dr|prof|etc|vs|bzw|ca|nr|fig|vol)\.|\b(?:[a-z]\.){2,}|\b[A-Z]\.)$', re.I)


def sentence_chunks(body, *, paragraph_ends=()):
    """Experiment with whole-sentence overlap and bounded long-sentence fallback."""
    from bisect import bisect_right

    sentences = {match.end() for match in _SENTENCE_END.finditer(body)
                 if not _ABBREVIATION.search(body[max(0, match.end() - 12):match.end()])}
    boundaries = sorted(sentences | set(paragraph_ends) | {len(body)})
    paragraphs = set(paragraph_ends)
    cursor, overlap = 0, 0
    while cursor < len(body):
        max_end = min(cursor + 1150, len(body))
        candidates = boundaries[bisect_right(boundaries, cursor + 720):bisect_right(boundaries, max_end)]
        if candidates:
            stop = min(candidates, key=lambda end: abs(end - (cursor + 1050)) - (140 if end in paragraphs else 0))
        elif max_end == len(body):
            stop = max_end
        else:
            stop = body.rfind(' ', cursor + 720, max_end)
            if stop == -1:
                stop = max_end
        yield cursor, body[overlap:stop].strip()
        previous = bisect_right(boundaries, stop - 1) - 1
        tail = boundaries[previous] if previous >= 0 else cursor
        overlap = tail if tail >= cursor and 30 <= stop - tail <= 180 and stop in sentences else stop
        cursor = stop


def records(pages, topics, labs, *, chunker=fixed_chunks):
    def sections(kind, identity, url, rows, *, topic='', language='en', level='', revision='', updated=''):
        for index, row in enumerate(rows):
            title = clean_text(row.get('title'), 200)
            section = clean_text(row.get('id'), 90)
            raw = row.get('text')
            body = clean_text(raw, 65000)
            paragraph_ends = ()
            if chunker is not fixed_chunks and isinstance(raw, str):
                lengths = [len(value) for part in re.split(r'\n\s*\n', raw)
                           if (value := clean_text(part, 65000))]
                offset = 0
                ends = []
                for length in lengths[:-1]:
                    offset += length
                    if offset >= len(body):
                        break
                    ends.append(offset)
                    offset += 1
                paragraph_ends = tuple(ends)
            for offset, text in chunker(body, paragraph_ends=paragraph_ends):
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
                            language=language, topic=topic, revision=snapshot.get('revision', ''),
                            updated=snapshot.get('updated', ''))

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
        slot = SLOTS.get(essay.depth)
        if not slot:
            continue
        number, level = slot
        yield from sections(
            'essay', essay.pk, TOPIC_01_PAGE + '#essay',
            [{'id': f'essay-{number}', 'title': f'Essay {number} · {level}', 'text': public_essay_context(essay)}],
            topic=topic_01.SLUG, level=level, revision=essay.published_at.isoformat(),
            updated=essay.published_at.isoformat(),
        )

    for lab in labs:
        url = '/lab?' + urlencode({'lab': lab.slug})
        revision = str(lab.published_version)
        updated = lab.updated_at.isoformat()
        config = lab.published_config if isinstance(lab.published_config, dict) else {}
        text = f'{lab.title}. {lab.summary} {lab.description} {config.get("learning_goal", "")}'
        yield from sections('lab', lab.pk, url, [{'id': '', 'title': lab.title, 'text': text}],
                            topic=lab.topic_slug, revision=revision, updated=updated)
        if lab.slug != 'brain-map':
            continue
        published_manifest = next((f.get('content', '') for f in lab.published_files
                                   if isinstance(f, dict) and f.get('name') == 'capabilities.js'), '')
        prefix = 'window.BrainMapCapabilities = '
        if not isinstance(published_manifest, str) or not published_manifest.startswith(prefix):
            continue
        try:
            manifest = json.loads(published_manifest[len(prefix):].removesuffix(';'))
        except ValueError:
            continue
        if not isinstance(manifest, dict):
            continue
        regions, pathway = manifest.get('regions'), manifest.get('pathway')
        if not isinstance(regions, dict) or not isinstance(pathway, list):
            continue
        # These are the current published simulator's displayed facts.
        for locale, label_key, fact_key in (('en', 'label', 'fact'), ('fa', 'fa', 'fact_fa'),
                                           ('de', 'de', 'fact_de')):
            region_rows = [{'id': name, 'title': row.get(label_key), 'text': row.get(fact_key)}
                           for name, row in regions.items() if isinstance(row, dict)]
            pathway_text = ' '.join(
                f'{clean_text(row.get(label_key))}. {clean_text(row.get(fact_key), 1000)}'
                for row in pathway if isinstance(row, dict)
            )
            title = {'en': 'Visual pathway', 'fa': 'مسیر بینایی', 'de': 'Sehbahn'}[locale]
            yield from sections('lab', f'{lab.pk}-{locale}', url, [
                *region_rows, {'id': 'visual-pathway', 'title': title, 'text': pathway_text},
            ], topic=lab.topic_slug, language=locale, revision=revision, updated=updated)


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


@lru_cache(maxsize=2048)
def lexical_terms(value):
    return frozenset(re.findall(r'[^\W_]{3,}', value.casefold()))


def retrieve(rows, *, question, history, page, topic, section, level, language, limit=5, with_scores=False):
    section = 'video' if section.startswith('video-') else section
    query = terms(question)
    local_question = bool(re.search(r'\bthis (?:page|home|topic|section|video|essay|timeline|'
                                    r'viewpoint|source|education|lab|learn)', question, re.I))
    if len(query) < 3 or re.search(r'\b(it|that|previous|continue|more|deeper)\b', question, re.I):
        previous = next((turn['content'] for turn in reversed(history) if turn['role'] == 'user'), '')
        query = list(dict.fromkeys([*query, *terms(previous)]))[:24]
    selected = [row for row in rows if not row.level or not level
                or row.topic != topic or row.level == level]
    if not selected:
        return []
    if connection.vendor == 'postgresql' and query:
        # Preselect text with at least one query token before PostgreSQL ranks
        # it. The bounded cache holds token sets for immutable section text.
        query_words = set(query)
        candidates = [
            {'id': i, 'title': row.title, 'body': row.text}
            for i, row in enumerate(selected)
            if query_words & (lexical_terms(row.title) | lexical_terms(row.text))
        ]
        payload = json.dumps(candidates, ensure_ascii=False)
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
            title = lexical_terms(row.title)
            body = lexical_terms(row.text)
            lexical = sum(0.08 if word in title else 0.035 for word in query if word in title or word in body)
            if lexical:
                matches[i] = lexical

    def score(i, row):
        same_topic = bool(topic and row.topic == topic)
        same_page = row.url.split('#')[0] == page
        scoped_lab = page == '/lab' and row.kind == 'lab' and i in matches
        if i not in matches and not (same_topic or same_page):
            return 0
        return (min(matches.get(i, 0), 0.9) + 0.12 * same_topic + (0.50 if local_question else 0.07) * same_page
                + 0.26 * bool(section and row.section == section and (same_topic or same_page))
                + 0.12 * scoped_lab + 0.045 * (row.language == language) + 0.02 * bool(level and row.level == level))

    ranked = sorted(((score(i, row), row) for i, row in enumerate(selected)),
                    key=lambda pair: (-pair[0], pair[1].source_id))
    result, seen = [], set()
    for rank, row in ranked:
        if rank <= 0 or row.checksum in seen:
            continue
        result.append(asdict(row))
        if with_scores:
            result[-1]['score'] = rank
        seen.add(row.checksum)
        if len(result) >= limit:
            break
    return result
