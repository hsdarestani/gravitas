"""Prepare the public staging surface without publishing the repository tree."""
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile

PAGES = (
    'index', 'about', 'account', 'brand', 'community', 'dossiers', 'education',
    'education-de', 'forum', 'forum-thread', 'impressum', 'lab', 'lab-prompt-bias',
    'lab-protein-stability', 'lab-scientific-visualization', 'learn', 'newsletter',
    'prelaunch-feedback', 'privacy', 'science-evidence', 'terms', 'topic',
    'topic-answer-that-looked-right', 'topics', 'workspace',
)
BANNER = (
    '<aside aria-label="Environment" style="position:relative;z-index:1;padding:.35rem 1rem;'
    'text-align:center;background:var(--g-bg,#003049);color:var(--g-text,#f1efec);'
    'border-bottom:1px solid currentColor;font:inherit">Staging</aside>'
)


POLICY = """<meta http-equiv="Content-Security-Policy" content="connect-src 'self' https://forum-staging.graviquest.com; form-action 'self'">"""
INGRESS_HEAD = (b'<link rel="stylesheet" href="/assets/cms-public.css">'
                b'<meta name="robots" content="noindex, nofollow"></head>')
FORUM_NOTICE = (
    '<!doctype html><html lang="en"><head><meta charset="utf-8">'
    '<meta name="viewport" content="width=device-width, initial-scale=1">'
    '<title>Staging forum</title><meta http-equiv="refresh" content="0;url=https://forum-staging.graviquest.com/">'
    '</head><body><main><h1>Forum</h1>'
    '<p><a href="https://forum-staging.graviquest.com/">Open the Staging forum</a></p></main></body></html>'
)
FORUM_ORIGIN = re.compile(r"""https?://forum[.]graviquest[.]com(?:/[^"'\s<>]*)?""", re.I)


STAGING_FORUM = 'https://forum-staging.graviquest.com'


def staging_forum_link(match):
    # Category slugs are portable; numeric Discourse IDs are not. Resolve the
    # published Topic's known discussion through Django's environment-local
    # mapping. Unknown production-native permalinks must not be copied.
    url = match.group(0)
    path = re.sub(r'^https?://forum[.]graviquest[.]com', '', url, flags=re.I)
    if re.fullmatch(r'/c/[a-z0-9-]+/?', path):
        return STAGING_FORUM + path
    if re.fullmatch(r'/t/discussion-is-ai-reliable-in-research/[0-9]+/?', path):
        return '/api/forum/open/answer-that-looked-right/'
    return STAGING_FORUM + '/'


def forum_confirmation_prompt(content):
    # The account tabs run before the deferred bridge consumes this flag.
    # Retain exactly one public UI hint. Never forward a signed SSO payload.
    old = "    if (history.replaceState) history.replaceState(null, '', which === 'up' ? '/signup' : (which === 'in' ? '/login' : '/login#reset'));"
    new = """    var loginPath = '/login';
    if (!focus && which === 'in' && new URLSearchParams(location.search).get('forum_email_verification') === 'required') {
      loginPath += '?forum_email_verification=required';
    }
    if (history.replaceState) history.replaceState(null, '', which === 'up' ? '/signup' : (which === 'in' ? loginPath : '/login#reset'));"""
    if new in content:
        return content
    if content.count(old) != 1:
        raise ValueError('unexpected staging login tab script')
    return content.replace(old, new)


def staging_html(content):
    if 'id="auth-status"' in content and 'id="p-in"' in content:
        content = forum_confirmation_prompt(content)
    content = re.sub(
        r"""(?i)(\bhref=["'])(?:https?://(?:www[.])?graviquest[.]com)?/(?:index[.]html)?(?=["'])""",
        lambda match: match[1] + '/site', content,
    )
    content = FORUM_ORIGIN.sub(staging_forum_link, content)
    # Scope the new cache keys to generated Staging pages; Production assets
    # and their publication are unaffected by this candidate.
    content = content.replace('production-bridge.js?v=20261216-session', 'production-bridge.js?v=20261225-forum')
    content = re.sub(r'forum-live[.]js[?]v=[a-zA-Z0-9_-]+', 'forum-live.js?v=20261225-forum', content)
    content = re.sub(r'(<head\b[^>]*>)', lambda match: match[0] + POLICY, content, count=1, flags=re.I)
    return re.sub(r'(<body\b[^>]*>)', lambda match: match[0] + BANNER, content, count=1, flags=re.I)


def write_page(path, content):
    with NamedTemporaryFile(mode='w', dir=path.parent, encoding='utf-8', delete=False) as temporary:
        staged = Path(temporary.name)
        temporary.write(content)
    try:
        staged.chmod(0o644)
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)


def prepare(source):
    public = source / '.staging-public'
    if public.is_symlink():
        raise ValueError('invalid public directory')
    public.mkdir(exist_ok=True)
    for name in PAGES:
        path = source / (name + '.html')
        if not path.is_file() or path.is_symlink():
            continue
        content = FORUM_NOTICE if name in ('forum', 'forum-thread') else path.read_text()
        destination = public / path.name
        if destination.is_symlink():
            raise ValueError('invalid public file')
        page = staging_html(content)
        if (source / 'assets/ws/staging-edit-page.js').is_file():
            page = page.replace('</body>', '<script src="/assets/ws/staging-edit-page.js" defer></script></body>', 1)
        write_page(destination, page)
    robots = public / 'robots.txt'
    if robots.is_symlink():
        raise ValueError('invalid robots file')
    write_page(robots, 'User-agent: *\nDisallow: /\n')


def homepage_matches(expected, served):
    return served == expected or served == expected.replace(b'</head>', INGRESS_HEAD, 1)


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--verify-homepage':
        if not homepage_matches(Path(sys.argv[2]).read_bytes(), sys.stdin.buffer.read()):
            raise SystemExit('staging public homepage content mismatch')
    elif len(sys.argv) == 2:
        prepare(Path(sys.argv[1]))
    else:
        raise SystemExit('invalid staging public page operation')
