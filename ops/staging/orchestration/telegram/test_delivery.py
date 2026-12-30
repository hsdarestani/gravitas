import os
import unittest
from unittest.mock import Mock, patch

import accept

TOKEN = '123456:' + 'X'*36
CHAT = {'type':'supergroup', 'title':'GraviQuest Staging QA', 'id':-901}


def response(data):
    return Mock(status_code=200, json=lambda:{'ok':True, 'result':data})


class Delivery(unittest.TestCase):
    def test_block_ineligible_targets_before_delivery(self):
        for other in (dict(id=901), dict(type='private'), dict(linked_chat_id=-900), dict(username='publicgroup')):
            transport = Mock(return_value=response({**CHAT, **other}))
            with self.assertRaises(ValueError):
                accept.issue(TOKEN, '-901', transport)
            self.assertEqual(transport.call_count, 1)
        for value in ('0','+123','123','@public',''):
            with self.assertRaises(ValueError):
                accept.issue(TOKEN, value, Mock(side_effect=AssertionError))

    def test_ambiguous_send_is_not_replayed(self):
        transport = Mock(side_effect=[response(CHAT), TimeoutError])
        def double(cid, send):
            payload = dict(chat_id=cid, text=accept.SUBJECT+'\n\n'+accept.BODY, disable_web_page_preview=True)
            with self.assertRaises(TimeoutError):
                send('sendMessage', payload)
            with self.assertRaises(ValueError):
                send('sendMessage', payload)
        with patch.object(accept, 'outbox', double), self.assertRaises(ValueError):
            accept.issue(TOKEN, '-901', transport)
        self.assertEqual(transport.call_count, 2)

    @unittest.skipUnless(os.getenv('QA_FIXTURE_TEST') == '1', 'requires selected candidate Django dependencies')
    def test_live_transport_contract_with_synthetic_data(self):
        message = {'message_id':9, 'text':accept.SUBJECT+'\n\n'+accept.BODY, 'chat':CHAT,
                   'from':{'id':123456,'is_bot':True}}
        transport = Mock(side_effect=[response(CHAT),response(message)])
        self.assertEqual(accept.issue(TOKEN, '-901', transport), 9)
        self.assertEqual(transport.call_count, 2)
        self.assertTrue(transport.call_args.kwargs['json']['disable_notification'])
        self.assertFalse(transport.call_args.kwargs['allow_redirects'])
