"""Constants for the AI Appliances integration."""

from homeassistant.components.vacuum import VacuumEntityFeature

DOMAIN = "ai_appliances"

# Config entry keys.
CONF_BACKEND_URL = "backend_url"
# Phase 1 entries linked by a developer token; kept working until the user
# re-links the account over OAuth (the integration asks for it).
CONF_DEV_TOKEN = "dev_token"

# The hub link (ADR-0006 Phase 2): authorization code + PKCE against the
# AI Appliances account. A public client — there is no secret to ship.
OAUTH_CLIENT_ID = "ai-appliances-home-assistant"
OAUTH_AUTHORIZE_URL = "https://app.ai-appliance.store/oauth/authorize"
OAUTH_TOKEN_URL = "https://app.ai-appliance.store/api/oauth/token"
API_BASE_URL = "https://app.ai-appliance.store/api"

# Form constants for the room-linking wizard (ADR-0027 §4).
CONF_CREATE_FROM_AREAS = "create_from_areas"
UNLINKED_AREA_VALUE = "__none__"

# The channel on our own domain: the frontend's nginx proxies it to wherever
# voice-backend runs, so installed integrations never learn (or depend on)
# that address. The options let a self-hosted backend replace it.
DEFAULT_BACKEND_URL = "wss://app.ai-appliance.store/ha-channel"

# v1 scope (ADR-0006, ADR-0027): per-domain service allowlists for call_service,
# and read-only sensor domains.
ALLOWED_SERVICES: dict[str, frozenset[str]] = {
    # `set_strip` is ours, not a Home Assistant service (ADR-0038).
    "light": frozenset({"turn_on", "turn_off", "set_strip"}),
    "switch": frozenset({"turn_on", "turn_off"}),
    "fan": frozenset({"turn_on", "turn_off"}),
    "climate": frozenset({"turn_on", "turn_off", "set_hvac_mode", "set_temperature"}),
    "vacuum": frozenset({"start", "pause", "stop", "return_to_base", "locate", "clean_area"}),
}
CONTROL_DOMAINS = set(ALLOWED_SERVICES)
READ_DOMAINS = {"sensor", "binary_sensor"}
# Never sent to the backend and never executed, even when exposed.
SECURITY_DOMAINS = {"lock", "alarm_control_panel", "cover"}

# Fixed v1 order of vacuum capabilities mapped to HA feature flags (ADR-0027).
VACUUM_CAPABILITY_FEATURES: tuple[tuple[str, VacuumEntityFeature], ...] = (
    ("start", VacuumEntityFeature.START),
    ("pause", VacuumEntityFeature.PAUSE),
    ("stop", VacuumEntityFeature.STOP),
    ("return_to_base", VacuumEntityFeature.RETURN_HOME),
    ("locate", VacuumEntityFeature.LOCATE),
    ("clean_area", VacuumEntityFeature.CLEAN_AREA),
)
