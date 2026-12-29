"""Staging compatibility for 0133_pulsar_observation."""
from importlib import import_module

Canonical = import_module("core.migrations.0114_pulsar_observation").Migration


class Migration(Canonical):
    replaces = [('core', '0133_pulsar_observation')]
