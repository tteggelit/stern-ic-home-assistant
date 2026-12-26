"""Shared entity code for Stern Insider Connected."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import SternInsiderConnectedCoordinator
from .models import Machine


@callback
def async_add_machine_entities(
    entry: ConfigEntry,
    coordinator: SternInsiderConnectedCoordinator,
    async_add_entities: AddEntitiesCallback,
    create_entities: Callable[[Machine], Iterable[Entity]],
) -> None:
    """Add entities for every machine, including any registered later."""
    known_machine_ids: set[str] = set()

    @callback
    def async_check_new_machines() -> None:
        """Add entities for machines not seen before."""
        entities: list[Entity] = []
        for machine in coordinator.data.values():
            if machine.machine_id not in known_machine_ids:
                known_machine_ids.add(machine.machine_id)
                entities.extend(create_entities(machine))
        if entities:
            async_add_entities(entities)

    async_check_new_machines()
    entry.async_on_unload(coordinator.async_add_listener(async_check_new_machines))


class SternMachineEntity(CoordinatorEntity[SternInsiderConnectedCoordinator]):
    """Base class for an entity belonging to a pinball machine."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: SternInsiderConnectedCoordinator, machine: Machine, key: str
    ) -> None:
        """Initialise the entity."""
        super().__init__(coordinator)
        self._machine_id = machine.machine_id
        self._attr_unique_id = f"{machine.machine_id}_{key}"
        # Each machine is a device
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, machine.machine_id)},
            name=machine.name,
            manufacturer="Stern Pinball",
            model=machine.game_title,
        )

    @property
    def _machine(self) -> Machine | None:
        """Get the current machine data."""
        if self.coordinator.data:
            return self.coordinator.data.get(self._machine_id)
        return None
