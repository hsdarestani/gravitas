import unittest

import openedx_import_provisioner as provisioner


class ProvisionerTests(unittest.TestCase):
    def test_native_programs_compile(self):
        compile(provisioner.PROGRAM, '<native CMS provisioner>', 'exec')
        compile(provisioner.LEGACY_DIAGNOSTIC, '<native CMS diagnostic>', 'exec')

    def test_only_new_private_keys_are_accepted(self):
        key = 'course-v1:GraviQuestStaging+Science+Import' + 'a' * 32
        payload = {'action': 'provision', 'key': key, 'title': 'Evidence'}
        self.assertEqual(provisioner.validate(payload)['privacy'], {
            'catalog_visibility': 'none', 'course_visibility': 'private',
            'invitation_only': True, 'allow_public_wiki_access': False,
        })
        for update in (
            {'key': 'course-v1:GraviQuest+Science+Run'},
            {'key': 'course-v1:GraviQuestStaging+OLXAcceptance+QA20261216'},
            {'key': key + '/../../etc/passwd'},
            {'action': 'delete'}, {'title': 'X\nY'}, {'author': 'admin'},
        ):
            with self.assertRaises(ValueError):
                provisioner.validate({**payload, **update})
