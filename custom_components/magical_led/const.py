"""Constants for the Magical LED integration."""

from __future__ import annotations

DOMAIN = "magical_led"

CONF_ADDRESS = "address"
CONF_NAME = "name"
CONF_ALLOW_PERSISTENT_STORE = "allow_persistent_store"
CONF_FLIP_X = "flip_x"
CONF_FLIP_Y = "flip_y"
CONF_TRANSPOSE = "transpose"

DEFAULT_ALLOW_PERSISTENT_STORE = False

# Reconnect / availability timings (seconds)
RECONNECT_RETRY_INTERVAL = 15.0
RECONNECT_OFFLINE_RETRY_INTERVAL = 60.0
RECONNECT_UNAVAILABLE_TIMEOUT = 15 * 60  # 15 minutes
MANUAL_DISCONNECT_RECONNECT_DELAY = 10 * 60  # 10 minutes
SLIDER_DEBOUNCE_SECONDS = 0.4

# Service names
SERVICE_CONNECT = "connect"
SERVICE_DISCONNECT = "disconnect"
SERVICE_TURN_ON = "turn_on"
SERVICE_TURN_OFF = "turn_off"
SERVICE_RESEND_STATE = "resend_state"
SERVICE_PLAY_FRAMES = "play_frames"
SERVICE_PLAY_ANIMATION = "play_animation"
SERVICE_STORE_ANIMATION = "store_animation"
SERVICE_SAVE_CUSTOM_ANIMATION = "save_custom_animation"
SERVICE_DELETE_CUSTOM_ANIMATION = "delete_custom_animation"
SERVICE_RUN_LIBRARY_EFFECT = "run_library_effect"
SERVICE_STORE_LIBRARY_EFFECT = "store_library_effect"
SERVICE_REFRESH_DEVICE_INFO = "refresh_device_info"
SERVICE_SYNC_CLOCK = "sync_clock"
SERVICE_SET_SCHEDULE = "set_schedule"

# Storage
STORAGE_VERSION = 1
STORAGE_KEY = f"{DOMAIN}_animations"

# Attributes / keys
ATTR_ANIMATION = "animation"
ATTR_ANIMATION_NAME = "animation_name"
ATTR_FRAMES = "frames"
ATTR_FPS = "fps"
ATTR_REPEAT = "repeat"
ATTR_BRIGHTNESS = "brightness"
ATTR_WIRE_SPEED = "wire_speed"
ATTR_OVERWRITE = "overwrite"
ATTR_PERSIST = "persist"
ATTR_DIRECTION = "direction"
ATTR_DELIVERY = "delivery"
ATTR_TRANSPOSE = "transpose"
ATTR_FLIP_X = "flip_x"
ATTR_FLIP_Y = "flip_y"
ATTR_MAPPING = "mapping"

SIGNAL_DEVICE_INFO_UPDATED = f"{DOMAIN}_device_info_updated"
SIGNAL_ANIMATIONS_UPDATED = f"{DOMAIN}_animations_updated"

DEFAULT_LIBRARY_EFFECTS = ["XMAS 01", "XMAS 02", "XMAS 01 static", "XMAS 02 static"]


def get_library_effects() -> list[str]:
    """Return available library effects dynamically from py-magical-led."""
    try:
        from magical_led import list_effects

        effects = [e.name for e in list_effects()]
        if effects:
            return effects
    except Exception:  # noqa: BLE001
        pass
    return list(DEFAULT_LIBRARY_EFFECTS)


LIBRARY_EFFECTS = get_library_effects()
APP_EFFECTS = {
    "Off": 0,
    "Flashing": 1,
    "Hot Wheels": 2,
    "Meteor": 3,
    "Chase": 4,
    "Explosion": 5,
}

MANUFACTURER = "Magical LED"
MODEL = "BLE LED Strip Controller"
