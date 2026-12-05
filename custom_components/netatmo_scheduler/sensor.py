"""Sensor platform for Netatmo Scheduler."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, MODE_UNCONFIGURED
from .reconciler import NetatmoReconciler
from .store import SchedulerStore


def _slug_from_entity_id(entity_id: str) -> str:
    """Extract object_id from climate.<object_id>."""
    return entity_id.split(".", 1)[1] if "." in entity_id else entity_id


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Netatmo Scheduler status sensors."""
    data = hass.data[DOMAIN][entry.entry_id]
    store: SchedulerStore = data["store"]
    reconciler: NetatmoReconciler = data["reconciler"]
    entities: list[str] = data["entities"]

    async_add_entities(
        [
            NetatmoSchedulerStatusSensor(hass, store, reconciler, eid)
            for eid in entities
        ]
    )


class NetatmoSchedulerStatusSensor(SensorEntity):
    """Status sensor exposing schedule, override, and sync attributes for a valve."""

    _attr_has_entity_name = False
    _attr_icon = "mdi:thermostat-auto"

    def __init__(
        self,
        hass: HomeAssistant,
        store: SchedulerStore,
        reconciler: NetatmoReconciler,
        target_entity_id: str,
    ) -> None:
        """Initialize the sensor."""
        self.hass = hass
        self._store = store
        self._reconciler = reconciler
        self._target_entity_id = target_entity_id
        slug = _slug_from_entity_id(target_entity_id)
        self._attr_unique_id = f"{DOMAIN}_{slug}_scheduler_status"
        self._attr_name = f"{slug.replace('_', ' ').title()} Scheduler Status"

    async def async_added_to_hass(self) -> None:
        """Subscribe to reconciler updates."""
        @callback
        def _on_update(entity_id: str) -> None:
            if entity_id == self._target_entity_id:
                self.async_write_ha_state()

        self.async_on_remove(self._reconciler.add_listener(_on_update))

    @property
    def native_value(self) -> str:
        """Return the current active mode."""
        runtime = self._reconciler.get_runtime(self._target_entity_id)
        if runtime.expected is not None:
            return runtime.expected.mode
        return MODE_UNCONFIGURED

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return full schedule, override, and reconciliation metadata for the card."""
        cfg = self._store.get_valve(self._target_entity_id)
        runtime = self._reconciler.get_runtime(self._target_entity_id)
        expected = runtime.expected

        override_info: dict[str, Any] | None = None
        if cfg.override is not None:
            override_info = {
                "temperature": cfg.override.temperature,
                "start_at": cfg.override.start_at.isoformat(),
                "end_at": cfg.override.end_at.isoformat(),
                "remaining_seconds": expected.override_remaining_seconds if expected else None,
                "pending_in_seconds": expected.pending_in_seconds if expected else None,
            }

        return {
            "target_entity_id": self._target_entity_id,
            "enabled": cfg.enabled,
            "expected_temperature": expected.target_temperature if expected else None,
            "compensated_setpoint": runtime.compensated_setpoint,
            "current_temperature": runtime.current_temperature,
            "external_sensor_id": cfg.external_sensor_id,
            "actual_temperature": runtime.valve_target_temperature,
            "sync_status": runtime.sync_status,
            "last_reconciled_at": (
                runtime.last_reconciled_at.isoformat() if runtime.last_reconciled_at else None
            ),
            "next_change_at": (
                expected.next_change_at.isoformat()
                if expected and expected.next_change_at
                else None
            ),
            "default_override": {
                "temperature": cfg.default_override_temp,
                "duration_minutes": cfg.default_override_duration,
                "delay_minutes": cfg.default_override_delay,
            },
            "away_mode": {
                "enabled": self._store.away_enabled,
                "temperature": self._store.away_temperature,
            },
            "slots": [s.to_dict() for s in cfg.slots],
            "override": override_info,
        }
