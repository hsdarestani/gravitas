"""Staging compatibility for the additive budget and Notes migrations."""
from importlib import import_module

Canonical = import_module("core.migrations.0153_studio_note_source").Migration


class Migration(Canonical):
    # Still require the real budget migration, after the historical graph.
    dependencies = [*Canonical.dependencies, ('core', '0116_pulsar_production_budget')]
