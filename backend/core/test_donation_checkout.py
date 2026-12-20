"""Exercise the actual staging donation endpoints without a payment network."""
from unittest.mock import patch

from django.core.cache import cache
from django.test import Client, TestCase, override_settings


@override_settings(GRAVIQUEST_STAGING=True, ALLOWED_HOSTS=['staging.graviquest.com', 'graviquest.com'])
class DonationCheckoutTests(TestCase):
    base = '/api/support/donation/'
    host = 'staging.graviquest.com'

    def setUp(self):
        cache.clear()
        key = patch.dict('os.environ', GQ_STAGING_DONATION_STRIPE_KEY='sk_test_' + 'X'*24)
        key.start()
        self.addCleanup(key.stop)
        self.client = Client(enforce_csrf_checks=True, HTTP_HOST=self.host)
        self.token = self.client.get(self.base + 'csrf/').json()['csrfToken']

    def checkout(self, amount='4.05', frequency='once', token=None):
        return self.client.post(self.base + 'checkout/', {'amount': amount, 'frequency': frequency},
                                content_type='application/json', HTTP_X_CSRFTOKEN=token or self.token)

    @patch('core.donation_checkout._stripe')
    def test_isolation_and_validation(self, stripe):
        with self.settings(GRAVIQUEST_STAGING=False):
            self.assertEqual(self.checkout().status_code, 503)
        self.assertEqual(self.client.get(self.base + 'csrf/', HTTP_HOST='graviquest.com').status_code, 503)
        with patch.dict('os.environ', GQ_STAGING_DONATION_STRIPE_KEY='sk_live_' + 'X'*24):
            self.assertEqual(self.checkout().status_code, 503)
        self.assertEqual(self.checkout(token='invalid').status_code, 403)
        for amount in ['-1', '0.99', '1000.01', '1e3', '4.001', 5]:
            self.assertEqual(self.checkout(amount).status_code, 400)
        stripe.assert_not_called()

    @patch('core.donation_checkout._stripe')
    def test_payment_and_subscription_require_server_and_session_proof(self, stripe):
        sid = 'cs_test_' + 'X'*24
        url = 'https://checkout.stripe.com/c/pay/' + sid
        stripe.return_value = dict(id=sid, url=url, livemode=False)
        for frequency, mode in [('once', 'payment'), ('monthly', 'subscription')]:
            self.assertEqual(self.checkout(frequency=frequency).json(), {'url': url})
            data = stripe.call_args.kwargs['data']
            self.assertEqual(data['mode'], mode)
            self.assertEqual(data['line_items[0][price_data][unit_amount]'], '405')
            self.assertEqual(data.get('line_items[0][price_data][recurring][interval]'),
                             'month' if mode == 'subscription' else None)
        status = self.base + 'status/?session_id=' + sid
        self.assertEqual(Client(HTTP_HOST=self.host).get(status).status_code, 404)
        stripe.return_value = dict(id=sid, livemode=False, currency='eur', metadata={
            'purpose': 'graviquest_staging_donation'}, status='complete', payment_status='paid')
        self.assertEqual(self.client.get(status).json(), {'paid': True})
        stripe.return_value['livemode'] = True
        self.assertEqual(self.client.get(status).status_code, 503)
        stripe.return_value = dict(id=sid, livemode=False, url='https://checkout.stripe.com.example.org/')
        self.assertEqual(self.checkout().status_code, 503)
