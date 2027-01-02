import unittest
from studio_callback import CALLBACK, CHECK, classify


class Callback(unittest.TestCase):
    def test_existing_or_ambiguous_never_written(self):
        for value in ('', CALLBACK, 'https://other.invalid/', CALLBACK + 'other'):
            self.assertNotEqual(classify(value, False, False), 'missing_exact_callback')
        self.assertEqual(classify(CALLBACK, True, True), 'already_allowed')
        self.assertEqual(classify(CALLBACK, True, False), 'validator_mismatch')

    def test_exact_host_and_path(self):
        for value in (CALLBACK.rstrip('/'), CALLBACK.replace('https:', 'http:')):
            self.assertEqual(classify(value, False, False), 'missing_exact_callback')
            self.assertEqual(classify(value + ' https://other.invalid/', False, False), 'unexpected_registration')
        compile(CHECK, '<tutor>', 'exec')
