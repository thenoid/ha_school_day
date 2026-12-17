"""Constants for the School Day integration."""

from datetime import timedelta

DOMAIN = "school_day"

CONF_URLS = "urls"
CONF_SCHOOL_YEARS = "school_years"
CONF_NAME = "name"
CONF_NO_SCHOOL_PATTERNS = "no_school_patterns"
CONF_NO_SCHOOL_RANGES = "no_school_ranges"
CONF_LAST_DAY_PATTERNS = "last_day_patterns"
CONF_FIRST_DAY_PATTERNS = "first_day_patterns"

DEFAULT_NAME = "School Day"
DEFAULT_SCAN_INTERVAL = timedelta(hours=6)

EVENT_NO_SCHOOL = "no school"
EVENT_NO_STUDENTS = "no students"
EVENT_LAST_DAY = "last day of school"
EVENT_FIRST_DAY = "first day of school"
DEFAULT_NO_SCHOOL_PATTERNS = (
    EVENT_NO_SCHOOL,
    EVENT_NO_STUDENTS,
    "recess",
    "no activities",
)
DEFAULT_LAST_DAY_PATTERNS = (EVENT_LAST_DAY,)
DEFAULT_FIRST_DAY_PATTERNS = (EVENT_FIRST_DAY,)

ATTR_MATCHING_EVENTS = "matching_events"
ATTR_BOUNDARY_EVENT = "boundary_event"
ATTR_CONFIGURED_SCHOOL_YEAR = "configured_school_year"

SERVICE_CHECK_DATE = "check_date"
ATTR_DATE = "date"
ATTR_SCHOOL_DAY = "school_day"
ATTR_NO_SCHOOL = "no_school"
ATTR_SUMMER_VACATION = "summer_vacation"
ATTR_ENTRY_ID = "entry_id"
