"""Tutor v22 plugin. The external read-only directory is private to the LMS."""

from tutor import hooks

hooks.Filters.ENV_PATCHES.add_item(
    (
        "openedx-lms-production-settings",
        """
import sys
import json
sys.path.insert(0, '/openedx/gq-identity')
import graviquest_identity
with open('/openedx/gq-identity/config.json', encoding='utf-8') as config:
    graviquest_identity.configure(globals(), **json.load(config))
""",
    )
)
