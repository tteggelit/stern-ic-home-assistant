"""Binary sensor platform for Stern Insider Connected."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import SternInsiderConnectedCoordinator
from .entity import SternMachineEntity, async_add_machine_entities
from .models import Machine


@dataclass(frozen=True, kw_only=True)
class SternBinarySensorDescription(BinarySensorEntityDescription):
    """Describes a machine binary sensor."""

    value_fn: Callable[[Machine], bool | None]


BINARY_SENSORS = (
    SternBinarySensorDescription(
        key="online",
        translation_key="online",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        value_fn=lambda machine: machine.online,
    ),
    SternBinarySensorDescription(
        key="out_of_service",
        translation_key="out_of_service",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value_fn=lambda machine: machine.out_of_service,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Stern Insider Connected binary sensors from a config entry."""
    coordinator: SternInsiderConnectedCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_machine_entities(
        entry,
        coordinator,
        async_add_entities,
        lambda machine: [
            SternBinarySensor(coordinator, machine, description) for description in BINARY_SENSORS
        ],
    )


class SternBinarySensor(SternMachineEntity, BinarySensorEntity):
    """Binary sensor describing a pinball machine."""

    entity_description: SternBinarySensorDescription

    def __init__(
        self,
        coordinator: SternInsiderConnectedCoordinator,
        machine: Machine,
        description: SternBinarySensorDescription,
    ) -> None:
        """Initialise the binary sensor."""
        super().__init__(coordinator, machine, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """Return the state of the binary sensor."""
        machine = self._machine
        return self.entity_description.value_fn(machine) if machine else None
