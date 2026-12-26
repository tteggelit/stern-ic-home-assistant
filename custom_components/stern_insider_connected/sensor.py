"""Sensor platform for Stern Insider Connected."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, HIGH_SCORE_COUNT, HIGH_SCORE_NAMES
from .coordinator import SternInsiderConnectedCoordinator
from .entity import SternMachineEntity, async_add_machine_entities
from .models import Machine

MAX_ALERT_ATTRIBUTES = 5


def _tech_alert_attributes(machine: Machine) -> dict[str, Any]:
    """Return the latest tech alerts."""
    alerts = machine.details.recent_tech_alerts
    latest = sorted(alerts, key=lambda alert: alert.date or "", reverse=True)
    return {
        "alerts_last_7_days": len(alerts),
        "recent_alerts": [
            {"name": alert.name, "message": alert.message, "date": alert.date}
            for alert in latest[:MAX_ALERT_ATTRIBUTES]
        ],
    }


@dataclass(frozen=True, kw_only=True)
class SternSensorDescription(SensorEntityDescription):
    """Describes a machine sensor."""

    value_fn: Callable[[Machine], datetime | int | str | None]
    attributes_fn: Callable[[Machine], dict[str, Any]] | None = None


MACHINE_SENSORS = (
    SternSensorDescription(
        key="last_played",
        translation_key="last_played",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda machine: machine.last_played,
    ),
    SternSensorDescription(
        key="tech_alerts",
        translation_key="tech_alerts",
        icon="mdi:wrench-clock",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda machine: machine.details.active_tech_alerts,
        attributes_fn=_tech_alert_attributes,
    ),
    SternSensorDescription(
        key="code_version",
        translation_key="code_version",
        icon="mdi:chip",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda machine: machine.details.code_version,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Stern Insider Connected sensors from a config entry."""
    coordinator: SternInsiderConnectedCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_machine_entities(
        entry,
        coordinator,
        async_add_entities,
        lambda machine: [
            *(
                SternHighScoreSensor(coordinator, machine, rank)
                for rank in range(1, HIGH_SCORE_COUNT + 1)
            ),
            *(
                SternMachineSensor(coordinator, machine, description)
                for description in MACHINE_SENSORS
            ),
        ],
    )


class SternMachineSensor(SternMachineEntity, SensorEntity):
    """Sensor describing a pinball machine."""

    _unrecorded_attributes = frozenset({"recent_alerts"})
    entity_description: SternSensorDescription

    def __init__(
        self,
        coordinator: SternInsiderConnectedCoordinator,
        machine: Machine,
        description: SternSensorDescription,
    ) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator, machine, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> datetime | int | str | None:
        """Return the state of the sensor."""
        machine = self._machine
        return self.entity_description.value_fn(machine) if machine else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return additional attributes."""
        machine = self._machine
        if machine is None or self.entity_description.attributes_fn is None:
            return None
        return self.entity_description.attributes_fn(machine)


class SternHighScoreSensor(SternMachineEntity, SensorEntity):
    """Sensor representing a high score on a pinball machine."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:trophy"

    def __init__(
        self,
        coordinator: SternInsiderConnectedCoordinator,
        machine: Machine,
        rank: int,
    ) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator, machine, f"high_score_{rank}")
        self._rank = rank
        self._rank_name = HIGH_SCORE_NAMES[rank]

    @property
    def name(self) -> str:
        """Return the name of the sensor."""
        return self._rank_name

    @property
    def native_value(self) -> int | None:
        """Return the score as the sensor value."""
        machine = self._machine
        if not machine or not machine.high_scores:
            return None

        for score in machine.high_scores:
            if score.rank == self._rank:
                return score.score
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional attributes."""
        machine = self._machine
        if not machine:
            return {}

        attrs: dict[str, Any] = {
            "rank": self._rank,
            "machine_name": machine.name,
            "machine_id": machine.machine_id,
            "game_title": machine.game_title,
            "square_logo_url": machine.square_logo_url,
            "variable_width_logo_url": machine.variable_width_logo_url,
            "backglass_image_url": machine.backglass_image_url,
            "background_image_url": machine.background_image_url,
            "gradient_start": machine.gradient_start,
            "gradient_stop": machine.gradient_stop,
        }

        # Find the specific high score for this rank
        for score in machine.high_scores:
            if score.rank == self._rank:
                attrs.update({
                    "player_name": score.player_name,
                    "player_username": score.player_username,
                    "player_initials": score.player_initials,
                    "avatar_url": score.avatar_url,
                })
                break

        return attrs
