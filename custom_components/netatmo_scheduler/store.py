"""Persistent storage for Netatmo Scheduler."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import (
    DEFAULT_AWAY_TEMP,
    DEFAULT_OVERRIDE_DELAY,
    DEFAULT_OVERRIDE_DURATION,
    DEFAULT_OVERRIDE_TEMP,
    STORAGE_KEY,
    STORAGE_VERSION,
)
from .schedule import OverrideSpec, ScheduleSlot, clamp_temp


@dataclass
class ValveConfig:
    """Persisted configuration and schedule state for a single climate entity."""

    entity_id: str
    enabled: bool = True
    external_sensor_id: str | None = None
    default_override_temp: float = DEFAULT_OVERRIDE_TEMP
    default_override_duration: int = DEFAULT_OVERRIDE_DURATION
    default_override_delay: int = DEFAULT_OVERRIDE_DELAY
    slots: list[ScheduleSlot] = field(default_factory=list)
    override: OverrideSpec | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize to JSON-compatible dict."""
        return {
            "entity_id": self.entity_id,
            "enabled": self.enabled,
            "external_sensor_id": self.external_sensor_id,
            "default_override_temp": self.default_override_temp,
            "default_override_duration": self.default_override_duration,
            "default_override_delay": self.default_override_delay,
            "slots": [s.to_dict() for s in self.slots],
            "override": self.override.to_dict() if self.override else None,
        }

    @classmethod
    def from_dict(cls, entity_id: str, data: dict[str, Any]) -> ValveConfig:
        """Deserialize from dict."""
        raw_slots = data.get("slots", [])
        slots = [ScheduleSlot.from_dict(item) for item in raw_slots]
        slots.sort(key=lambda s: (s.as_time.hour, s.as_time.minute))
        raw_override = data.get("override")
        override = OverrideSpec.from_dict(raw_override) if raw_override else None
        return cls(
            entity_id=entity_id,
            enabled=bool(data.get("enabled", True)),
            external_sensor_id=data.get("external_sensor_id") or None,
            default_override_temp=clamp_temp(
                float(data.get("default_override_temp", DEFAULT_OVERRIDE_TEMP))
            ),
            default_override_duration=max(
                1, int(data.get("default_override_duration", DEFAULT_OVERRIDE_DURATION))
            ),
            default_override_delay=max(
                0, int(data.get("default_override_delay", DEFAULT_OVERRIDE_DELAY))
            ),
            slots=slots,
            override=override,
        )


class SchedulerStore:
    """Manages persisted ValveConfig entries via HA Store."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize the store."""
        self._hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self._valves: dict[str, ValveConfig] = {}
        self.away_enabled: bool = False
        self.away_temperature: float = DEFAULT_AWAY_TEMP

    async def async_load(self, managed_entities: list[str]) -> None:
        """Load persisted data and ensure all managed entities have an entry."""
        data = await self._store.async_load() or {}
        self.away_enabled = bool(data.get("away_enabled", False))
        self.away_temperature = clamp_temp(
            float(data.get("away_temperature", DEFAULT_AWAY_TEMP))
        )
        raw_valves = data.get("valves", {})
        self._valves = {}
        for entity_id, item in raw_valves.items():
            try:
                self._valves[entity_id] = ValveConfig.from_dict(entity_id, item)
            except (KeyError, ValueError, TypeError):
                self._valves[entity_id] = ValveConfig(entity_id=entity_id)

        changed = False
        for entity_id in managed_entities:
            if entity_id not in self._valves:
                self._valves[entity_id] = ValveConfig(entity_id=entity_id)
                changed = True

        if changed:
            await self.async_save()

    async def async_save(self) -> None:
        """Persist current state to disk."""
        payload = {
            "away_enabled": self.away_enabled,
            "away_temperature": self.away_temperature,
            "valves": {
                entity_id: cfg.to_dict() for entity_id, cfg in self._valves.items()
            },
        }
        await self._store.async_save(payload)

    def ensure_entities(self, managed_entities: list[str]) -> None:
        """Ensure every managed entity exists in the store (does not delete old data)."""
        for entity_id in managed_entities:
            if entity_id not in self._valves:
                self._valves[entity_id] = ValveConfig(entity_id=entity_id)

    def get_valve(self, entity_id: str) -> ValveConfig:
        """Return ValveConfig for entity_id, creating default if missing."""
        if entity_id not in self._valves:
            self._valves[entity_id] = ValveConfig(entity_id=entity_id)
        return self._valves[entity_id]

    def get_all_valves(self) -> dict[str, ValveConfig]:
        """Return all stored valve configs."""
        return self._valves
