"""Unit tests for NetatmoReconciler with mocked Home Assistant core."""

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import types
import unittest

# Build lightweight Home Assistant stubs before importing reconciler/store
TZ = timezone(timedelta(hours=1))


def _install_ha_stubs() -> None:
    ha = types.ModuleType("homeassistant")
    ha_const = types.ModuleType("homeassistant.const")
    ha_const.EVENT_HOMEASSISTANT_STARTED = "homeassistant_started"
    ha_const.STATE_UNAVAILABLE = "unavailable"
    ha_const.STATE_UNKNOWN = "unknown"

    ha_core = types.ModuleType("homeassistant.core")
    ha_core.CALLBACK_TYPE = object
    ha_core.Event = object
    ha_core.HomeAssistant = object
    ha_core.callback = lambda fn: fn

    ha_helpers = types.ModuleType("homeassistant.helpers")
    ha_event = types.ModuleType("homeassistant.helpers.event")
    ha_event.async_track_point_in_time = lambda hass, cb, dt: (lambda: None)
    ha_event.async_track_state_change_event = lambda hass, eids, cb: (lambda: None)
    ha_event.async_track_time_interval = lambda hass, cb, td: (lambda: None)

    ha_storage = types.ModuleType("homeassistant.helpers.storage")

    class _FakeStore:
        def __init__(self, hass, version, key):
            self.data = None

        async def async_load(self):
            return self.data

        async def async_save(self, data):
            self.data = data

    ha_storage.Store = _FakeStore

    ha_util = types.ModuleType("homeassistant.util")
    ha_dt = types.ModuleType("homeassistant.util.dt")
    ha_dt.now = lambda: datetime(2026, 12, 5, 10, 0, tzinfo=TZ)
    ha_dt.utcnow = lambda: datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc)

    sys.modules["homeassistant"] = ha
    sys.modules["homeassistant.const"] = ha_const
    sys.modules["homeassistant.core"] = ha_core
    sys.modules["homeassistant.helpers"] = ha_helpers
    sys.modules["homeassistant.helpers.event"] = ha_event
    sys.modules["homeassistant.helpers.storage"] = ha_storage
    sys.modules["homeassistant.util"] = ha_util
    sys.modules["homeassistant.util.dt"] = ha_dt

    pkg_path = Path(__file__).resolve().parents[1] / "custom_components" / "netatmo_scheduler"
    if "netatmo_scheduler" not in sys.modules:
        pkg = types.ModuleType("netatmo_scheduler")
        pkg.__path__ = [str(pkg_path)]
        sys.modules["netatmo_scheduler"] = pkg


_install_ha_stubs()

from netatmo_scheduler.const import (  # noqa: E402
    MAX_RETRIES,
    SYNC_DISABLED,
    SYNC_MISMATCH_ERROR,
    SYNC_RECONCILING,
    SYNC_SYNCED,
)
from netatmo_scheduler.reconciler import NetatmoReconciler  # noqa: E402
from netatmo_scheduler.schedule import ScheduleSlot  # noqa: E402
from netatmo_scheduler.store import SchedulerStore  # noqa: E402


@dataclass
class FakeState:
    state: str
    attributes: dict = field(default_factory=dict)


class FakeStates:
    def __init__(self) -> None:
        self._states: dict[str, FakeState] = {}

    def set(self, entity_id: str, state: str, attributes: dict | None = None) -> None:
        self._states[entity_id] = FakeState(state=state, attributes=attributes or {})

    def get(self, entity_id: str) -> FakeState | None:
        return self._states.get(entity_id)


class FakeServices:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict]] = []

    async def async_call(self, domain: str, service: str, data: dict, blocking: bool = False) -> None:
        self.calls.append((domain, service, data))


class FakeBus:
    def async_listen_once(self, event_type, cb):
        return lambda: None


class FakeHass:
    def __init__(self) -> None:
        self.states = FakeStates()
        self.services = FakeServices()
        self.bus = FakeBus()
        self.is_running = True

    def async_create_task(self, coro):
        return asyncio.create_task(coro)


class TestReconciler(unittest.IsolatedAsyncioTestCase):
    """Test NetatmoReconciler mismatch detection, grace window, and external sensors."""

    async def asyncSetUp(self) -> None:
        self.hass = FakeHass()
        self.entity_id = "climate.living_room_valve"
        self.ext_sensor = "sensor.living_room_temp"
        self.store = SchedulerStore(self.hass)
        await self.store.async_load([self.entity_id])
        cfg = self.store.get_valve(self.entity_id)
        cfg.slots = [ScheduleSlot("07:00", 21.0), ScheduleSlot("22:00", 17.0)]

        self.reconciler = NetatmoReconciler(
            hass=self.hass,
            store=self.store,
            managed_entities=[self.entity_id],
            reconcile_interval=300,
            grace_window=30,
        )

    async def test_reconcile_synced_when_matching(self) -> None:
        """No service calls when Netatmo already matches expected temperature."""
        self.hass.states.set(
            self.entity_id, "heat", {"current_temperature": 20.5, "temperature": 21.0}
        )
        await self.reconciler.async_reconcile_entity(self.entity_id)
        self.assertEqual(len(self.hass.services.calls), 0)
        self.assertEqual(
            self.reconciler.get_runtime(self.entity_id).sync_status, SYNC_SYNCED
        )

    async def test_reconcile_fixes_mismatch_and_respects_grace_window(self) -> None:
        """Mismatch triggers set_temperature, then grace window blocks immediate duplicate."""
        self.hass.states.set(
            self.entity_id, "heat", {"current_temperature": 19.0, "temperature": 17.0}
        )
        await self.reconciler.async_reconcile_entity(self.entity_id)
        self.assertEqual(len(self.hass.services.calls), 1)
        self.assertEqual(
            self.hass.services.calls[0],
            ("climate", "set_temperature", {"entity_id": self.entity_id, "temperature": 21.0}),
        )
        self.assertEqual(
            self.reconciler.get_runtime(self.entity_id).sync_status, SYNC_RECONCILING
        )

        # Second non-forced reconcile within 30s grace window should not re-send
        await self.reconciler.async_reconcile_entity(self.entity_id, force=False)
        self.assertEqual(len(self.hass.services.calls), 1)

    async def test_external_sensor_compensation_in_reconciler(self) -> None:
        """External sensor offsets valve setpoint to heat room to target."""
        cfg = self.store.get_valve(self.entity_id)
        cfg.external_sensor_id = self.ext_sensor

        # Room is 19.5, valve reads 22.0 -> desired setpoint = 21.0 + (22.0 - 19.5) = 23.5
        self.hass.states.set(self.ext_sensor, "19.5")
        self.hass.states.set(
            self.entity_id,
            "heat",
            {"current_temperature": 22.0, "temperature": 21.0, "min_temp": 7.0, "max_temp": 28.0},
        )
        await self.reconciler.async_reconcile_entity(self.entity_id)
        self.assertEqual(len(self.hass.services.calls), 1)
        self.assertEqual(
            self.hass.services.calls[0][2]["temperature"],
            23.5,
        )
        self.assertEqual(
            self.reconciler.get_runtime(self.entity_id).current_temperature, 19.5
        )

    async def test_max_retries_sets_mismatch_error(self) -> None:
        """Exceeding MAX_RETRIES marks sync_status as mismatch_error."""
        self.hass.states.set(
            self.entity_id, "heat", {"current_temperature": 19.0, "temperature": 17.0}
        )
        runtime = self.reconciler.get_runtime(self.entity_id)
        runtime.retry_count = MAX_RETRIES
        runtime.last_command_at = datetime(2026, 12, 5, 8, 0, tzinfo=timezone.utc)

        await self.reconciler.async_reconcile_entity(self.entity_id, force=False)
        self.assertEqual(runtime.sync_status, SYNC_MISMATCH_ERROR)
        self.assertEqual(len(self.hass.services.calls), 0)

    async def test_away_mode_reconciles_to_away_temp(self) -> None:
        """Global away mode reconciles valve to away_temperature."""
        self.store.away_enabled = True
        self.store.away_temperature = 13.0
        self.hass.states.set(
            self.entity_id, "heat", {"current_temperature": 19.0, "temperature": 21.0}
        )
        await self.reconciler.async_reconcile_entity(self.entity_id)
        self.assertEqual(len(self.hass.services.calls), 1)
        self.assertEqual(self.hass.services.calls[0][2]["temperature"], 13.0)

    async def test_disabled_valve_sends_no_commands(self) -> None:
        """Disabled valve does not call climate services."""
        cfg = self.store.get_valve(self.entity_id)
        cfg.enabled = False
        self.hass.states.set(
            self.entity_id, "heat", {"current_temperature": 19.0, "temperature": 17.0}
        )
        await self.reconciler.async_reconcile_entity(self.entity_id)
        self.assertEqual(len(self.hass.services.calls), 0)
        self.assertEqual(
            self.reconciler.get_runtime(self.entity_id).sync_status, SYNC_DISABLED
        )


if __name__ == "__main__":
    unittest.main()
