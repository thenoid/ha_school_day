"""School Day integration."""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta

import voluptuous as vol
from aiohttp import ClientError
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .calendar import (
    DateRange,
    SchoolCalendarEvent,
    SchoolDayPatterns,
    SchoolDayState,
    compute_school_day_state,
    parse_ics_calendar,
)
from .const import (
    ATTR_DATE,
    ATTR_ENTRY_ID,
    ATTR_NO_SCHOOL,
    ATTR_SCHOOL_DAY,
    ATTR_SUMMER_VACATION,
    CONF_FIRST_DAY_PATTERNS,
    CONF_LAST_DAY_PATTERNS,
    CONF_NO_SCHOOL_PATTERNS,
    CONF_NO_SCHOOL_RANGES,
    CONF_SCHOOL_YEARS,
    CONF_URLS,
    DEFAULT_FIRST_DAY_PATTERNS,
    DEFAULT_LAST_DAY_PATTERNS,
    DEFAULT_NO_SCHOOL_PATTERNS,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    EVENT_NO_SCHOOL,
    EVENT_NO_STUDENTS,
    SERVICE_CHECK_DATE,
)
from .vega import VegaCalendarAdapter

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR]
_LOGGER = logging.getLogger(__name__)
_LEGACY_DEFAULT_NO_SCHOOL_PATTERNS = (EVENT_NO_SCHOOL,)
_VERSION_2_DEFAULT_NO_SCHOOL_PATTERNS = (EVENT_NO_SCHOOL, EVENT_NO_STUDENTS)
SERVICE_SCHEMA_CHECK_DATE = vol.Schema(
    {
        vol.Required(ATTR_DATE): vol.All(cv.string, vol.Match(r"^\d{2}-\d{2}-\d{4}$")),
        vol.Optional(ATTR_ENTRY_ID): cv.string,
    }
)


def _parse_mmddyyyy(value: str) -> date:
    """Parse MM-DD-YYYY dates."""
    return datetime.strptime(value, "%m-%d-%Y").date()


async def _async_handle_check_date(call: ServiceCall) -> ServiceResponse:
    """Check school-day state for a specific date string."""
    target_date_raw = call.data[ATTR_DATE]
    try:
        target_date = _parse_mmddyyyy(target_date_raw)
    except ValueError as err:
        raise ServiceValidationError(
            f"Invalid date '{target_date_raw}'. Use MM-DD-YYYY."
        ) from err

    coordinators: dict[str, SchoolDayCoordinator] = call.hass.data.get(DOMAIN, {})
    if not coordinators:
        raise ServiceValidationError("School Day is not configured.")

    entry_id = call.data.get(ATTR_ENTRY_ID)
    if entry_id:
        coordinator = coordinators.get(entry_id)
        if coordinator is None:
            raise ServiceValidationError(f"No School Day config entry found for entry_id '{entry_id}'.")
    elif len(coordinators) > 1:
        raise ServiceValidationError(
            "Multiple School Day entries found. Pass entry_id to select one."
        )
    else:
        coordinator = next(iter(coordinators.values()))

    events = await coordinator.async_fetch_events_for_date(target_date)
    state = compute_school_day_state(
        events,
        target_date,
        coordinator.school_years,
        coordinator.patterns,
        no_school_ranges=coordinator.no_school_ranges,
    )

    return {
        ATTR_DATE: target_date.isoformat(),
        ATTR_SCHOOL_DAY: state.school_day,
        ATTR_NO_SCHOOL: state.no_school,
        ATTR_SUMMER_VACATION: state.summer_vacation,
    }


class SchoolDayCoordinator(DataUpdateCoordinator[SchoolDayState]):
    """Fetch calendar sources and calculate the current school state."""

    def __init__(
        self,
        hass: HomeAssistant,
        urls: list[str],
        school_years: list[DateRange],
        patterns: SchoolDayPatterns,
        no_school_ranges: tuple[DateRange, ...] = (),
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=DEFAULT_SCAN_INTERVAL,
        )
        self.urls = urls
        self.vega_adapters = {
            url: adapter
            for url in urls
            if (adapter := VegaCalendarAdapter.from_url(url)) is not None
        }
        self.school_years = school_years
        self.patterns = patterns
        self.no_school_ranges = no_school_ranges
        self.events: list[SchoolCalendarEvent] = []

    async def _async_update_data(self) -> SchoolDayState:
        all_events = await self.async_fetch_events_for_date(dt_util.now().date())
        self.events = all_events
        return compute_school_day_state(
            all_events,
            dt_util.now().date(),
            self.school_years,
            self.patterns,
            no_school_ranges=self.no_school_ranges,
        )

    async def async_refresh_at_override_boundary(self, now: datetime) -> None:
        """Refresh at local midnight when an override starts or ends."""
        today = now.date()
        yesterday = today - timedelta(days=1)
        if any(
            today == date_range.start or yesterday == date_range.end
            for date_range in self.no_school_ranges
        ):
            await self.async_request_refresh()

    async def async_fetch_events_for_date(
        self, anchor_date: date
    ) -> list[SchoolCalendarEvent]:
        """Fetch source events in the window required to evaluate a date."""
        session = async_get_clientsession(self.hass)
        all_events = []

        try:
            for url in self.urls:
                vega_adapter = self.vega_adapters.get(url)
                if vega_adapter is not None:
                    all_events.extend(
                        await vega_adapter.async_fetch_events(session, anchor_date)
                    )
                    continue

                async with session.get(url, timeout=30) as response:
                    response.raise_for_status()
                    all_events.extend(parse_ics_calendar(await response.text()))
        except (ClientError, TimeoutError, ValueError) as err:
            raise UpdateFailed(f"Unable to fetch school calendar: {err}") from err

        return all_events


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Add new default no-school patterns without changing custom patterns."""
    if entry.version > 3:
        return False
    if entry.version == 3:
        return True

    data = dict(entry.data)
    if entry.version == 1:
        old_defaults = (
            _LEGACY_DEFAULT_NO_SCHOOL_PATTERNS,
            _VERSION_2_DEFAULT_NO_SCHOOL_PATTERNS,
        )
    else:
        old_defaults = (_VERSION_2_DEFAULT_NO_SCHOOL_PATTERNS,)
    no_school_patterns = tuple(data.get(CONF_NO_SCHOOL_PATTERNS, old_defaults[0]))
    if no_school_patterns in old_defaults:
        data[CONF_NO_SCHOOL_PATTERNS] = list(DEFAULT_NO_SCHOOL_PATTERNS)

    hass.config_entries.async_update_entry(entry, data=data, version=3)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up School Day from a config entry."""
    school_years = [
        DateRange(
            start=date.fromisoformat(item["start"]),
            end=date.fromisoformat(item["end"]),
        )
        for item in entry.data.get(CONF_SCHOOL_YEARS, [])
    ]
    no_school_ranges = tuple(
        DateRange(
            start=date.fromisoformat(item["start"]),
            end=date.fromisoformat(item["end"]),
        )
        for item in entry.data.get(CONF_NO_SCHOOL_RANGES, [])
    )
    patterns = SchoolDayPatterns(
        no_school=tuple(
            entry.data.get(CONF_NO_SCHOOL_PATTERNS, DEFAULT_NO_SCHOOL_PATTERNS)
        ),
        last_day=tuple(entry.data.get(CONF_LAST_DAY_PATTERNS, DEFAULT_LAST_DAY_PATTERNS)),
        first_day=tuple(
            entry.data.get(CONF_FIRST_DAY_PATTERNS, DEFAULT_FIRST_DAY_PATTERNS)
        ),
    )
    coordinator = SchoolDayCoordinator(
        hass, entry.data[CONF_URLS], school_years, patterns, no_school_ranges
    )
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator

    if not hass.services.has_service(DOMAIN, SERVICE_CHECK_DATE):
        hass.services.async_register(
            DOMAIN,
            SERVICE_CHECK_DATE,
            _async_handle_check_date,
            schema=SERVICE_SCHEMA_CHECK_DATE,
            supports_response=SupportsResponse.ONLY,
        )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    if no_school_ranges:
        entry.async_on_unload(
            async_track_time_change(
                hass,
                coordinator.async_refresh_at_override_boundary,
                hour=0,
                minute=0,
                second=0,
            )
        )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        coordinators: dict[str, SchoolDayCoordinator] = hass.data.get(DOMAIN, {})
        coordinators.pop(entry.entry_id, None)
        if not coordinators:
            hass.data.pop(DOMAIN, None)
            hass.services.async_remove(DOMAIN, SERVICE_CHECK_DATE)
    return unload_ok
