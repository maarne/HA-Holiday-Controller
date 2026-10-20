"""Keep routine-scoped entities in sync with live editor additions/deletions."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import DeviceInfo, Entity
from homeassistant.helpers.entity_platform import async_get_current_platform
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DATA_ENTITY_MANAGERS, DOMAIN
from .models import Routine
from .parsers import stored_routine_id

if TYPE_CHECKING:
    from .coordinator import HolidayControllerCoordinator


class RoutineEntity(CoordinatorEntity["HolidayControllerCoordinator"]):
    """Common identity and live naming for routine-scoped sensors."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: HolidayControllerCoordinator,
        entry: ConfigEntry,
        routine: Routine,
        kind: str,
        suffix: str,
    ) -> None:
        super().__init__(coordinator)
        self._routine_id = routine.id
        self._routine_name = routine.name
        self._suffix = suffix
        unique_id = f"{entry.entry_id}_routine_{routine.id.lower()}_{kind}"
        # Keep legacy busy-sensor identities too, while treating ID casing as
        # insignificant across editor saves and entry reloads.
        registry = er.async_get(coordinator.hass)
        domain = "binary_sensor" if kind == "busy" else "sensor"
        self._attr_unique_id = next(
            (
                record.unique_id
                for record in er.async_entries_for_config_entry(
                    registry, entry.entry_id
                )
                if record.domain == domain
                and record.platform == DOMAIN
                and record.unique_id.lower() == unique_id.lower()
            ),
            unique_id,
        )
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)}, name="Holiday Automation Controller"
        )

    @property
    def routine(self) -> Routine | None:
        return next(
            (
                routine
                for routine in (self.coordinator.data or {}).get("routines", [])
                if routine.id.lower() == self._routine_id.lower()
            ),
            None,
        )

    @property
    def routine_id(self) -> str:
        return routine.id if (routine := self.routine) else self._routine_id

    @property
    def name(self) -> str:
        name = routine.name if (routine := self.routine) else self._routine_name
        return f"{name} {self._suffix}"

    @property
    def available(self) -> bool:
        return super().available and self.routine is not None


async def async_setup_routine_entities(
    hass: HomeAssistant, entry: ConfigEntry, factory: Callable[[Routine], list[Entity]]
) -> None:
    """Register one platform's manager and await its initial entity additions."""
    manager = RoutineEntityManager(hass, entry, factory)
    hass.data[DOMAIN].setdefault(DATA_ENTITY_MANAGERS, []).append(manager)
    entry.async_on_unload(manager.close)
    await manager.async_sync()


class RoutineEntityManager:
    """Serialize asynchronous platform adds/removes against coordinator edits."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        factory: Callable[[Routine], list[Entity]],
    ) -> None:
        self.hass, self.entry, self.factory = hass, entry, factory
        self.coordinator = hass.data[DOMAIN][entry.entry_id]
        self.platform = async_get_current_platform()
        self._entities: dict[str, list[Entity]] = {}
        self._lock = asyncio.Lock()
        self._tasks: set[asyncio.Task] = set()
        self._closing = False
        self._unsub = self.coordinator.async_add_listener(self._changed)

    @callback
    def _changed(self) -> None:
        if self._closing:
            return
        task = self.hass.async_create_task(self.async_sync())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def async_sync(self) -> None:
        async with self._lock:
            if self._closing:
                return
            data = self.coordinator.data or {}
            routines = {
                routine.id.lower(): routine for routine in data.get("routines", [])
            }
            # Invalid-but-still-stored definitions retain entity customizations.
            stored_ids = {
                key.lower()
                for item in (data.get("stored") or {}).get("routines") or []
                if (key := stored_routine_id(item))
            }
            registry = er.async_get(self.hass)
            for key in set(self._entities) - stored_ids:
                for entity in self._entities.pop(key):
                    if self.platform.entities.get(entity.entity_id) is entity:
                        await entity.async_remove(force_remove=True)
                    entity_id = registry.async_get_entity_id(
                        self.platform.domain, DOMAIN, entity.unique_id
                    )
                    if (
                        entity_id
                        and (record := registry.async_get(entity_id))
                        and record.config_entry_id == self.entry.entry_id
                    ):
                        registry.async_remove(entity_id)
            for key in routines.keys() - self._entities.keys():
                entities = self.factory(routines[key])
                self._entities[key] = entities
                await self.platform.async_add_entities(entities)

    @callback
    def close(self) -> None:
        if not self._closing:
            self._closing = True
            self._unsub()

    async def async_shutdown(self) -> None:
        """Stop creating entities before HA starts unloading their platforms."""
        self.close()
        if self._tasks:
            await asyncio.gather(*self._tasks)
