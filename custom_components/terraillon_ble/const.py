"""Constants for Terraillon BLE (Transtek protocol, service 0x7802)."""

DOMAIN = "terraillon_ble"

CONF_PASSWORD = "password"

SERVICE_UUID = "00007802-0000-1000-8000-00805f9b34fb"
CHAR_MEASUREMENT = "00008a21-0000-1000-8000-00805f9b34fb"  # scale -> host (indicate)
CHAR_APPEND = "00008a22-0000-1000-8000-00805f9b34fb"  # scale -> host (indicate)
CHAR_DOWNLOAD = "00008a81-0000-1000-8000-00805f9b34fb"  # host -> scale (write)
CHAR_UPLOAD = "00008a82-0000-1000-8000-00805f9b34fb"  # scale -> host (indicate)

UPLOAD_PASSWORD = 0xA0
UPLOAD_CHALLENGE = 0xA1
UPLOAD_PROFILE_ECHO = 0xC0

CMD_UTC = 0x02
CMD_RESULT = 0x20
CMD_BROADCAST_ID = 0x21
CMD_ENABLE_DISCONNECT = 0x22

# Scale timestamps: seconds since 2010-01-01 00:00 UTC
TIMESTAMP_OFFSET = 1262304000

EVENT_MEASUREMENT = f"{DOMAIN}_measurement"
SIGNAL_MEASUREMENT = f"{DOMAIN}_measurement_{{}}"
SIGNAL_HISTORY = f"{DOMAIN}_history_{{}}"
SIGNAL_ANY_HISTORY = f"{DOMAIN}_history"

PANEL_PATH = "terraillon-ble"

# Options
CONF_PEOPLE = "people"
CONF_APPROXIMATE_WEIGHT = "approximate_weight"
CONF_TOLERANCE = "tolerance"
CONF_SHOW_PERSON_WEIGHT = "show_person_weight"
DEFAULT_TOLERANCE = 3.0  # kg
