"""Export scoped NCAA Division I men's basketball score history."""

import json
import logging
from collections import defaultdict
from pathlib import Path

import polars as pl

ROOT_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = ROOT_DIR / "static" / "data" / "mbb"
MIN_SEASON = 2027
DAYTON_SCHEDULE_SEASON = 2027
DAYTON_TEAM_ID = 2168
CONFERENCE_IDS = {2, 3, 7, 8, 23}
MAX_JSON_BYTES = 90 * 1024 * 1024
logger = logging.getLogger(__name__)


def _integer(value: object) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _team_scope(
    schedules: pl.DataFrame,
) -> tuple[dict[int, set[int]], dict[int, str], set[int]]:
    required = {
        "season",
        "home_id",
        "home_conference_id",
        "home_display_name",
        "away_id",
        "away_conference_id",
        "away_display_name",
    }
    missing = required.difference(schedules.columns)
    if missing:
        raise ValueError(
            "SportsDataverse MBB schedule is missing required fields: "
            + ", ".join(sorted(missing))
        )

    games = schedules.filter(
        pl.col("season") == DAYTON_SCHEDULE_SEASON
    ).to_dicts()
    dayton_games = [
        game
        for game in games
        if game["season"] == DAYTON_SCHEDULE_SEASON
        and DAYTON_TEAM_ID in (game["home_id"], game["away_id"])
    ]
    if not dayton_games:
        raise RuntimeError(
            f"No Dayton games found in the {DAYTON_SCHEDULE_SEASON} schedule."
        )

    dayton_team_ids = {DAYTON_TEAM_ID}
    for game in dayton_games:
        dayton_team_ids.add(
            game["away_id"] if game["home_id"] == DAYTON_TEAM_ID else game["home_id"]
        )

    team_ids_by_season: dict[int, set[int]] = defaultdict(set)
    team_names: dict[int, str] = {}
    for game in games:
        season = _integer(game.get("season"))
        if season is None:
            continue
        for side in ("home", "away"):
            team_id = _integer(game.get(f"{side}_id"))
            if team_id is None:
                continue
            conference_id = _integer(game.get(f"{side}_conference_id"))
            if conference_id not in CONFERENCE_IDS and team_id not in dayton_team_ids:
                continue
            team_ids_by_season[season].add(team_id)
            name = game.get(f"{side}_display_name")
            if name:
                team_names[team_id] = str(name)

    if not team_ids_by_season:
        raise RuntimeError("No teams matched the configured MBB data scope.")
    return dict(team_ids_by_season), team_names, dayton_team_ids


def _payload(
    schedules: pl.DataFrame,
    team_ids_by_season: dict[int, set[int]],
    team_names: dict[int, str],
    last_n: int | None = None,
    odds_by_game: dict[str, dict] | None = None,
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
        if home_id in scoped_ids:
            games_by_team[(season, home_id)].append(
                {**game_result, "team_side": "home"}
            )
        if away_id in scoped_ids:
            games_by_team[(season, away_id)].append(
                {**game_result, "team_side": "away"}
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
            wins = sum(
                (game["home_score"] > game["away_score"])
                if game["team_side"] == "home"
                else (game["away_score"] > game["home_score"])
                for game in games
            )
            losses = sum(
                (game["home_score"] < game["away_score"])
                if game["team_side"] == "home"
                else (game["away_score"] < game["home_score"])
                for game in games
            )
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
                total_line = game["total_line"]
                if total_line is not None:
                    total = game["home_score"] + game["away_score"]
                    over_line_diffs.append(total - total_line)
                    if total > total_line:
                        over_wins += 1
                    elif total < total_line:
                        over_losses += 1
                    else:
                        over_pushes += 1
                home_spread = game["home_spread"]
                if home_spread is not None:
                    team_spread = home_spread if is_home else -home_spread
                    ats_margin = team_score + team_spread - opponent_score
                    ats_line_diffs.append(ats_margin)
                    if ats_margin > 0:
                        ats_wins += 1
                    elif ats_margin < 0:
                        ats_losses += 1
                    else:
                        ats_pushes += 1
            game_count = len(games)
            rows.append(
                {
                    "season": season,
                    "team_id": team_id,
                    "team_name": names_by_team.get(
                        (season, team_id), team_names.get(team_id, str(team_id))
                    ),
                    "games": game_count,
                    "win_wins": wins,
                    "win_losses": losses,
                    "win_pct": wins / (wins + losses) if wins + losses else None,
                    "over_wins": over_wins,
                    "over_losses": over_losses,
                    "over_pushes": over_pushes,
                    "over_pct": (
                        over_wins / (over_wins + over_losses)
                        if over_wins + over_losses
                        else None
                    ),
                    "over_line_diff": (
                        sum(over_line_diffs) / len(over_line_diffs)
                        if over_line_diffs
                        else None
                    ),
                    "ats_wins": ats_wins,
                    "ats_losses": ats_losses,
                    "ats_pushes": ats_pushes,
                    "ats_pct": (
                        ats_wins / (ats_wins + ats_losses)
                        if ats_wins + ats_losses
                        else None
                    ),
                    "ats_line_diff": (
                        sum(ats_line_diffs) / len(ats_line_diffs)
                        if ats_line_diffs
                        else None
                    ),
                    "avg_points_for": (
                        sum(points_for) / game_count
                        if game_count
                        else None
                    ),
                    "avg_points_against": (
                        sum(points_against) / game_count
                        if game_count
                        else None
                    ),
                    "point_diff": (
                        sum(
                            points_for[index] - points_against[index]
                            for index in range(game_count)
                        )
                        / game_count
                        if game_count
                        else None
                    ),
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


def _export_full_and_windows(
    schedules: pl.DataFrame,
    team_ids_by_season: dict[int, set[int]],
    team_names: dict[int, str],
    folder: Path,
    odds_by_game: dict[str, dict],
) -> int:
    full = _payload(
        schedules, team_ids_by_season, team_names, odds_by_game=odds_by_game
    )
    _write_json(folder / "full.json", full)
    for last_n in range(1, full["maxGames"]):
        _write_json(
            folder / f"{last_n}.json",
            _payload(
                schedules,
                team_ids_by_season,
                team_names,
                last_n,
                odds_by_game,
            ),
        )
    expected_files = {"full.json"} | {
        f"{last_n}.json" for last_n in range(1, full["maxGames"])
    }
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


def export_mbb_data(
    schedules: pl.DataFrame | None = None, odds_payload: dict | None = None
) -> None:
    schedules = schedules if schedules is not None else _load_schedules()
    team_ids_by_season, team_names, _ = _team_scope(schedules)
    cached_odds = (
        odds_payload["history"] if odds_payload is not None else _read_odds_cache()
    )
    seasons = sorted(team_ids_by_season)
    if seasons[0] != MIN_SEASON:
        raise RuntimeError(
            f"MBB data starts in {seasons[0]}, expected season {MIN_SEASON}."
        )

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    _write_json(OUTPUT_DIR / "seasons.json", seasons)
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
    )
    logger.info(
        "Exported MBB team histories (%s seasons, max %s games)",
        len(seasons),
        max_games,
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    export_mbb_data()


if __name__ == "__main__":
    main()
