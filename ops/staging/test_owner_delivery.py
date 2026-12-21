from pathlib import Path
import hashlib
from types import SimpleNamespace
import unittest


class RecipientTests(unittest.TestCase):
    def setUp(self):
        code = Path(__file__).with_name('verify-owner-mail.sh').read_text().split("<<'MAIL'\n")[1].split('\nMAIL\n')[0]
        compile(code, 'protected delivery', 'exec')
        scope = dict(hashlib=hashlib, validate_email=lambda s: None)
        exec(code[code.index('def target('):code.index('with transaction.atomic():')], scope)
        self.target = scope['target']
        self.item = SimpleNamespace(author=SimpleNamespace(email='owner@domain.de',is_active=True,first_name='Hossein'),
                                anchor=dict(quote='reviewers', level='researcher'),body='is this a test or not')
        self.event = SimpleNamespace(attempts=15,error='website_author_unavailable',finished_at=True,
                                    lease_until=None,publication_started_at=None,payload=dict(id=11))
        self.digest = hashlib.sha256(self.item.author.email.encode()).hexdigest()

    def test_exact_owner(self):
        self.assertEqual(self.target(self.item,self.event,self.digest), self.item.author.email)

    def test_no_other_mailbox(self):
        self.item.author.email='someone@domain.de'
        with self.assertRaises(SystemExit):
            self.target(self.item,self.event,self.digest)

    def test_no_different_or_submitted_event(self):
        for key,value in [('attempts',14),('publication_started_at',True),('payload',{'id':12}),('lease_until',True)]:
            event=SimpleNamespace(**(vars(self.event)|{key:value}))
            with self.assertRaises(SystemExit):
                self.target(self.item,event,self.digest)

    def test_no_changed_content(self):
        self.item.body+='?'
        with self.assertRaises(SystemExit):
            self.target(self.item,self.event,self.digest)
