"""Staging compatibility for 0146_annotation_forum_votes."""
from importlib import import_module

Canonical = import_module("core.migrations.0152_annotation_forum_votes").Migration


class Migration(Canonical):
    replaces = [('core', '0146_annotation_forum_votes')]
