"""Reconciliation engine for Netatmo Scheduler."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers.event import (
    async_track_point_in_time,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.util import dt as dt_util

from .const import (
    DEADBAND_TEMP,
    DEFAULT_GRACE_WINDOW,
    DEFAULT_RECONCILE_INTERVAL,
    MAX_RETRIES,
    MAX_TEMP,
    MIN_TEMP,
    RETRY_BACKOFF_SECONDS,
    SYNC_DISABLED,
    SYNC_MISMATCH_ERROR,
    SYNC_RECONCILING,
    SYNC_SYNCED,
    SYNC_UNAVAILABLE,
    SYNC_UNCONFIGURED,
)
from .schedule import ExpectedState, compute_compensated_setpoint, evaluate_entity_state
from .store import SchedulerStore, ValveConfig

_LOGGER = logging.getLogger(__name__)


def _parse_float(value: Any) -> float | None:
    """Safely parse a float from state or attribute."""
    if value is None or value in (STATE_UNAVAILABLE, STATE_UNKNOWN, ""):
        return None
    try:
        return float(value)
    except (ValueError, TypeError):
        return None


@dataclass
class ValveRuntimeState:
    """Live runtime status for a managed valve/thermostat."""

    entity_id: str
    expected: ExpectedState | None = None
    compensated_setpoint: float | None = None
    current_temperature: float | None = None
    valve_target_temperature: float | None = None
    sync_status: str = SYNC_UNCONFIGURED
    last_reconciled_at: datetime | None = None
    last_command_at: datetime | None = None
    retry_count: int = 0


class NetatmoReconciler:
    """Keeps Netatmo cloud climate entities in sync with HA schedules & overrides."""

    def __init__(
        self,
        hass: HomeAssistant,
        store: SchedulerStore,
        managed_entities: list[str],
        reconcile_interval: int = DEFAULT_RECONCILE_INTERVAL,
        grace_window: int = DEFAULT_GRACE_WINDOW,
    ) -> None:
        """Initialize the reconciler."""
        self.hass = hass
        self.store = store
        self.managed_entities = list(managed_entities)
        self.reconcile_interval = max(30, int(reconcile_interval))
        self.grace_window = max(5, int(grace_window))

        self._runtime: dict[str, ValveRuntimeState] = {
            eid: ValveRuntimeState(entity_id=eid) for eid in self.managed_entities
        }
        self._listeners: list[Callable[[str], None]] = []
        self._unsub_state: CALLBACK_TYPE | None = None
        self._unsub_interval: CALLBACK_TYPE | None = None
        self._unsub_boundary: CALLBACK_TYPE | None = None
        self._unsub_startup: CALLBACK_TYPE | None = None
        self._unsub_retries: dict[str, CALLBACK_TYPE] = {}

    def add_listener(self, listener: Callable[[str], None]) -> CALLBACK_TYPE:
        """Register a callback invoked with entity_id when runtime state updates."""
        self._listeners.append(listener)

        @callback
        def _remove() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return _remove

    def _notify(self, entity_id: str) -> None:
        """Notify entity listeners of a state change."""
        for listener in list(self._listeners):
            listener(entity_id)

    def get_runtime(self, entity_id: str) -> ValveRuntimeState:
        """Get or create runtime state for an entity."""
        if entity_id not in self._runtime:
            self._runtime[entity_id] = ValveRuntimeState(entity_id=entity_id)
        return self._runtime[entity_id]

    async def async_start(self) -> None:
        """Start state listeners, periodic reconcile, and boundary timers."""
        self.refresh_state_listeners()

        self._unsub_interval = async_track_time_interval(
            self.hass,
            self._async_periodic_reconcile,
            timedelta(seconds=self.reconcile_interval),
        )

        if self.hass.is_running:
            await self.async_reconcile_all(force=False)
        else:
            @callback
            def _on_started(_event: Event) -> None:
                self.hass.async_create_task(self.async_reconcile_all(force=False))

            self._unsub_startup = self.hass.bus.async_listen_once(
                EVENT_HOMEASSISTANT_STARTED, _on_started
            )

        self._schedule_next_boundary()

    @callback
    def async_stop(self) -> None:
        """Stop all listeners and scheduled timers."""
        if self._unsub_state:
            self._unsub_state()
            self._unsub_state = None
        if self._unsub_interval:
            self._unsub_interval()
            self._unsub_interval = None
        if self._unsub_boundary:
            self._unsub_boundary()
            self._unsub_boundary = None
        if self._unsub_startup:
            self._unsub_startup()
            self._unsub_startup = None
        for unsub in self._unsub_retries.values():
            unsub()
        self._unsub_retries.clear()

    @callback
    def refresh_state_listeners(self) -> None:
        """Subscribe to state_changed for all managed climate and external sensor entities."""
        if self._unsub_state:
            self._unsub_state()
            self._unsub_state = None

        watched: set[str] = set(self.managed_entities)
        for eid in self.managed_entities:
            cfg = self.store.get_valve(eid)
            if cfg.external_sensor_id:
                watched.add(cfg.external_sensor_id)

        if watched:
            self._unsub_state = async_track_state_change_event(
                self.hass,
                sorted(watched),
                self._async_on_watched_state_change,
            )

    @callback
    def _async_on_watched_state_change(self, event: Event) -> None:
        """Handle state changes on managed climate entities or external sensors."""
        changed_entity_id = event.data.get("entity_id")
        if not changed_entity_id:
            return

        targets: list[str] = []
        if changed_entity_id in self.managed_entities:
            targets.append(changed_entity_id)

        for eid in self.managed_entities:
            cfg = self.store.get_valve(eid)
            if cfg.external_sensor_id == changed_entity_id and eid not in targets:
                targets.append(eid)

        for target_eid in targets:
            self.hass.async_create_task(self.async_reconcile_entity(target_eid, force=False))

    async def _async_periodic_reconcile(self, _now: datetime) -> None:
        """Periodic reconciliation tick."""
        await self.async_reconcile_all(force=False)

    async def async_reconcile_all(self, force: bool = False) -> None:
        """Reconcile all managed entities."""
        for eid in self.managed_entities:
            await self.async_reconcile_entity(eid, force=force)
        self._schedule_next_boundary()

    @callback
    def _schedule_next_boundary(self) -> None:
        """Schedule a timer for the earliest upcoming slot or override transition."""
        if self._unsub_boundary:
            self._unsub_boundary()
            self._unsub_boundary = None

        now_local = dt_util.now()
        earliest: datetime | None = None
        for eid in self.managed_entities:
            cfg = self.store.get_valve(eid)
            expected = evaluate_entity_state(
            cfg.slots,
            cfg.override,
            cfg.enabled,
            now_local,
            away_enabled=self.store.away_enabled,
            away_temperature=self.store.away_temperature,
        )
            if expected.next_change_at is not None:
                if earliest is None or expected.next_change_at < earliest:
                    earliest = expected.next_change_at

        if earliest is not None:
            # Add 1s buffer so evaluation runs cleanly after the boundary instant
            fire_at = earliest + timedelta(seconds=1)
            self._unsub_boundary = async_track_point_in_time(
                self.hass,
                self._async_boundary_fired,
                fire_at,
            )

    async def _async_boundary_fired(self, _now: datetime) -> None:
        """Handle a schedule slot or override boundary transition."""
        await self.async_reconcile_all(force=True)

    @callback
    def _schedule_retry(self, entity_id: str, retry_count: int) -> None:
        """Schedule an exponential backoff retry for an entity."""
        if entity_id in self._unsub_retries:
            self._unsub_retries.pop(entity_id)()

        if retry_count > MAX_RETRIES:
            return

        delay_idx = min(retry_count - 1, len(RETRY_BACKOFF_SECONDS) - 1)
        delay = RETRY_BACKOFF_SECONDS[delay_idx]
        fire_at = dt_util.utcnow() + timedelta(seconds=delay)

        async def _retry(_now: datetime) -> None:
            self._unsub_retries.pop(entity_id, None)
            await self.async_reconcile_entity(entity_id, force=True)

        self._unsub_retries[entity_id] = async_track_point_in_time(
            self.hass, _retry, fire_at
        )

    def _cancel_retry(self, entity_id: str) -> None:
        """Cancel any pending retry timer for an entity."""
        if entity_id in self._unsub_retries:
            self._unsub_retries.pop(entity_id)()

    async def async_reconcile_entity(self, entity_id: str, force: bool = False) -> None:
        """Evaluate expected state for a single valve and reconcile with Netatmo."""
        cfg: ValveConfig = self.store.get_valve(entity_id)
        runtime = self.get_runtime(entity_id)
        now_local = dt_util.now()
        now_utc = dt_util.utcnow()

        expected = evaluate_entity_state(
            cfg.slots,
            cfg.override,
            cfg.enabled,
            now_local,
            away_enabled=self.store.away_enabled,
            away_temperature=self.store.away_temperature,
        )
        if expected.override_expired and cfg.override is not None:
            cfg.override = None
            await self.store.async_save()

        runtime.expected = expected

        climate_state = self.hass.states.get(entity_id)
        valve_curr_temp = (
            _parse_float(climate_state.attributes.get("current_temperature"))
            if climate_state
            else None
        )
        valve_target_temp = (
            _parse_float(climate_state.attributes.get("temperature"))
            if climate_state
            else None
        )

        ext_temp: float | None = None
        if cfg.external_sensor_id:
            ext_state = self.hass.states.get(cfg.external_sensor_id)
            if ext_state is not None:
                ext_temp = _parse_float(ext_state.state)

        runtime.current_temperature = ext_temp if ext_temp is not None else valve_curr_temp
        runtime.valve_target_temperature = valve_target_temp

        if not cfg.enabled:
            self._cancel_retry(entity_id)
            runtime.compensated_setpoint = None
            runtime.retry_count = 0
            runtime.sync_status = SYNC_DISABLED
            self._notify(entity_id)
            return

        if expected.target_temperature is None:
            self._cancel_retry(entity_id)
            runtime.compensated_setpoint = None
            runtime.retry_count = 0
            runtime.sync_status = SYNC_UNCONFIGURED
            self._notify(entity_id)
            return

        if climate_state is None or climate_state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            runtime.compensated_setpoint = expected.target_temperature
            runtime.sync_status = SYNC_UNAVAILABLE
            self._notify(entity_id)
            return

        min_temp = _parse_float(climate_state.attributes.get("min_temp")) or MIN_TEMP
        max_temp = _parse_float(climate_state.attributes.get("max_temp")) or MAX_TEMP

        if cfg.external_sensor_id and ext_temp is not None:
            desired_setpoint = compute_compensated_setpoint(
                expected.target_temperature,
                valve_curr_temp,
                ext_temp,
                min_temp,
                max_temp,
            )
        else:
            desired_setpoint = expected.target_temperature

        runtime.compensated_setpoint = desired_setpoint

        temp_mismatch = (
            valve_target_temp is None
            or abs(valve_target_temp - desired_setpoint) >= DEADBAND_TEMP
        )
        mode_mismatch = climate_state.state == "off"

        if not temp_mismatch and not mode_mismatch:
            self._cancel_retry(entity_id)
            runtime.retry_count = 0
            runtime.sync_status = SYNC_SYNCED
            runtime.last_reconciled_at = now_utc
            self._notify(entity_id)
            return

        # Mismatch detected
        if (
            not force
            and runtime.last_command_at is not None
            and (now_utc - runtime.last_command_at).total_seconds() < self.grace_window
        ):
            runtime.sync_status = SYNC_RECONCILING
            self._notify(entity_id)
            return

        if force:
            runtime.retry_count = 0

        if runtime.retry_count >= MAX_RETRIES:
            runtime.sync_status = SYNC_MISMATCH_ERROR
            _LOGGER.warning(
                "Netatmo Scheduler failed to reconcile %s after %d attempts (expected %.1f, actual %s)",
                entity_id,
                MAX_RETRIES,
                desired_setpoint,
                valve_target_temp,
            )
            self._notify(entity_id)
            return

        runtime.retry_count += 1
        runtime.last_command_at = now_utc
        runtime.sync_status = SYNC_RECONCILING
        self._notify(entity_id)

        try:
            if mode_mismatch:
                await self.hass.services.async_call(
                    "climate",
                    "set_hvac_mode",
                    {"entity_id": entity_id, "hvac_mode": "heat"},
                    blocking=True,
                )
            await self.hass.services.async_call(
                "climate",
                "set_temperature",
                {"entity_id": entity_id, "temperature": desired_setpoint},
                blocking=True,
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.error("Error calling climate service for %s: %s", entity_id, err)

        self._schedule_retry(entity_id, runtime.retry_count)
