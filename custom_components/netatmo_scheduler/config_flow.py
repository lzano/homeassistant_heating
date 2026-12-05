"""Config flow and options flow for Netatmo Scheduler."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .const import (
    CONF_DEFAULT_OVERRIDE_DURATION,
    CONF_ENTITIES,
    CONF_GRACE_WINDOW,
    CONF_RECONCILE_INTERVAL,
    DEFAULT_GRACE_WINDOW,
    DEFAULT_OVERRIDE_DELAY,
    DEFAULT_OVERRIDE_DURATION,
    DEFAULT_OVERRIDE_TEMP,
    DEFAULT_RECONCILE_INTERVAL,
    DOMAIN,
    MAX_TEMP,
    MIN_TEMP,
    TEMP_STEP,
)
from .schedule import clamp_temp


class NetatmoSchedulerConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Netatmo Scheduler."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the initial step."""
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")

        errors: dict[str, str] = {}
        if user_input is not None:
            entities = user_input.get(CONF_ENTITIES, [])
            if not entities:
                errors[CONF_ENTITIES] = "no_entities_selected"
            else:
                return self.async_create_entry(
                    title="Netatmo Scheduler",
                    data={
                        CONF_ENTITIES: entities,
                        CONF_RECONCILE_INTERVAL: int(
                            user_input.get(CONF_RECONCILE_INTERVAL, DEFAULT_RECONCILE_INTERVAL)
                        ),
                        CONF_GRACE_WINDOW: int(
                            user_input.get(CONF_GRACE_WINDOW, DEFAULT_GRACE_WINDOW)
                        ),
                        CONF_DEFAULT_OVERRIDE_DURATION: int(
                            user_input.get(
                                CONF_DEFAULT_OVERRIDE_DURATION, DEFAULT_OVERRIDE_DURATION
                            )
                        ),
                    },
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_ENTITIES): EntitySelector(
                    EntitySelectorConfig(domain="climate", multiple=True)
                ),
                vol.Optional(
                    CONF_RECONCILE_INTERVAL, default=DEFAULT_RECONCILE_INTERVAL
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=30, max=3600, step=30, mode=NumberSelectorMode.BOX, unit_of_measurement="s"
                    )
                ),
                vol.Optional(
                    CONF_GRACE_WINDOW, default=DEFAULT_GRACE_WINDOW
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=5, max=300, step=5, mode=NumberSelectorMode.BOX, unit_of_measurement="s"
                    )
                ),
                vol.Optional(
                    CONF_DEFAULT_OVERRIDE_DURATION, default=DEFAULT_OVERRIDE_DURATION
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=5, max=1440, step=5, mode=NumberSelectorMode.BOX, unit_of_measurement="min"
                    )
                ),
            }
        )

        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> NetatmoSchedulerOptionsFlow:
        """Return the options flow."""
        return NetatmoSchedulerOptionsFlow(config_entry)


class NetatmoSchedulerOptionsFlow(config_entries.OptionsFlow):
    """Handle options flow for Netatmo Scheduler."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        """Initialize options flow."""
        self.config_entry = config_entry
        self._selected_valve: str | None = None

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Show options menu."""
        return self.async_show_menu(
            step_id="init",
            menu_options=["global_settings", "select_valve"],
        )

    async def async_step_global_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Configure managed entities and global timings."""
        current = {**self.config_entry.data, **self.config_entry.options}
        errors: dict[str, str] = {}

        if user_input is not None:
            entities = user_input.get(CONF_ENTITIES, [])
            if not entities:
                errors[CONF_ENTITIES] = "no_entities_selected"
            else:
                new_options = {
                    **self.config_entry.options,
                    CONF_ENTITIES: entities,
                    CONF_RECONCILE_INTERVAL: int(
                        user_input.get(CONF_RECONCILE_INTERVAL, DEFAULT_RECONCILE_INTERVAL)
                    ),
                    CONF_GRACE_WINDOW: int(
                        user_input.get(CONF_GRACE_WINDOW, DEFAULT_GRACE_WINDOW)
                    ),
                    CONF_DEFAULT_OVERRIDE_DURATION: int(
                        user_input.get(
                            CONF_DEFAULT_OVERRIDE_DURATION, DEFAULT_OVERRIDE_DURATION
                        )
                    ),
                }
                return self.async_create_entry(title="", data=new_options)

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_ENTITIES, default=current.get(CONF_ENTITIES, [])
                ): EntitySelector(
                    EntitySelectorConfig(domain="climate", multiple=True)
                ),
                vol.Optional(
                    CONF_RECONCILE_INTERVAL,
                    default=current.get(CONF_RECONCILE_INTERVAL, DEFAULT_RECONCILE_INTERVAL),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=30, max=3600, step=30, mode=NumberSelectorMode.BOX, unit_of_measurement="s"
                    )
                ),
                vol.Optional(
                    CONF_GRACE_WINDOW,
                    default=current.get(CONF_GRACE_WINDOW, DEFAULT_GRACE_WINDOW),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=5, max=300, step=5, mode=NumberSelectorMode.BOX, unit_of_measurement="s"
                    )
                ),
                vol.Optional(
                    CONF_DEFAULT_OVERRIDE_DURATION,
                    default=current.get(
                        CONF_DEFAULT_OVERRIDE_DURATION, DEFAULT_OVERRIDE_DURATION
                    ),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=5, max=1440, step=5, mode=NumberSelectorMode.BOX, unit_of_measurement="min"
                    )
                ),
            }
        )

        return self.async_show_form(
            step_id="global_settings", data_schema=schema, errors=errors
        )

    async def async_step_select_valve(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Select a valve/thermostat to configure per-valve settings."""
        current = {**self.config_entry.data, **self.config_entry.options}
        entities: list[str] = current.get(CONF_ENTITIES, [])

        if user_input is not None:
            self._selected_valve = user_input["valve_entity_id"]
            return await self.async_step_valve_settings()

        schema = vol.Schema(
            {
                vol.Required("valve_entity_id"): SelectSelector(
                    SelectSelectorConfig(
                        options=entities,
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                )
            }
        )
        return self.async_show_form(step_id="select_valve", data_schema=schema)

    async def async_step_valve_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Configure external temperature sensor and default override for a valve."""
        assert self._selected_valve is not None
        runtime_data = self.hass.data.get(DOMAIN, {}).get(self.config_entry.entry_id)

        if user_input is not None and runtime_data is not None:
            store = runtime_data["store"]
            reconciler = runtime_data["reconciler"]
            cfg = store.get_valve(self._selected_valve)

            ext_sensor = user_input.get("external_sensor_id")
            cfg.external_sensor_id = ext_sensor if ext_sensor else None
            cfg.default_override_temp = clamp_temp(
                float(user_input.get("default_override_temp", DEFAULT_OVERRIDE_TEMP))
            )
            cfg.default_override_duration = max(
                1, int(user_input.get("default_override_duration", DEFAULT_OVERRIDE_DURATION))
            )
            cfg.default_override_delay = max(
                0, int(user_input.get("default_override_delay", DEFAULT_OVERRIDE_DELAY))
            )
            await store.async_save()
            reconciler.refresh_state_listeners()
            await reconciler.async_reconcile_entity(self._selected_valve, force=True)

            return self.async_create_entry(title="", data=dict(self.config_entry.options))

        # Load current per-valve defaults from store
        ext_default: str | None = None
        temp_default = DEFAULT_OVERRIDE_TEMP
        dur_default = DEFAULT_OVERRIDE_DURATION
        delay_default = DEFAULT_OVERRIDE_DELAY

        if runtime_data is not None:
            cfg = runtime_data["store"].get_valve(self._selected_valve)
            ext_default = cfg.external_sensor_id
            temp_default = cfg.default_override_temp
            dur_default = cfg.default_override_duration
            delay_default = cfg.default_override_delay

        schema_dict: dict[Any, Any] = {}
        if ext_default:
            schema_dict[vol.Optional("external_sensor_id", default=ext_default)] = (
                EntitySelector(
                    EntitySelectorConfig(domain="sensor", device_class="temperature")
                )
            )
        else:
            schema_dict[vol.Optional("external_sensor_id")] = EntitySelector(
                EntitySelectorConfig(domain="sensor", device_class="temperature")
            )

        schema_dict[
            vol.Optional("default_override_temp", default=temp_default)
        ] = NumberSelector(
            NumberSelectorConfig(
                min=MIN_TEMP,
                max=MAX_TEMP,
                step=TEMP_STEP,
                mode=NumberSelectorMode.BOX,
                unit_of_measurement="°C",
            )
        )
        schema_dict[
            vol.Optional("default_override_duration", default=dur_default)
        ] = NumberSelector(
            NumberSelectorConfig(
                min=1,
                max=1440,
                step=5,
                mode=NumberSelectorMode.BOX,
                unit_of_measurement="min",
            )
        )
        schema_dict[
            vol.Optional("default_override_delay", default=delay_default)
        ] = NumberSelector(
            NumberSelectorConfig(
                min=0,
                max=1440,
                step=5,
                mode=NumberSelectorMode.BOX,
                unit_of_measurement="min",
            )
        )

        return self.async_show_form(
            step_id="valve_settings",
            data_schema=vol.Schema(schema_dict),
            description_placeholders={"valve": self._selected_valve},
        )
