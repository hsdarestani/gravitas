"""Staging compatibility for 0135_pulsar_feedback."""
from importlib import import_module

Canonical = import_module("core.migrations.0115_pulsar_feedback").Migration


class Migration(Canonical):
    replaces = [('core', '0135_pulsar_feedback')]
