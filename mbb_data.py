"""Export scoped NCAA Division I men's basketball score history."""

import argparse
import json
import logging
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import polars as pl
from game_windows import CBB_VISIBLE_DURATION
from prediction_history import prediction_history

ROOT_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = ROOT_DIR / "static" / "data" / "mbb"
MIN_SEASON = 2027
DAYTON_SCHEDULE_SEASON = 2027
MAX_JSON_BYTES = 90 * 1024 * 1024
METRICS_PART_MAX_BYTES = 128 * 1024
logger = logging.getLogger(__name__)


def _integer(value: object) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _team_scope(
    teams: dict[int, dict],
) -> tuple[dict[int, set[int]], dict[int, str]]:
    if not teams:
        raise RuntimeError("No Division I basketball teams were returned.")
    return (
        {DAYTON_SCHEDULE_SEASON: set(teams)},
        {team_id: info["name"] for team_id, info in teams.items()},
    )


def _load_team_metadata() -> dict[int, dict]:
    from sportsdataverse.mbb import load_mbb_group_seasons, load_mbb_team_group_seasons

    groups = load_mbb_group_seasons().filter(
        (pl.col("season") == DAYTON_SCHEDULE_SEASON)
        & (pl.col("level") == "conference")
    )
    conferences = {row["group_id"]: row["name"] for row in groups.to_dicts()}
    memberships = load_mbb_team_group_seasons(seasons=[DAYTON_SCHEDULE_SEASON])
    teams = {}
    for row in memberships.to_dicts():
        if row["subdivision_id"] != "mbb:d1" or row["team_id_source"] != "espn":
            continue
        team_id = _integer(row["team_id"])
        conference = conferences.get(row["conference_id"])
        if team_id is None or not row["team_name"] or not conference:
            raise ValueError(f"Invalid Division I basketball membership: {row}")
        if team_id in teams:
            raise ValueError(f"Duplicate Division I basketball team ID: {team_id}")
        teams[team_id] = {"name": row["team_name"], "conference": conference}
    if not teams:
        raise RuntimeError("SportsDataverse returned no Division I basketball memberships.")
    return teams


def _performance_metrics(games: list[dict]) -> dict:
    wins = losses = 0
    over_wins = over_losses = over_pushes = 0
    ats_wins = ats_losses = ats_pushes = 0
    points_for = []
    points_against = []
    over_line_diffs = []
    ats_line_diffs = []
    for game in games:
        is_home = game["team_side"] == "home"
        team_score = game["home_score"] if is_home else game["away_score"]
        opponent_score = game["away_score"] if is_home else game["home_score"]
        points_for.append(team_score)
        points_against.append(opponent_score)
        wins += team_score > opponent_score
        losses += team_score < opponent_score
        if game["total_line"] is not None:
            margin = game["home_score"] + game["away_score"] - game["total_line"]
            over_line_diffs.append(margin)
            over_wins += margin > 0
            over_losses += margin < 0
            over_pushes += margin == 0
        if game["home_spread"] is not None:
            spread = game["home_spread"] if is_home else -game["home_spread"]
            margin = team_score + spread - opponent_score
            ats_line_diffs.append(margin)
            ats_wins += margin > 0
            ats_losses += margin < 0
            ats_pushes += margin == 0

    def average(values: list) -> float | None:
        return sum(values) / len(values) if values else None

    return {
        "games": len(games),
        "win_wins": wins,
        "win_losses": losses,
        "win_pct": wins / (wins + losses) if wins + losses else None,
        "over_wins": over_wins,
        "over_losses": over_losses,
        "over_pushes": over_pushes,
        "over_pct": over_wins / (over_wins + over_losses) if over_wins + over_losses else None,
        "over_line_diff": average(over_line_diffs),
        "ats_wins": ats_wins,
        "ats_losses": ats_losses,
        "ats_pushes": ats_pushes,
        "ats_pct": ats_wins / (ats_wins + ats_losses) if ats_wins + ats_losses else None,
        "ats_line_diff": average(ats_line_diffs),
        "avg_points_for": average(points_for),
        "avg_points_against": average(points_against),
        "point_diff": average([a - b for a, b in zip(points_for, points_against)]),
    }


def _current_ap_ranks() -> dict[int, int]:
    from sportsdataverse.mbb import espn_mbb_rankings

    rankings = espn_mbb_rankings()
    required = {"poll_short_name", "ranked", "rank", "team_id", "season"}
    missing = required.difference(rankings.columns)
    if missing:
        raise ValueError("MBB rankings missing required fields: " + ", ".join(sorted(missing)))
    ap = rankings.filter(
        (pl.col("poll_short_name") == "AP Poll")
        & (pl.col("season") == DAYTON_SCHEDULE_SEASON)
        & pl.col("ranked")
        & pl.col("rank").is_between(1, 25)
    )
    if ap.is_empty():
        raise RuntimeError("SportsDataverse returned no current-season MBB AP Top 25.")
    return {int(row["team_id"]): int(row["rank"]) for row in ap.to_dicts()}


def _payload(
    schedules: pl.DataFrame,
    team_ids_by_season: dict[int, set[int]],
    team_names: dict[int, str],
    last_n: int | None = None,
    odds_by_game: dict[str, dict] | None = None,
    team_metadata: dict[int, dict] | None = None,
    ap_ranks: dict[int, int] | None = None,
) -> dict:
    required = {
        "season",
        "game_id",
        "game_date",
        "home_id",
        "home_display_name",
        "home_score",
        "away_id",
        "away_display_name",
        "away_score",
        "status_type_completed",
    }
    missing = required.difference(schedules.columns)
    if missing:
        raise ValueError(
            "SportsDataverse MBB schedule is missing required fields: "
            + ", ".join(sorted(missing))
        )

    games_by_team: dict[tuple[int, int], list[dict]] = defaultdict(list)
    season_records: dict[tuple[int, int], list[int]] = defaultdict(lambda: [0, 0])
    names_by_team = {}
    odds_by_game = odds_by_game or {}
    for game in schedules.to_dicts():
        season = _integer(game.get("season"))
        if season != DAYTON_SCHEDULE_SEASON:
            continue
        scoped_ids = team_ids_by_season.get(season, set())
        home_id = _integer(game.get("home_id"))
        away_id = _integer(game.get("away_id"))
        if home_id in scoped_ids and game.get("home_display_name"):
            names_by_team[(season, home_id)] = game["home_display_name"]
        if away_id in scoped_ids and game.get("away_display_name"):
            names_by_team[(season, away_id)] = game["away_display_name"]

        if not game.get("status_type_completed"):
            continue
        home_score = _integer(game.get("home_score"))
        away_score = _integer(game.get("away_score"))
        if home_score is None or away_score is None:
            continue
        if home_id is not None:
            record = season_records[(season, home_id)]
            record[0] += home_score > away_score
            record[1] += home_score < away_score
        if away_id is not None:
            record = season_records[(season, away_id)]
            record[0] += away_score > home_score
            record[1] += away_score < home_score
        line = odds_by_game.get(str(game.get("game_id")), {})
        home_spread = line.get("home_spread")
        total_line = line.get("total_line")
        home_spread = float(home_spread) if home_spread is not None else None
        total_line = float(total_line) if total_line is not None else None
        game_result = {
            "date": str(game.get("game_date") or ""),
            "game_id": _integer(game.get("game_id")) or 0,
            "home_score": home_score,
            "away_score": away_score,
            "home_spread": home_spread,
            "total_line": total_line,
        }
        home_conference = (team_metadata or {}).get(home_id, {}).get("conference")
        away_conference = (team_metadata or {}).get(away_id, {}).get("conference")
        game_result["conference_game"] = bool(
            home_conference and home_conference == away_conference
        )
        if home_id in scoped_ids:
            games_by_team[(season, home_id)].append(
                {**game_result, "team_side": "home", "opponent_id": away_id}
            )
        if away_id in scoped_ids:
            games_by_team[(season, away_id)].append(
                {**game_result, "team_side": "away", "opponent_id": home_id}
            )

    max_games = max((len(games) for games in games_by_team.values()), default=0)
    rows = []
    for season in sorted(team_ids_by_season, reverse=True):
        for team_id in sorted(
            team_ids_by_season[season],
            key=lambda item: names_by_team.get((season, item), team_names.get(item, str(item))).casefold(),
        ):
            games = sorted(
                games_by_team.get((season, team_id), []),
                key=lambda game: (game["date"], game["game_id"]),
            )
            if last_n is not None:
                games = games[-last_n:]
            metrics = _performance_metrics(games)
            opponent_records = [
                season_records[(season, game["opponent_id"])]
                for game in games
                if (season, game["opponent_id"]) in season_records
            ]
            metrics["opponent_wins"] = (
                sum(record[0] for record in opponent_records) if opponent_records else None
            )
            metrics["opponent_losses"] = (
                sum(record[1] for record in opponent_records) if opponent_records else None
            )
            conference_games = [game for game in games if game["conference_game"]]
            metrics["group_wins"] = sum(
                game["home_score"] > game["away_score"] if game["team_side"] == "home"
                else game["away_score"] > game["home_score"]
                for game in conference_games
            )
            metrics["group_losses"] = len(conference_games) - metrics["group_wins"]
            for side in ("home", "away"):
                side_metrics = _performance_metrics(
                    [game for game in games if game["team_side"] == side]
                )
                metrics.update({f"{side}_{key}": value for key, value in side_metrics.items()})
            rows.append(
                {
                    "season": season,
                    "team_id": team_id,
                    "team_name": names_by_team.get(
                        (season, team_id), team_names.get(team_id, str(team_id))
                    ),
                    "conference": (team_metadata or {}).get(team_id, {}).get("conference"),
                    "ap_rank": (ap_ranks or {}).get(team_id),
                    **metrics,
                }
            )
    return {"maxGames": max_games, "rows": rows}


def _write_json(path: Path, payload: object) -> None:
    content = json.dumps(payload, separators=(",", ":"), allow_nan=False)
    size = len(content.encode("utf-8"))
    if size > MAX_JSON_BYTES:
        raise ValueError(
            f"Refusing to write {path}: {size} bytes exceeds the "
            f"{MAX_JSON_BYTES}-byte GitHub-safe JSON limit."
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _write_metrics_parts(folder: Path, name: str, payload: dict) -> set[str]:
    limit = min(METRICS_PART_MAX_BYTES, MAX_JSON_BYTES)
    rows = payload["rows"]
    parts = []
    current = []
    current_size = 2
    for row in rows:
        row_size = len(json.dumps(row, separators=(",", ":"), allow_nan=False).encode("utf-8"))
        if row_size + 2 > limit:
            raise ValueError(f"A single MBB row exceeds the {limit}-byte part limit.")
        if current and current_size + 1 + row_size > limit:
            parts.append(current)
            current = []
            current_size = 2
        current_size += row_size + (1 if current else 0)
        current.append(row)
    if current:
        parts.append(current)
    filenames = [f"{name}.part{index:03d}.json" for index in range(1, len(parts) + 1)]
    manifest = {"maxGames": payload["maxGames"], "parts": filenames, "rowCount": len(rows)}
    for filename, part in zip(filenames, parts):
        _write_json(folder / filename, part)
    _write_json(folder / f"{name}.json", manifest)
    return {f"{name}.json", *filenames}


def _export_full_and_windows(
    schedules: pl.DataFrame,
    team_ids_by_season: dict[int, set[int]],
    team_names: dict[int, str],
    folder: Path,
    odds_by_game: dict[str, dict],
    team_metadata: dict[int, dict],
    ap_ranks: dict[int, int],
) -> int:
    full = _payload(
        schedules, team_ids_by_season, team_names, odds_by_game=odds_by_game,
        team_metadata=team_metadata, ap_ranks=ap_ranks,
    )
    expected_files = _write_metrics_parts(folder, "full", full)
    for last_n in range(1, full["maxGames"]):
        expected_files.update(_write_metrics_parts(
            folder, str(last_n),
            _payload(
                schedules,
                team_ids_by_season,
                team_names,
                last_n,
                odds_by_game,
                team_metadata,
                ap_ranks,
            ),
        ))
    _prune_json_exports(folder, expected_files)
    return full["maxGames"]


def _prune_json_exports(folder: Path, expected_files: set[str]) -> None:
    if not folder.exists():
        return
    for path in folder.glob("*.json"):
        if path.name not in expected_files:
            path.unlink()


def _load_schedules() -> pl.DataFrame:
    try:
        from sportsdataverse.mbb import load_mbb_schedule
    except ImportError as error:
        raise RuntimeError(
            "MBB exports require sportsdataverse-py. Install it with "
            "'pip install --pre sportsdataverse'."
        ) from error

    schedules = load_mbb_schedule(seasons=[DAYTON_SCHEDULE_SEASON])
    if schedules.is_empty():
        raise RuntimeError("SportsDataverse returned no MBB schedule data.")
    return schedules


def _read_odds_cache() -> dict[str, dict]:
    path = OUTPUT_DIR / "odds.json"
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("history"), dict):
        raise ValueError(f"{path} has an invalid historical odds cache.")
    return payload["history"]


def _upcoming_schedule(
    schedules: pl.DataFrame, team_ids: set[int], now: datetime
) -> dict:
    if now.tzinfo is None:
        raise ValueError("MBB schedule export time must include a timezone.")
    now = now.astimezone(timezone.utc)
    required = {
        "season", "game_id", "start_date", "home_id", "away_id",
        "home_display_name", "away_display_name", "status_type_completed",
    }
    missing = required.difference(schedules.columns)
    if missing:
        raise ValueError("MBB schedule is missing fields: " + ", ".join(sorted(missing)))
    games = {}
    for row in schedules.to_dicts():
        if _integer(row.get("season")) != DAYTON_SCHEDULE_SEASON or row.get("status_type_completed"):
            continue
        home_id = _integer(row.get("home_id"))
        away_id = _integer(row.get("away_id"))
        if home_id not in team_ids and away_id not in team_ids:
            continue
        game_id = _integer(row.get("game_id"))
        try:
            start = datetime.fromisoformat(str(row["start_date"]).replace("Z", "+00:00"))
            if start.tzinfo is None:
                raise ValueError("Missing timezone")
            start = start.astimezone(timezone.utc)
        except (ValueError, TypeError):
            logger.warning("Skipping MBB game %s with invalid start time.", game_id)
            continue
        if start + CBB_VISIBLE_DURATION <= now:
            continue
        home = row.get("home_display_name")
        away = row.get("away_display_name")
        if game_id is None or home_id is None or away_id is None or not home or not away:
            logger.warning("Skipping MBB game %s with missing team details.", game_id)
            continue
        game = {
            "game_id": game_id,
            "commence_time": start.isoformat(),
            "home_team_id": home_id,
            "away_team_id": away_id,
            "home_team": str(home),
            "away_team": str(away),
        }
        if row.get("time_valid") is False:
            game["start_time_tbd"] = True
        if game_id in games and games[game_id] != game:
            raise ValueError(f"Conflicting MBB schedule entries for game {game_id}.")
        games[game_id] = game
    return {
        "source": "SportsDataverse",
        "season": DAYTON_SCHEDULE_SEASON,
        "generated_at": now.isoformat(),
        "games": sorted(games.values(), key=lambda game: (game["commence_time"], game["game_id"])),
    }


def export_mbb_results(
    schedules: pl.DataFrame,
    team_metadata: dict[int, dict],
    ap_ranks: dict[int, int],
    odds: dict,
) -> None:
    team_info = {
        team_id: {"conference": info["conference"], "ap_rank": ap_ranks.get(team_id)}
        for team_id, info in team_metadata.items()
    }
    _write_json(OUTPUT_DIR / "matchup-results.json", prediction_history(
        schedules, DAYTON_SCHEDULE_SEASON, "MBB", odds, results=True, team_info=team_info
    ))


def export_mbb_schedule(
    schedules: pl.DataFrame | None = None,
    team_metadata: dict[int, dict] | None = None,
    now: datetime | None = None,
) -> None:
    schedules = schedules if schedules is not None else _load_schedules()
    team_metadata = team_metadata if team_metadata is not None else _load_team_metadata()
    team_ids_by_season, _ = _team_scope(team_metadata)
    schedule = _upcoming_schedule(
        schedules, team_ids_by_season[DAYTON_SCHEDULE_SEASON],
        now if now is not None else datetime.now(timezone.utc),
    )
    _write_json(OUTPUT_DIR / "schedule.json", schedule)
    logger.info("Exported %s upcoming MBB schedule games.", len(schedule["games"]))


def export_mbb_data(
    schedules: pl.DataFrame | None = None, odds_payload: dict | None = None,
    team_metadata: dict[int, dict] | None = None,
    ap_ranks: dict[int, int] | None = None,
) -> None:
    schedules = schedules if schedules is not None else _load_schedules()
    team_metadata = team_metadata if team_metadata is not None else _load_team_metadata()
    ap_ranks = ap_ranks if ap_ranks is not None else _current_ap_ranks()
    team_ids_by_season, team_names = _team_scope(team_metadata)
    cached_odds = (
        odds_payload["history"] if odds_payload is not None else _read_odds_cache()
    )
    _write_json(OUTPUT_DIR / "prediction-history.json", prediction_history(
        schedules, DAYTON_SCHEDULE_SEASON, "MBB", cached_odds
    ))
    export_mbb_results(schedules, team_metadata, ap_ranks, cached_odds)
    seasons = sorted(team_ids_by_season)
    if seasons[0] != MIN_SEASON:
        raise RuntimeError(
            f"MBB data starts in {seasons[0]}, expected season {MIN_SEASON}."
        )

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    _write_json(OUTPUT_DIR / "seasons.json", seasons)
    export_mbb_schedule(schedules, team_metadata)
    for path in OUTPUT_DIR.iterdir():
        if (
            path.is_dir()
            and path.name.isdigit()
            and len(path.name) == 4
            and int(path.name) not in seasons
        ):
            for stale_export in path.glob("*.json"):
                stale_export.unlink()

    for season in seasons:
        max_games = _export_full_and_windows(
            schedules,
            {season: team_ids_by_season[season]},
            team_names,
            OUTPUT_DIR / str(season),
            cached_odds,
            team_metadata,
            ap_ranks,
        )
        logger.info(
            "Exported MBB season %s (%s teams, max %s games)",
            season,
            len(team_ids_by_season[season]),
            max_games,
        )

    max_games = _export_full_and_windows(
        schedules,
        team_ids_by_season,
        team_names,
        OUTPUT_DIR / "all",
        cached_odds,
        team_metadata,
        ap_ranks,
    )
    logger.info(
        "Exported MBB team histories (%s seasons, max %s games)",
        len(seasons),
        max_games,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schedule-only", action="store_true", help="Export upcoming matchups without refreshing odds or statistics.")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    if args.schedule_only:
        schedules = _load_schedules()
        team_metadata = _load_team_metadata()
        export_mbb_schedule(schedules, team_metadata)
        export_mbb_results(schedules, team_metadata, _current_ap_ranks(), _read_odds_cache())
    else:
        export_mbb_data()


if __name__ == "__main__":
    main()
