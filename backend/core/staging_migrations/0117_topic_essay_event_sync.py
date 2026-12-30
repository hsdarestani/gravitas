"""Staging compatibility for 0144_topic_essay_event_sync."""
from importlib import import_module

Canonical = import_module("core.migrations.0117_topic_essay_event_sync").Migration


class Migration(Canonical):
    replaces = [('core', '0144_topic_essay_event_sync')]
    # Already installed before the budget model was introduced to Staging.
    dependencies = [('core', '0115_pulsar_feedback')]
