"""Binary sensor platform for Netatmo Scheduler."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, SYNC_SYNCED
from .reconciler import NetatmoReconciler


def _slug_from_entity_id(entity_id: str) -> str:
    """Extract object_id from climate.<object_id>."""
    return entity_id.split(".", 1)[1] if "." in entity_id else entity_id


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Netatmo Scheduler sync binary sensors."""
    data = hass.data[DOMAIN][entry.entry_id]
    reconciler: NetatmoReconciler = data["reconciler"]
    entities: list[str] = data["entities"]

    async_add_entities(
        [NetatmoSchedulerInSyncSensor(reconciler, eid) for eid in entities]
    )


class NetatmoSchedulerInSyncSensor(BinarySensorEntity):
    """Binary sensor indicating whether the Netatmo valve is in sync with HA."""

    _attr_has_entity_name = False
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, reconciler: NetatmoReconciler, target_entity_id: str) -> None:
        """Initialize binary sensor."""
        self._reconciler = reconciler
        self._target_entity_id = target_entity_id
        slug = _slug_from_entity_id(target_entity_id)
        self._attr_unique_id = f"{DOMAIN}_{slug}_in_sync"
        self._attr_name = f"{slug.replace('_', ' ').title()} Scheduler In Sync"

    async def async_added_to_hass(self) -> None:
        """Subscribe to reconciler updates."""
        @callback
        def _on_update(entity_id: str) -> None:
            if entity_id == self._target_entity_id:
                self.async_write_ha_state()

        self.async_on_remove(self._reconciler.add_listener(_on_update))

    @property
    def is_on(self) -> bool:
        """Return True if the valve is synced with HA's expected state."""
        runtime = self._reconciler.get_runtime(self._target_entity_id)
        return runtime.sync_status == SYNC_SYNCED
