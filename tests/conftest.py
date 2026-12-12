"""Shared fixtures for the Epson Printer tests."""

from __future__ import annotations

from unittest.mock import patch

import pytest

pytest_plugins = "pytest_homeassistant_custom_component"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Make custom_components/ importable in every test."""
    yield


@pytest.fixture(autouse=True)
def mock_zeroconf_component():
    """The manifest depends on ``zeroconf``; stub its setup (it opens sockets)."""
    with patch("homeassistant.components.zeroconf.async_setup", return_value=True):
        yield
