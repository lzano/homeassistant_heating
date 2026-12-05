"""Constants for the Netatmo Scheduler integration."""

DOMAIN = "netatmo_scheduler"
STORAGE_KEY = "netatmo_scheduler.state"
STORAGE_VERSION = 1

CONF_ENTITIES = "entities"
CONF_RECONCILE_INTERVAL = "reconcile_interval"
CONF_GRACE_WINDOW = "grace_window"
CONF_DEFAULT_OVERRIDE_DURATION = "default_override_duration"
CONF_EXTERNAL_SENSORS = "external_sensors"
CONF_VALVE_DEFAULTS = "valve_defaults"

DEFAULT_RECONCILE_INTERVAL = 300  # 5 minutes
DEFAULT_GRACE_WINDOW = 30  # 30 seconds
DEFAULT_OVERRIDE_DURATION = 60  # 60 minutes
DEFAULT_OVERRIDE_TEMP = 21.0
DEFAULT_OVERRIDE_DELAY = 0
DEFAULT_AWAY_TEMP = 13.0

MIN_TEMP = 5.0
MAX_TEMP = 30.0
TEMP_STEP = 0.5
DEADBAND_TEMP = 0.5

MAX_RETRIES = 3
RETRY_BACKOFF_SECONDS = (10, 30, 60)

# Sync statuses
SYNC_SYNCED = "synced"
SYNC_RECONCILING = "reconciling"
SYNC_MISMATCH_ERROR = "mismatch_error"
SYNC_UNAVAILABLE = "unavailable"
SYNC_UNCONFIGURED = "unconfigured"
SYNC_DISABLED = "disabled"

# Active modes
MODE_SCHEDULE = "schedule"
MODE_OVERRIDE = "override"
MODE_PENDING_OVERRIDE = "pending_override"
MODE_AWAY = "away"
MODE_UNCONFIGURED = "unconfigured"
MODE_DISABLED = "disabled"

# Services
SERVICE_SET_SCHEDULE = "set_schedule"
SERVICE_SET_OVERRIDE = "set_override"
SERVICE_CANCEL_OVERRIDE = "cancel_override"
SERVICE_RECONCILE_NOW = "reconcile_now"
SERVICE_SET_ENABLED = "set_enabled"
SERVICE_SET_EXTERNAL_SENSOR = "set_external_sensor"
SERVICE_SET_VALVE_DEFAULTS = "set_valve_defaults"
SERVICE_SET_AWAY_MODE = "set_away_mode"

STATIC_URL_PATH = "/netatmo_scheduler_static"
CARD_JS_FILENAME = "netatmo-scheduler-card.js"
CARD_VERSION = "0.4.1"
CARD_RESOURCE_URL = f"{STATIC_URL_PATH}/{CARD_JS_FILENAME}?v={CARD_VERSION}"
