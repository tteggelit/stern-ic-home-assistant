"""Data update coordinator for Stern Insider Connected."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    SternAPIError,
    SternAuthenticationError,
    SternConnectionError,
    SternInsiderConnectedAPI,
)
from .const import (
    CONF_REFRESH_TOKEN,
    CONF_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    EVENT_NEW_HIGH_SCORE,
)
from .models import HighScore, Machine

_LOGGER = logging.getLogger(__name__)


class SternInsiderConnectedCoordinator(DataUpdateCoordinator[dict[str, Machine]]):
    """Coordinator for fetching Stern Insider Connected data."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialise the coordinator."""
        self.entry = entry
        self._api: SternInsiderConnectedAPI | None = None
        self._previous_scores: dict[str, set[str]] = {}  # machine_id -> score IDs

        # Get scan interval from options or use default
        scan_interval = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)

        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(minutes=scan_interval),
        )

    @property
    def api(self) -> SternInsiderConnectedAPI:
        """Get the API client, creating it if necessary."""
        if self._api is None:
            self._api = SternInsiderConnectedAPI(
                refresh_token=self.entry.data.get(CONF_REFRESH_TOKEN, ""),
                session=async_create_clientsession(
                    self.hass, cookie_jar=aiohttp.DummyCookieJar()
                ),
                on_refresh_token=self._store_refresh_token,
            )
        return self._api

    @callback
    def _store_refresh_token(self, refresh_token: str) -> None:
        """Save a replacement refresh token so it survives a restart."""
        self.hass.config_entries.async_update_entry(
            self.entry,
            data={**self.entry.data, CONF_REFRESH_TOKEN: refresh_token},
        )

    async def _async_update_data(self) -> dict[str, Machine]:
        """Fetch data from the Stern API."""
        try:
            machines = await self.api.get_machines()

            # Fetch high scores for each machine
            result: dict[str, Machine] = {}
            avatars: dict[int, dict[str, str]] = {}  # location_id -> avatars
            for machine in machines:
                await self._async_add_details(machine)
                try:
                    high_scores = await self.api.get_high_scores(machine.machine_id)
                    await self._async_add_avatars(machine, high_scores, avatars)
                    machine.high_scores = high_scores
                    result[machine.machine_id] = machine

                    # Check for new high scores and fire events
                    self._check_new_scores(machine, high_scores)
                except SternAPIError as err:
                    _LOGGER.warning(
                        "Failed to fetch high scores for %s: %s",
                        machine.name,
                        err,
                    )
                    result[machine.machine_id] = machine

            return result

        except SternAuthenticationError as err:
            raise ConfigEntryAuthFailed(
                "Authentication failed - please re-authenticate"
            ) from err
        except SternConnectionError as err:
            raise UpdateFailed(f"Failed to connect to Stern API: {err}") from err
        except SternAPIError as err:
            raise UpdateFailed(f"Error fetching data: {err}") from err

    async def _async_add_details(self, machine: Machine) -> None:
        """Add extra details to a machine, leaving them unknown on failure."""
        try:
            machine.details = await self.api.get_machine_details(machine.machine_id)
        except SternAPIError as err:
            _LOGGER.debug("Failed to fetch details for %s: %s", machine.name, err)

    async def _async_add_avatars(
        self,
        machine: Machine,
        high_scores: list[HighScore],
        avatars: dict[int, dict[str, str]],
    ) -> None:
        """Fill in missing avatars from the players at the machine's location."""
        location_id = machine.location_id
        if location_id is None:
            return
        if location_id not in avatars:
            avatars[location_id] = {}
            try:
                avatars[location_id] = await self.api.get_avatars(location_id)
            except SternAPIError as err:
                _LOGGER.debug("Failed to fetch avatars for %s: %s", machine.name, err)
        for score in high_scores:
            score.avatar_url = score.avatar_url or avatars[location_id].get(score.player_username)

    def _check_new_scores(self, machine: Machine, high_scores: list[HighScore]) -> None:
        """Check for new high scores and fire events."""
        machine_id = machine.machine_id
        previous = self._previous_scores.get(machine_id)

        # An empty list may be a glitch, so keep comparing with the last scores.
        if not high_scores and previous:
            return

        for score in high_scores:
            # There is nothing to compare with on the first update
            if previous is not None and score.score_id not in previous:
                _LOGGER.info(
                    "New high score detected: %s scored %d on %s (rank %d)",
                    score.player_name,
                    score.score,
                    machine.name,
                    score.rank,
                )
                self._fire_new_score_event(machine, score, is_new_entry=True)

        # Update stored scores for next comparison
        self._previous_scores[machine_id] = {score.score_id for score in high_scores}

    def _fire_new_score_event(
        self, machine: Machine, score: HighScore, is_new_entry: bool
    ) -> None:
        """Fire an event for a new high score."""
        event_data: dict[str, Any] = {
            "machine_id": machine.machine_id,
            "machine_name": machine.name,
            "score": score.score,
            "rank": score.rank,
            "player_name": score.player_name,
            "player_username": score.player_username,
            "player_initials": score.player_initials,
            "is_new_entry": is_new_entry,
        }

        self.hass.bus.async_fire(EVENT_NEW_HIGH_SCORE, event_data)
