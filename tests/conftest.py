"""Shared fixtures.

Run from the repository's root:
pip install pytest-homeassistant-custom-component && python -m pytest --asyncio-mode=auto tests
"""

from pathlib import Path
import sys
from types import ModuleType

import pytest

# The integration of this repository, in place of the test package's own custom components.
_components = ModuleType("custom_components")
_components.__path__ = [str(Path(__file__).parent.parent / "custom_components")]
sys.modules["custom_components"] = _components


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations):
    """Load the integration from this repository."""
