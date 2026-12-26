"""Tests for the config flow, setup and coordinator."""

from __future__ import annotations

from collections.abc import Generator
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import SOURCE_REAUTH, SOURCE_USER, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.stern_insider_connected.api import (
    SternAuthenticationError,
    SternConnectionError,
    SternInsiderConnectedAPI,
)
from custom_components.stern_insider_connected.const import (
    CONF_REFRESH_TOKEN,
    CONF_SCAN_INTERVAL,
    DOMAIN,
)
from custom_components.stern_insider_connected.models import HighScore, Machine

API = "custom_components.stern_insider_connected.api.SternInsiderConnectedAPI"


@pytest.fixture(autouse=True)
def integration(hass: HomeAssistant, enable_custom_integrations: None) -> None:  # noqa: ARG001
    """Enable the integration without starting the frontend."""
    hass.config.components.update({"frontend", "http", "lovelace"})
    hass.http = AsyncMock()


@pytest.fixture
def authenticate(
    mock_machines: list[Machine], mock_high_scores: list[HighScore]
) -> Generator[AsyncMock]:
    """Mock Stern, replacing the refresh token on every sign-in."""

    async def _authenticate(self: SternInsiderConnectedAPI) -> None:
        if not self._refresh_token:
            raise SternAuthenticationError("missing")
        self._refresh_token += "+"
        self._account_id = "account-1"
        if self._on_refresh_token:
            self._on_refresh_token(self._refresh_token)

    async def _get_machines(self: SternInsiderConnectedAPI) -> list[Machine]:
        await self.authenticate()
        return mock_machines

    with (
        patch(f"{API}.authenticate", autospec=True, side_effect=_authenticate) as mock,
        patch(f"{API}.get_machines", autospec=True, side_effect=_get_machines),
        patch(f"{API}.get_high_scores", return_value=mock_high_scores),
    ):
        yield mock


def _entry(hass: HomeAssistant, **kwargs: object) -> MockConfigEntry:
    """Add a config entry."""
    defaults = {"version": 2, "unique_id": "account-1", "data": {CONF_REFRESH_TOKEN: "old"}}
    entry = MockConfigEntry(domain=DOMAIN, **{**defaults, **kwargs})
    entry.add_to_hass(hass)
    return entry


async def _submit(hass: HomeAssistant, flow_id: str, token: str = "new") -> dict:
    """Submit a token to a flow."""
    result = await hass.config_entries.flow.async_configure(flow_id, {CONF_REFRESH_TOKEN: token})
    await hass.async_block_till_done()
    return result


async def test_user_flow(hass: HomeAssistant, authenticate: AsyncMock) -> None:  # noqa: ARG001
    """Test setup stores the replacement token and creates sensors."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM

    result = await _submit(hass, result["flow_id"], ' "new"\n')

    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    assert entry.unique_id == "account-1"
    assert entry.state is ConfigEntryState.LOADED
    # Once for the flow, once for the first poll.
    assert entry.data == {CONF_REFRESH_TOKEN: "new++"}
    assert len(hass.states.async_all("sensor")) == 10


@pytest.mark.parametrize(
    ("error", "key"),
    [
        (SternAuthenticationError("no"), "invalid_auth"),
        (SternConnectionError("the reason"), "cannot_connect"),
        (RuntimeError("bug"), "unknown"),
    ],
)
async def test_user_flow_errors(
    hass: HomeAssistant,
    authenticate: AsyncMock,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
    key: str,
) -> None:
    """Test failures are shown, logged and can be retried."""
    working = authenticate.side_effect
    authenticate.side_effect = error
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await _submit(hass, result["flow_id"])
    assert result["errors"] == {"base": key}
    assert str(error) in caplog.text

    authenticate.side_effect = working
    result = await _submit(hass, result["flow_id"])
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_flow_already_configured(
    hass: HomeAssistant,
    authenticate: AsyncMock,  # noqa: ARG001
) -> None:
    """Test the same account cannot be added twice."""
    _entry(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await _submit(hass, result["flow_id"])
    assert result["reason"] == "already_configured"


async def test_polling_saves_token_without_reloading(
    hass: HomeAssistant,
    authenticate: AsyncMock,  # noqa: ARG001
) -> None:
    """Test each replacement token is saved and does not reload the entry."""
    entry = _entry(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    coordinator = hass.data[DOMAIN][entry.entry_id]

    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert entry.data == {CONF_REFRESH_TOKEN: "old++"}
    assert hass.data[DOMAIN][entry.entry_id] is coordinator


async def test_version_1_migrates_and_reauthenticates(
    hass: HomeAssistant,
    authenticate: AsyncMock,  # noqa: ARG001
) -> None:
    """Test old entries drop the password and ask for a new sign-in."""
    entry = _entry(
        hass, version=1, unique_id="someone", data={"username": "someone", "password": "secret"}
    )
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.version == 2
    assert entry.data == {}
    assert entry.state is ConfigEntryState.SETUP_ERROR
    [flow] = hass.config_entries.flow.async_progress()
    assert flow["context"]["source"] == SOURCE_REAUTH

    result = await _submit(hass, flow["flow_id"])

    assert result["reason"] == "reauth_successful"
    assert entry.unique_id == "account-1"
    assert entry.state is ConfigEntryState.LOADED


async def test_reauth_wrong_account(
    hass: HomeAssistant,
    authenticate: AsyncMock,  # noqa: ARG001
) -> None:
    """Test signing in to another account leaves the entry unchanged."""
    entry = _entry(hass, unique_id="account-2")
    result = await entry.start_reauth_flow(hass)
    result = await _submit(hass, result["flow_id"])
    assert result["reason"] == "wrong_account"
    assert entry.data == {CONF_REFRESH_TOKEN: "old"}


async def test_options_flow_reloads(
    hass: HomeAssistant,
    authenticate: AsyncMock,  # noqa: ARG001
) -> None:
    """Test changing the interval reloads the entry with it."""
    entry = _entry(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    before = hass.data[DOMAIN][entry.entry_id]

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_SCAN_INTERVAL: 60}
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    after = hass.data[DOMAIN][entry.entry_id]
    assert after is not before
    assert after.update_interval.total_seconds() == 3600
