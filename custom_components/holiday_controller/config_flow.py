"""Config flow for Holiday Automation Controller."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.typing import ConfigType

from .const import (
    CONF_AUDIO_MAX_SIZE_MB,
    CONF_DEFAULT_MEDIA_PLAYERS,
    CONF_FADE_STEP_INTERVAL,
    CONF_IMPORTED,
    DEFAULT_AUDIO_MAX_SIZE_MB,
    DEFAULT_FADE_STEP_INTERVAL,
    DOMAIN,
    ENTRY_TITLE,
    MAX_FADE_STEP_INTERVAL,
    MIN_FADE_STEP_INTERVAL,
)


class HolidayControllerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the initial setup (UI form or YAML import). Single instance."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the setup form."""
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        await self.async_set_unique_id(DOMAIN)

        if user_input is not None:
            return self.async_create_entry(title=ENTRY_TITLE, data={})

        return self.async_show_form(step_id="user", data_schema=vol.Schema({}))

    async def async_step_import(self, import_config: ConfigType) -> ConfigFlowResult:
        """Import configuration from configuration.yaml."""
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        await self.async_set_unique_id(DOMAIN)

        return self.async_create_entry(
            title=ENTRY_TITLE,
            data={CONF_IMPORTED: import_config},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow handler."""
        return HolidayControllerOptionsFlow()


class HolidayControllerOptionsFlow(OptionsFlow):
    """Options for Holiday Automation Controller."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage global options."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        current = self.config_entry.options.get(
            CONF_FADE_STEP_INTERVAL, DEFAULT_FADE_STEP_INTERVAL
        )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_FADE_STEP_INTERVAL, default=current): vol.All(
                        vol.Coerce(float),
                        vol.Range(
                            min=MIN_FADE_STEP_INTERVAL,
                            max=MAX_FADE_STEP_INTERVAL,
                        ),
                    ),
                    vol.Required(
                        CONF_AUDIO_MAX_SIZE_MB,
                        default=self.config_entry.options.get(
                            CONF_AUDIO_MAX_SIZE_MB, DEFAULT_AUDIO_MAX_SIZE_MB
                        ),
                    ): vol.All(vol.Coerce(int), vol.Range(min=1, max=100)),
                    vol.Optional(
                        CONF_DEFAULT_MEDIA_PLAYERS,
                        default=self.config_entry.options.get(
                            CONF_DEFAULT_MEDIA_PLAYERS, []
                        ),
                    ): selector.EntitySelector(
                        selector.EntitySelectorConfig(
                            domain="media_player", multiple=True
                        )
                    ),
                }
            ),
        )
