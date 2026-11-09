"""Temporary scope for college basketball odds collection."""

from datetime import datetime, timezone

DAYTON_TEAM_ID = 2168
DAYTON_ONLY_START = datetime(2026, 11, 1, tzinfo=timezone.utc)
DAYTON_ONLY_END = datetime(2026, 12, 1, tzinfo=timezone.utc)


def dayton_only(now: datetime) -> bool:
    if now.tzinfo is None:
        raise ValueError("CBB odds scope time must include a timezone.")
    return DAYTON_ONLY_START <= now.astimezone(timezone.utc) < DAYTON_ONLY_END


def involves_dayton(game: dict) -> bool:
    return any(str(game.get(f"{side}_id")) == str(DAYTON_TEAM_ID) for side in ("home", "away"))
