from unittest.mock import patch

import pytest


@pytest.fixture(autouse=True)
def _integration(recorder_mock, enable_custom_integrations, enable_bluetooth):
    """Real recorder, to check the statistics; no scale around."""
    with patch(
        "homeassistant.components.bluetooth.async_current_scanners", return_value=[], create=True
    ):
        yield
