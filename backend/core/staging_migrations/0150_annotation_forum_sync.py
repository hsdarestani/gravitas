"""Staging compatibility for 0144_annotation_forum_sync."""
from importlib import import_module

Canonical = import_module("core.migrations.0150_annotation_forum_sync").Migration


class Migration(Canonical):
    replaces = [('core', '0144_annotation_forum_sync')]
