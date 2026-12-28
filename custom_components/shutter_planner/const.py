"""Constants."""

from __future__ import annotations

DOMAIN = "shutter_planner"

SUBENTRY_FACADE = "facade"
SUBENTRY_SHUTTER = "shutter"

# The house.
CONF_WEATHER = "weather"
CONF_AWAY = "away"
CONF_MORNING = "morning"
CONF_BEDROOM_MORNING = "bedroom_morning"
CONF_NIGHT = "night"
CONF_DAWN_ELEVATION = "dawn_elevation"
CONF_DUSK_ELEVATION = "dusk_elevation"
CONF_LATE_DUSK_ELEVATION = "late_dusk_elevation"
CONF_COOLING_SETPOINT = "cooling_setpoint"
CONF_HOT_DAY = "hot_day"
CONF_SUMMER_FROM = "summer_from"
CONF_WINTER_BELOW = "winter_below"
CONF_MAX_CLOUDS = "max_clouds"
CONF_MANUAL_PAUSE = "manual_pause"
CONF_BEDROOM_PAUSE = "bedroom_pause"

# A facade.
CONF_AZIMUTH = "azimuth"
CONF_LIGHT = "light_sensor"
CONF_LIGHT_THRESHOLD = "light_threshold"
CONF_SOLAR = "solar_sensor"
CONF_SOLAR_THRESHOLD = "solar_threshold"

# A shutter.
CONF_COVER = "cover"
CONF_FACADE = "facade"
CONF_ROOM = "room"
CONF_UPPER_FLOOR = "upper_floor"
CONF_TEMPERATURE = "temperature"
CONF_HEAT_POSITION = "heat_position"
CONF_SUMMER_SHADE = "summer_shade"
CONF_KEEP_OPEN = "keep_open"
CONF_LATE_EVENING = "late_evening"
CONF_EVENING_POSITION = "evening_position"

DEFAULT_MAX_CLOUDS = 60
# Minutes.
DEFAULT_MANUAL_PAUSE = 120
DEFAULT_BEDROOM_PAUSE = 240
DEFAULT_LIGHT_THRESHOLD = 25000
DEFAULT_SOLAR_THRESHOLD = 1.5

SEASON_AUTO = "auto"
