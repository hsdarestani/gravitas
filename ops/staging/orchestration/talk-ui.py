"""Two real, isolated Chromium sessions. All Talk writes originate in Work Studio."""
import json
import re
import secrets
import sys
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

ORIGIN = 'https://staging.graviquest.com'
TALK = ORIGIN + '/api/workspace-v2/talk/'
NAV = 'button[data-action="page"][data-value="messages"]:visible'
phase = 'initialization'


def require(ok):
    if not ok:
        raise RuntimeError('acceptance failed')


def call(page, click, action=None, *, expected_peer=None):
    global phase
    phase = action or 'mailbox'
    def matches(response):
        req = response.request
        if response.url.split('?')[0] != TALK:
            return False
        return (req.method == 'GET' if not action else
                req.method == 'POST' and req.post_data_json.get('action') == action)
    with page.expect_response(matches, timeout=30000) as found:
        click()
    res = found.value
    print(f'studio_{phase}_http={res.status}', flush=True)
    data = res.json()
    require(res.ok and data['ok'])
    if action == 'start':
        require(expected_peer is not None and res.request.post_data_json['peer'] == expected_peer)
    if not action:
        require(data['backend'] == 'nextcloud-talk')
    return data


def login(browser, run, index, uid, password):
    global phase
    phase = 'login'
    ctx = browser.new_context(base_url=ORIGIN, viewport={'width': 1440, 'height': 980},
                              service_workers='block')
    require(ctx.request.get('/api/auth/csrf/', max_redirects=0).ok)
    csrf, = [c['value'] for c in ctx.cookies(ORIGIN) if c['name'].endswith('csrftoken')]
    res = ctx.request.post('/api/auth/login/', max_redirects=0,
        headers={'Origin': ORIGIN, 'Referer': ORIGIN+'/login', 'X-CSRFToken': csrf},
        data={'email': f'workspace-staging-qa-contributor-talk-{run}-{index}@example.test',
              'password': password, 'keep': False})
    require(res.ok and res.json()['user']['id'] == uid)
    page = ctx.new_page()
    page.set_default_timeout(25000)
    phase = 'studio'
    require(page.goto('/workspace/studio', wait_until='domcontentloaded').ok)
    require(urlsplit(page.url).netloc == 'staging.graviquest.com')
    call(page, page.locator(NAV).click)
    page.locator('[data-action="new-direct-message"]').wait_for()
    return page


def start_token(room, run, ids):
    global phase
    phase = 'start_shape'
    token = room['id']
    members = [p['id'] for p in room['participants']]
    peer = room['peer_id']
    # Print only structure, never room tokens, identities or message content.
    print(f"studio_start_members={len(members)} peer_present={peer is not None} "
          f"direct={room['group'] is False}", flush=True)
    require(room['group'] is False and re.fullmatch('[a-zA-Z0-9_-]+', token))
    phase = 'start_peer'
    # Talk 24 adds the invitee on first send. Until then, only the creator
    # is listed, and the direct room is named for the selected QA recipient.
    if members == [ids[0]]:
        require(peer is None and room['name'] in (f'Talk QA {run} 1', f'gravitas-u-{ids[1]}'))
    else:
        require(peer == ids[1] and len(members) == 2 and set(members) == set(ids))
    return token


def send(page, token, sender, text):
    global phase
    phase = 'composer'
    form = page.locator('#direct-message-form')
    require(form.locator('input[name="room"]').input_value() == token)
    form.locator('textarea[name="body"]').fill(text)
    result = call(page, form.locator('button[type="submit"]').click, 'send')['message']
    require(result['body'] == text and result['sender']['id'] == sender
            and result['conversation_id'] == token and int(result['id']) > 0)
    page.locator('.direct-message p').filter(has_text=text).wait_for()
    return int(result['id'])


def receive(page, token, sender, recipient, text, mid):
    global phase
    data = call(page, page.locator(NAV).click)
    phase = 'delivery'
    room, = [r for r in data['conversations'] if r['id'] == token]
    require(room['group'] is False and room['peer_id'] == sender)
    require(len(room['participants']) == 2 and {p['id'] for p in room['participants']} == {sender, recipient})
    require(room['unread'] > 0 and room['last_read'] < mid)
    msg, = [m for m in data['messages'] if int(m['id']) == mid and m['conversation_id'] == token]
    require(msg['sender']['id'] == sender and msg['body'] == text)
    row = page.locator('button[data-action="message-peer"]').filter(has_text=text)
    row.get_by_text(re.compile(r'[1-9][0-9]* unread')).wait_for()
    call(page, row.click, 'read')
    page.locator('.direct-message p').filter(has_text=text).wait_for()
    # Read a fresh server snapshot rather than trusting the optimistic UI state.
    refreshed = call(page, page.locator(NAV).click)
    phase = 'read_state'
    room, = [r for r in refreshed['conversations'] if r['id'] == token]
    require(room['unread'] == 0 and room['last_read'] >= mid)
    row.wait_for()
    require(' unread' not in row.locator('strong').inner_text())
    print('delivery_and_persisted_read_marker=verified', flush=True)


def exercise(browser, run, ids, passwords):
    a, b = [login(browser, run, i, uid, passwords[i]) for i, uid in enumerate(ids)]
    a.locator('[data-action="new-direct-message"]').click()
    start = a.locator('#start-talk-form')
    start.locator('select[name="peer"]').select_option(value=str(ids[1]))
    room = call(a, start.locator('[type="submit"]').click, 'start', expected_peer=ids[1])['conversation']
    token = start_token(room, run, ids)
    for i, (src, dst) in enumerate(((a, b), (b, a))):
        text = 'Staging Talk QA ' + secrets.token_hex(10)
        if i:
            dst_row = src.locator('button[data-action="message-peer"][data-value="' + token + '"]')
            dst_row.click()
        mid = send(src, token, ids[i], text)
        receive(dst, token, ids[i], ids[1 - i], text, mid)


if __name__ == '__main__':
    try:
        run, ids, passwords = json.load(sys.stdin)
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            exercise(browser, run, ids, passwords)
            browser.close()
        print('studio_talk_ui_bidirectional=verified')
    except Exception:
        sys.exit('Studio QA failed at ' + phase)
