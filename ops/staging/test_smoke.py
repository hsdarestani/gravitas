import unittest
from unittest.mock import MagicMock
from urllib.error import HTTPError

from smoke import ORIGIN, forum_route


class ForumRouteTests(unittest.TestCase):
    target = 'https://forum-staging.graviquest.com/'

    def client(self, url=target, status=302, robots='noindex, nofollow', destination='noindex'):
        client = MagicMock()
        response = MagicMock()
        response.__enter__.return_value = response
        response.status = 200
        response.headers = {'X-Robots-Tag': destination}
        client.open.side_effect = [
            HTTPError(ORIGIN + '/forum', status, '', {'Location': url, 'X-Robots-Tag': robots}, None),
            response,
        ]
        return client

    def test_exact_redirect_and_destination(self):
        client = self.client()
        forum_route(client)
        client.open.assert_called_with(self.target, timeout=20)

    def test_reject_unsafe_routes_before_following(self):
        for options in ({'url': 'https://forum.graviquest.com/'}, {'status': 301},
                        {'url': self.target + '?redirect=other'}, {'robots': 'nofollow'}):
            with self.subTest(**options):
                client = self.client(**options)
                with self.assertRaises(RuntimeError):
                    forum_route(client)
                client.open.assert_called_once_with(ORIGIN + '/forum', timeout=20)

    def test_reject_indexable_destination_or_missing_redirect(self):
        for client in (self.client(destination=''), MagicMock()):
            with self.assertRaises(RuntimeError):
                forum_route(client)
