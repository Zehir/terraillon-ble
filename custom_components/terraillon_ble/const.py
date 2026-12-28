"""Constants for Terraillon BLE (Transtek protocol, service 0x7802)."""

DOMAIN = "terraillon_ble"

CONF_PASSWORD = "password"
CONF_LOG_WEIGHT = "log_weight"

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

ISSUE_PAIRING_REQUEST = "pairing_request"
ISSUE_NO_WEIGHINGS = "no_weighings"


def pairing_issue_id(entry_id: str) -> str:
    """Return the repair issue id for a pending pairing request on an entry."""
    return f"{ISSUE_PAIRING_REQUEST}_{entry_id}"


def no_weighings_issue_id(entry_id: str) -> str:
    """Return the repair issue id for a scale that sends no weighings."""
    return f"{ISSUE_NO_WEIGHINGS}_{entry_id}"
