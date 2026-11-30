"""Export completed games used to replay matchup predictions."""

import logging
import math
from datetime import datetime, timedelta, timezone

from game_windows import CBB_VISIBLE_DURATION, CFB_VISIBLE_DURATION, NFL_VISIBLE_DURATION

logger = logging.getLogger(__name__)

GAME_OVER_AFTER = {
    "NFL": NFL_VISIBLE_DURATION,
    "CFB": CFB_VISIBLE_DURATION,
    "MBB": CBB_VISIBLE_DURATION,
}


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _timestamp(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _integer(value):
    number = _number(value)
    return int(number) if number is not None else None


def prediction_history(schedules, season, league, odds=None, now=None, results=False, team_info=None):
    """Return one normalized entry per completed game with a known start time.

    With ``results=True`` the entries are for the Matchup Results table: games are
    included as soon as they are over (start plus the league's visible duration),
    and each entry carries its week, team names, conferences and AP ranks.
    ``team_info`` maps a team key (MBB team id, or CFB (season, team)) to
    ``{"conference": ..., "ap_rank": ...}``.
    """
    team_info = team_info or {}
    if league == "NFL":
        from data_logic import schedule_kickoff_utc

    odds = odds or {}
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("Prediction history export time must include a timezone.")
    now = now.astimezone(timezone.utc)
    games = []
    skipped = 0
    for row in schedules.to_dicts():
        if row.get("season") != season:
            continue
        if league == "MBB" and not row.get("status_type_completed"):
            continue
        home_score = _number(row.get("home_score"))
        away_score = _number(row.get("away_score"))
        if home_score is None or away_score is None:
            continue
        if league == "MBB":
            home, away = row.get("home_id"), row.get("away_id")
            start = _timestamp(row.get("start_date")) if row.get("time_valid") is not False else None
            line = odds.get(str(row.get("game_id")), {})
            source = line.get("total_line_source")
            captured = _timestamp(line.get("total_line_captured_at") or line.get("captured_at"))
            total = _number(line.get("total_line")) if (
                source == "ESPN DraftKings close" or (start and captured and captured < start)
            ) else None
            spread_source = line.get("home_spread_source")
            spread_captured = _timestamp(line.get("home_spread_captured_at") or line.get("captured_at"))
            home_spread = _number(line.get("home_spread")) if (
                spread_source == "ESPN DraftKings close" or
                (start and spread_captured and spread_captured < start)
            ) else None
            stats_eligible = True
        else:
            home, away = row.get("home_team"), row.get("away_team")
            if league == "NFL":
                try:
                    start = schedule_kickoff_utc(row.get("gameday"), row.get("gametime"))
                except (TypeError, ValueError):
                    start = None
            else:
                start = _timestamp(row.get("gameday")) if row.get("start_time_tbd") is not True else None
            total = _number(row.get("total_line"))
            spread = _number(row.get("spread_line"))
            home_spread = -spread if spread is not None else None
            stats_eligible = total is not None and _number(row.get("spread_line")) is not None and _number(row.get("result")) is not None
        if not home or not away or not start:
            skipped += 1
            continue
        if results:
            if start + GAME_OVER_AFTER[league] > now:
                continue
        elif start > now - timedelta(days=1):
            continue
        game = {
            "home": str(home), "away": str(away), "start": start.isoformat(),
            "home_score": home_score, "away_score": away_score,
            "total": total, "home_spread": home_spread, "stats_eligible": stats_eligible,
        }
        if results:
            if league == "MBB":
                home_key, away_key = _integer(home), _integer(away)
                game["home_name"] = str(row.get("home_display_name") or home)
                game["away_name"] = str(row.get("away_display_name") or away)
                game["week"] = None
            else:
                home_key, away_key = (season, str(home)), (season, str(away))
                game["week"] = _integer(row.get("week"))
            for side, key in (("home", home_key), ("away", away_key)):
                info = team_info.get(key, {})
                game[f"{side}_conference"] = info.get("conference")
                game[f"{side}_ap_rank"] = info.get("ap_rank")
        games.append(game)
    games.sort(key=lambda game: game["start"])
    logger.info("Prediction history: %s games; skipped %s missing teams or start times.", len(games), skipped)
    return {"season": season, "league": league, "generated_at": now.isoformat(), "games": games}
