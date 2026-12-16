"""Date-only birth observations; never infer dates from clocks or file metadata.

The native value occupies 19 existing encrypted Pokémon bits. A recognized
marker is a format discriminator, not proof that a birth occurred.
"""
from datetime import date, timedelta
import re

BIRTH_DATE_SOURCE = "device_rtc_calendar"
BIRTH_DATE_MARKER = 5
BIRTH_DATE_EPOCH = date(2000, 1, 1)
BIRTH_DATE_LAST = date(2099, 12, 31)
BIRTH_DATE_MAX_DAY = (BIRTH_DATE_LAST - BIRTH_DATE_EPOCH).days + 1


def validate_birth_date(value: str | None) -> str | None:
    """Require an exact ISO calendar date in the native RTC century, or unknown."""
    if value is None:
        return None
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("birth date must be YYYY-MM-DD or null")
    parsed = date.fromisoformat(value)
    if not BIRTH_DATE_EPOCH <= parsed <= BIRTH_DATE_LAST:
        raise ValueError("birth date must be between 2000-01-01 and 2099-12-31")
    return value


def encode_birth_date(value: str | None) -> int:
    """Pack marker 5 in bits 16..18 and a one-based calendar day in bits 0..15."""
    value = validate_birth_date(value)
    if value is None:
        return 0
    return (BIRTH_DATE_MARKER << 16) | ((date.fromisoformat(value) - BIRTH_DATE_EPOCH).days + 1)


def decode_birth_date(value: int) -> str | None:
    """Decode a 19-bit value; unrecognized nonzero encodings stay unknown.

    Callers must retain the raw value: unknown does not authorize clearing or
    overwriting occupied bits. Invalid Python types/ranges are input errors.
    """
    if type(value) is not int or not 0 <= value < (1 << 19):
        raise ValueError("birth date storage must be an unsigned 19-bit integer")
    day = value & 0xffff
    if value >> 16 != BIRTH_DATE_MARKER or not 1 <= day <= BIRTH_DATE_MAX_DAY:
        return None
    return (BIRTH_DATE_EPOCH + timedelta(days=day - 1)).isoformat()
