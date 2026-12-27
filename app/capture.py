"""Horodatage des données PMU, distinct de la validation des pronostics."""
from datetime import datetime, timezone


def priority(course, now_ms):
    start = course.get("heureDepart")
    if type(start) is int and start > now_ms:
        return (0, start)
    return (1, 0)


def capture_status(course, programme_at, participants_at):
    """Une heure prévue ne certifie pas le départ réel."""
    start = course.get("heureDepart")
    if type(start) is not int or start <= 0:
        return "UNKNOWN"
    try:
        scheduled = datetime.fromtimestamp(start / 1000, tz=timezone.utc)
        timestamps = [datetime.fromisoformat(t) for t in (programme_at, participants_at)]
    except (TypeError, ValueError, OverflowError, OSError):
        return "UNKNOWN"
    if any(t.tzinfo is None for t in timestamps):
        return "UNKNOWN"
    return "BEFORE_SCHEDULE" if max(timestamps) < scheduled else "AT_OR_AFTER_SCHEDULE"
