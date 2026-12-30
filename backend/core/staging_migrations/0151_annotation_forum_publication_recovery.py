"""Staging compatibility for 0145_annotation_forum_publication_recovery."""
from importlib import import_module

Canonical = import_module("core.migrations.0151_annotation_forum_publication_recovery").Migration


class Migration(Canonical):
    replaces = [('core', '0145_annotation_forum_publication_recovery')]
