"""Provider base class and exceptions for DomoLink Localiser."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from homeassistant.core import HomeAssistant

from ..models import TrackedEntity


class ProviderAuthError(Exception):
    """Authentication failed or expired."""


class ProviderTwoFactorRequired(Exception):
    """Apple / Google 2FA verification code required."""


class ProviderConnectionError(Exception):
    """Temporary network or API error."""


class BaseLocationProvider(ABC):
    """Common interface for all DomoLink Localiser sources."""

    source_key: str = "base"

    def __init__(
        self, hass: HomeAssistant, entry_id: str, config: dict[str, Any]
    ) -> None:
        self.hass = hass
        self.entry_id = entry_id
        self.config = dict(config)

    @abstractmethod
    async def async_fetch_entities(self) -> list[TrackedEntity]:
        """Return normalized TrackedEntity objects."""

    async def async_play_sound(self, native_id: str, message: str = "DomoLink Localiser") -> None:
        raise ProviderConnectionError("Faire sonner n'est pas supporté par cette source.")

    async def async_lost_mode(
        self,
        native_id: str,
        enabled: bool,
        phone_number: str = "",
        message: str = "Cet appareil a été perdu. Merci de contacter son propriétaire.",
    ) -> None:
        raise ProviderConnectionError("Le Mode Perdu n'est pas supporté par cette source.")
