"""Time helpers.

Every timestamp is stored in UTC as ISO 8601 text (``2026-12-20T10:15:00.123456Z``).
When you tell us when something happened, we also keep the original UTC offset
(``+05:30`` for India), so the app can show local time without guessing.
"""

from datetime import UTC, datetime

IST_OFFSET = "+05:30"


def utc_now() -> str:
    """The current time in UTC, as stored in the database."""
    return to_utc_text(datetime.now(UTC))


def to_utc_text(moment: datetime) -> str:
    """Convert an aware datetime to the stored UTC text form."""
    if moment.tzinfo is None:
        raise ValueError("refusing a naive datetime: say which time zone it is in")
    return moment.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def offset_text(moment: datetime) -> str:
    """The UTC offset of an aware datetime, e.g. '+05:30'."""
    if moment.tzinfo is None:
        raise ValueError("refusing a naive datetime: say which time zone it is in")
    offset = moment.utcoffset()
    assert offset is not None
    total = int(offset.total_seconds()) // 60
    sign = "+" if total >= 0 else "-"
    hours, minutes = divmod(abs(total), 60)
    return f"{sign}{hours:02d}:{minutes:02d}"


def parse_moment(text: str) -> datetime:
    """Parse an ISO 8601 time that includes an offset, e.g. '2026-12-20T15:45+05:30'."""
    moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if moment.tzinfo is None:
        raise ValueError(f"{text!r} has no time zone; add one, e.g. +05:30")
    return moment


def stored_moment(occurred_at: "datetime | str | None") -> tuple[str, str]:
    """(UTC text, original offset) for a user-given time. Defaults to now, in UTC."""
    if occurred_at is None:
        return utc_now(), "+00:00"
    if isinstance(occurred_at, str):
        occurred_at = parse_moment(occurred_at)
    return to_utc_text(occurred_at), offset_text(occurred_at)


def display(utc_text: str, offset: str = IST_OFFSET) -> str:
    """Show a stored UTC time in a given offset, e.g. '2026-12-20 15:45 +05:30'."""
    moment = parse_moment(utc_text)
    local = parse_moment(f"2000-01-01T00:00{offset}").tzinfo
    return moment.astimezone(local).strftime("%Y-%m-%d %H:%M ") + offset
