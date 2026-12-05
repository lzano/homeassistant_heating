"""Netatmo Scheduler integration for Home Assistant."""

from __future__ import annotations

from datetime import timedelta
import logging
from pathlib import Path
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .const import (
    CARD_JS_FILENAME,
    CARD_RESOURCE_URL,
    CONF_ENTITIES,
    CONF_GRACE_WINDOW,
    CONF_RECONCILE_INTERVAL,
    DEFAULT_GRACE_WINDOW,
    DEFAULT_RECONCILE_INTERVAL,
    DOMAIN,
    MAX_TEMP,
    MIN_TEMP,
    SERVICE_CANCEL_OVERRIDE,
    SERVICE_RECONCILE_NOW,
    SERVICE_SET_AWAY_MODE,
    SERVICE_SET_ENABLED,
    SERVICE_SET_EXTERNAL_SENSOR,
    SERVICE_SET_OVERRIDE,
    SERVICE_SET_SCHEDULE,
    SERVICE_SET_VALVE_DEFAULTS,
    STATIC_URL_PATH,
)
from .reconciler import NetatmoReconciler
from .schedule import OverrideSpec, ScheduleSlot, clamp_temp
from .store import SchedulerStore

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BINARY_SENSOR]


async def _async_register_frontend(hass: HomeAssistant) -> None:
    """Serve the Lovelace card JS and auto-register it as a Lovelace resource."""
    if hass.data.get(f"{DOMAIN}_frontend_registered"):
        return

    frontend_dir = Path(__file__).parent / "frontend"
    try:
        from homeassistant.components.http import StaticPathConfig

        await hass.http.async_register_static_paths(
            [StaticPathConfig(STATIC_URL_PATH, str(frontend_dir), cache_headers=False)]
        )
    except ImportError:
        hass.http.register_static_path(STATIC_URL_PATH, str(frontend_dir), cache_headers=False)

    # Auto-register or update Lovelace resource in storage mode for cache-busting
    lovelace_data = hass.data.get("lovelace")
    resources = getattr(lovelace_data, "resources", None) if lovelace_data else None
    if resources is not None and hasattr(resources, "async_items"):
        try:
            base_path = f"{STATIC_URL_PATH}/{CARD_JS_FILENAME}"
            existing = [
                item
                for item in resources.async_items()
                if str(item.get("url", "")).split("?", 1)[0] == base_path
            ]
            if not existing and hasattr(resources, "async_create_item"):
                await resources.async_create_item(
                    {"res_type": "module", "url": CARD_RESOURCE_URL}
                )
            elif (
                existing
                and existing[0].get("url") != CARD_RESOURCE_URL
                and hasattr(resources, "async_update_item")
                and "id" in existing[0]
            ):
                await resources.async_update_item(
                    existing[0]["id"],
                    {"res_type": "module", "url": CARD_RESOURCE_URL},
                )
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Could not auto-register Lovelace resource: %s", err)

    hass.data[f"{DOMAIN}_frontend_registered"] = True


def _register_services(
    hass: HomeAssistant,
    store: SchedulerStore,
    reconciler: NetatmoReconciler,
) -> None:
    """Register domain services."""
    slot_schema = vol.Schema(
        {
            vol.Required("time"): cv.string,
            vol.Required("temperature"): vol.Coerce(float),
        }
    )

    async def handle_set_schedule(call: ServiceCall) -> None:
        entity_id: str = call.data["entity_id"]
        raw_slots: list[dict[str, Any]] = call.data["slots"]
        slots = [
            ScheduleSlot(time=s["time"], temperature=float(s["temperature"]))
            for s in raw_slots
        ]
        slots.sort(key=lambda s: (s.as_time.hour, s.as_time.minute))
        cfg = store.get_valve(entity_id)
        cfg.slots = slots
        await store.async_save()
        await reconciler.async_reconcile_entity(entity_id, force=True)
        reconciler._schedule_next_boundary()  # noqa: SLF001

    async def handle_set_override(call: ServiceCall) -> None:
        entity_id: str = call.data["entity_id"]
        cfg = store.get_valve(entity_id)

        temp = float(call.data.get("temperature", cfg.default_override_temp))
        duration_min = int(call.data.get("duration_minutes", cfg.default_override_duration))
        delay_min = int(call.data.get("delay_minutes", cfg.default_override_delay))

        now_local = dt_util.now()
        start_at = now_local + timedelta(minutes=max(0, delay_min))
        end_at = start_at + timedelta(minutes=max(1, duration_min))

        cfg.override = OverrideSpec(temperature=temp, start_at=start_at, end_at=end_at)
        await store.async_save()
        await reconciler.async_reconcile_entity(entity_id, force=True)
        reconciler._schedule_next_boundary()  # noqa: SLF001

    async def handle_cancel_override(call: ServiceCall) -> None:
        entity_id: str = call.data["entity_id"]
        cfg = store.get_valve(entity_id)
        cfg.override = None
        await store.async_save()
        await reconciler.async_reconcile_entity(entity_id, force=True)
        reconciler._schedule_next_boundary()  # noqa: SLF001

    async def handle_reconcile_now(call: ServiceCall) -> None:
        entity_id: str | None = call.data.get("entity_id")
        if entity_id:
            await reconciler.async_reconcile_entity(entity_id, force=True)
        else:
            await reconciler.async_reconcile_all(force=True)

    async def handle_set_enabled(call: ServiceCall) -> None:
        entity_id: str = call.data["entity_id"]
        enabled: bool = bool(call.data["enabled"])
        cfg = store.get_valve(entity_id)
        cfg.enabled = enabled
        await store.async_save()
        await reconciler.async_reconcile_entity(entity_id, force=True)
        reconciler._schedule_next_boundary()  # noqa: SLF001

    async def handle_set_external_sensor(call: ServiceCall) -> None:
        entity_id: str = call.data["entity_id"]
        ext_sensor: str | None = call.data.get("external_sensor_id") or None
        cfg = store.get_valve(entity_id)
        cfg.external_sensor_id = ext_sensor
        await store.async_save()
        reconciler.refresh_state_listeners()
        await reconciler.async_reconcile_entity(entity_id, force=True)

    async def handle_set_valve_defaults(call: ServiceCall) -> None:
        entity_id: str = call.data["entity_id"]
        cfg = store.get_valve(entity_id)
        if "default_override_temp" in call.data:
            cfg.default_override_temp = clamp_temp(float(call.data["default_override_temp"]))
        if "default_override_duration" in call.data:
            cfg.default_override_duration = max(1, int(call.data["default_override_duration"]))
        if "default_override_delay" in call.data:
            cfg.default_override_delay = max(0, int(call.data["default_override_delay"]))
        await store.async_save()
        reconciler._notify(entity_id)  # noqa: SLF001

    async def handle_set_away_mode(call: ServiceCall) -> None:
        enabled: bool = bool(call.data["enabled"])
        store.away_enabled = enabled
        if "temperature" in call.data:
            store.away_temperature = clamp_temp(float(call.data["temperature"]))
        if enabled:
            for cfg in store.get_all_valves().values():
                cfg.override = None
        await store.async_save()
        await reconciler.async_reconcile_all(force=True)
        reconciler._schedule_next_boundary()  # noqa: SLF001

    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_SCHEDULE,
        handle_set_schedule,
        schema=vol.Schema(
            {
                vol.Required("entity_id"): cv.entity_id,
                vol.Required("slots"): vol.All(cv.ensure_list, [slot_schema]),
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_OVERRIDE,
        handle_set_override,
        schema=vol.Schema(
            {
                vol.Required("entity_id"): cv.entity_id,
                vol.Optional("temperature"): vol.All(
                    vol.Coerce(float), vol.Range(min=MIN_TEMP, max=MAX_TEMP)
                ),
                vol.Optional("duration_minutes"): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=1440)
                ),
                vol.Optional("delay_minutes"): vol.All(
                    vol.Coerce(int), vol.Range(min=0, max=1440)
                ),
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_CANCEL_OVERRIDE,
        handle_cancel_override,
        schema=vol.Schema({vol.Required("entity_id"): cv.entity_id}),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_RECONCILE_NOW,
        handle_reconcile_now,
        schema=vol.Schema({vol.Optional("entity_id"): cv.entity_id}),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_AWAY_MODE,
    SERVICE_SET_ENABLED,
        handle_set_enabled,
        schema=vol.Schema(
            {
                vol.Required("entity_id"): cv.entity_id,
                vol.Required("enabled"): cv.boolean,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_EXTERNAL_SENSOR,
        handle_set_external_sensor,
        schema=vol.Schema(
            {
                vol.Required("entity_id"): cv.entity_id,
                vol.Optional("external_sensor_id"): vol.Any(None, "", cv.entity_id),
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_VALVE_DEFAULTS,
        handle_set_valve_defaults,
        schema=vol.Schema(
            {
                vol.Required("entity_id"): cv.entity_id,
                vol.Optional("default_override_temp"): vol.All(
                    vol.Coerce(float), vol.Range(min=MIN_TEMP, max=MAX_TEMP)
                ),
                vol.Optional("default_override_duration"): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=1440)
                ),
                vol.Optional("default_override_delay"): vol.All(
                    vol.Coerce(int), vol.Range(min=0, max=1440)
                ),
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_AWAY_MODE,
        handle_set_away_mode,
        schema=vol.Schema(
            {
                vol.Required("enabled"): cv.boolean,
                vol.Optional("temperature"): vol.All(
                    vol.Coerce(float), vol.Range(min=MIN_TEMP, max=MAX_TEMP)
                ),
            }
        ),
    )


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload config entry when options are updated."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Netatmo Scheduler from a config entry."""
    await _async_register_frontend(hass)

    config = {**entry.data, **entry.options}
    managed_entities: list[str] = list(config.get(CONF_ENTITIES, []))
    reconcile_interval = int(config.get(CONF_RECONCILE_INTERVAL, DEFAULT_RECONCILE_INTERVAL))
    grace_window = int(config.get(CONF_GRACE_WINDOW, DEFAULT_GRACE_WINDOW))

    store = SchedulerStore(hass)
    await store.async_load(managed_entities)

    reconciler = NetatmoReconciler(
        hass=hass,
        store=store,
        managed_entities=managed_entities,
        reconcile_interval=reconcile_interval,
        grace_window=grace_window,
    )

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
        "store": store,
        "reconciler": reconciler,
        "entities": managed_entities,
    }

    _register_services(hass, store, reconciler)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await reconciler.async_start()

    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        data = hass.data[DOMAIN].pop(entry.entry_id, None)
        if data and "reconciler" in data:
            data["reconciler"].async_stop()
    return unload_ok
