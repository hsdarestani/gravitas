"""Load the canonical Core graph with only the QA history overrides first."""
from core import migrations as canonical

# The migration loader enumerates modules on this package's path. Python
# resolves local wrappers first and uses the canonical file for all others.
__path__ = [*__path__, *canonical.__path__]
