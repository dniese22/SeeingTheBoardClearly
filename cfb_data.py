"""Export CFB metrics and all-team scoring averages from sportsdataverse-py."""

import argparse
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

import polars as pl

from data_logic import compute_team_metrics
from game_windows import CFB_VISIBLE_DURATION
from prediction_history import prediction_history

ROOT_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = ROOT_DIR / "static" / "data" / "cfb"
MIN_CFB_SEASON = 2023
MAX_JSON_BYTES = 90 * 1024 * 1024
POWER_FOUR = {"ACC", "BIG TEN", "BIG 12", "SEC"}
logger = logging.getLogger(__name__)


def _column(columns: list[str], *candidates: str) -> str | None:
    return next((candidate for candidate in candidates if candidate in columns), None)


def canonicalize_schedules(schedules: pl.DataFrame) -> pl.DataFrame:
    """Normalize sportsdataverse's CFB schedule fields for the shared metrics."""
    columns = schedules.columns
    aliases = {
        "season": ("season", "year"),
        "home_team": ("home_team",),
        "away_team": ("away_team",),
        "home_team_id": ("home_id", "home_team_id"),
        "away_team_id": ("away_id", "away_team_id"),
        "home_score": ("home_score", "home_points"),
        "away_score": ("away_score", "away_points"),
        "spread_line": ("spread_line", "home_team_spread", "home_spread", "spread"),
        "total_line": ("total_line", "over_under", "over_under_line", "game_total"),
        "home_conference": ("home_conference", "home_conf", "home_team_conference"),
        "away_conference": ("away_conference", "away_conf", "away_team_conference"),
        "home_ap_rank": ("home_ap_rank", "home_current_rank", "home_rank"),
        "away_ap_rank": ("away_ap_rank", "away_current_rank", "away_rank"),
        "result": ("result",),
        "week": ("week", "week_number"),
        "gameday": ("start_date", "kickoff_utc", "gameday", "game_date", "date"),
        "start_time_tbd": ("start_time_tbd",),
        "event_id": ("event_id", "espn_id", "game_id", "id"),
    }

    required = ("season", "home_team", "away_team", "home_score", "away_score")
    missing = [
        key for key in required if _column(columns, *aliases[key]) is None
    ]
    if missing:
        raise ValueError(
            "sportsdataverse CFB schedule is missing required fields: "
            + ", ".join(missing)
        )

    expressions = []
    for key, candidates in aliases.items():
        source = _column(columns, *candidates)
        if source is not None:
            expression = pl.col(source)
            if key == "spread_line" and source in (
                "home_team_spread",
                "home_spread",
            ):
                # The shared metrics expect the home margin's cover threshold.
                expression = -expression
            expression = expression.alias(key)
        else:
            expression = pl.lit(None).alias(key)
        expressions.append(expression)

    normalized = schedules.select(expressions).with_columns(
        pl.col("season").cast(pl.Int64, strict=False),
        pl.col("home_team").cast(pl.String, strict=False),
        pl.col("away_team").cast(pl.String, strict=False),
        pl.col("home_team_id").cast(pl.Int64, strict=False),
        pl.col("away_team_id").cast(pl.Int64, strict=False),
        pl.col("home_score").cast(pl.Float64, strict=False),
        pl.col("away_score").cast(pl.Float64, strict=False),
        pl.col("spread_line").cast(pl.Float64, strict=False),
        pl.col("total_line").cast(pl.Float64, strict=False),
        pl.col("home_ap_rank").cast(pl.Int64, strict=False),
        pl.col("away_ap_rank").cast(pl.Int64, strict=False),
    )
    if _column(columns, *aliases["result"]) is not None:
        normalized = normalized.with_columns(
            pl.col("result").cast(pl.Float64, strict=False)
        )
    else:
        normalized = normalized.with_columns(
            (pl.col("home_score") - pl.col("away_score")).alias("result")
        )
    return normalized


def _conference_name(value: object) -> str:
    normalized = " ".join(str(value or "").strip().upper().split())
    aliases = {
        "ATLANTIC COAST": "ACC",
        "ATLANTIC COAST CONFERENCE": "ACC",
        "BIG 10": "BIG TEN",
        "BIG TEN CONFERENCE": "BIG TEN",
        "BIG XII": "BIG 12",
        "BIG 12 CONFERENCE": "BIG 12",
        "SOUTHEASTERN": "SEC",
        "SOUTHEASTERN CONFERENCE": "SEC",
    }
    return aliases.get(normalized, normalized)


def _current_ap_ranks() -> dict[int, int]:
    try:
        from sportsdataverse.cfb import espn_cfb_rankings
    except ImportError as error:
        raise RuntimeError(
            "Current AP rankings require sportsdataverse-py. Install it with "
            "'pip install --pre sportsdataverse'."
        ) from error

    rankings = espn_cfb_rankings()
    required = {"poll_short_name", "ranked", "rank", "team_id"}
    missing = required.difference(rankings.columns)
    if missing:
        raise ValueError(
            "sportsdataverse current rankings are missing required fields: "
            + ", ".join(sorted(missing))
        )
    ap_rankings = rankings.filter(
        (pl.col("poll_short_name") == "AP Poll")
        & pl.col("ranked")
        & pl.col("rank").is_between(1, 25)
    )
    if ap_rankings.is_empty():
        raise RuntimeError("sportsdataverse returned no current AP Top 25 rankings.")
    return {
        int(row["team_id"]): int(row["rank"])
        for row in ap_rankings.select("team_id", "rank").to_dicts()
        if row.get("team_id") is not None and row.get("rank") is not None
    }


def _team_metadata(
    schedules: pl.DataFrame,
    current_ap_ranks: dict[int, int] | None = None,
    current_season: int | None = None,
) -> dict[tuple[int, str], dict]:
    current_ap_ranks = current_ap_ranks or {}
    metadata: dict[tuple[int, str], dict] = {}
    for game in schedules.to_dicts():
        season = game.get("season")
        if season is None:
            continue
        for side in ("home", "away"):
            team = game.get(f"{side}_team")
            if not team:
                continue
            conference = _conference_name(game.get(f"{side}_conference"))
            rank = game.get(f"{side}_ap_rank")
            ranked = rank is not None and 1 <= int(rank) <= 25
            current_rank = (
                current_ap_ranks.get(game.get(f"{side}_team_id"))
                if current_season == int(season)
                else None
            )
            key = (int(season), str(team))
            entry = metadata.setdefault(
                key,
                {"conference": conference or None, "is_ap_top_25": False},
            )
            if current_season == int(season):
                entry.setdefault("ap_rank", None)
            if conference in POWER_FOUR:
                entry["conference"] = conference
            elif entry["conference"] is None and conference:
                entry["conference"] = conference
            if ranked:
                entry["is_ap_top_25"] = True
            if current_rank is not None:
                entry["ap_rank"] = current_rank
                entry["is_ap_top_25"] = True
    return metadata


def _eligible_team_keys(metadata: dict[tuple[int, str], dict]) -> set[tuple[int, str]]:
    return {
        key
        for key, info in metadata.items()
        if info["conference"] in POWER_FOUR or info["is_ap_top_25"]
    }


def _payload(schedules: pl.DataFrame, metadata: dict, eligible: set, last_n=None):
    result, max_games = compute_team_metrics(schedules, last_n=last_n)
    rows = []
    for row in result.to_dicts():
        key = (int(row["season"]), str(row["team"]))
        if key in eligible:
            rows.append({**row, **metadata[key]})
    return {"maxGames": int(max_games), "rows": rows}


def _prediction_scoring_rows(schedules: pl.DataFrame, season: int) -> list[dict]:
    played = (
        schedules.select(
            "season",
            "home_team",
            "away_team",
            "home_score",
            "away_score",
        )
        .with_columns(
            pl.col("season").cast(pl.Int64, strict=False),
            pl.col("home_score").cast(pl.Float64, strict=False),
            pl.col("away_score").cast(pl.Float64, strict=False),
        )
        .filter(
            (pl.col("season") == season)
            & pl.col("home_team").is_not_null()
            & pl.col("away_team").is_not_null()
            & pl.col("home_score").is_not_null()
            & pl.col("away_score").is_not_null()
        )
    )
    team_games = pl.concat([
        played.select(
            "season",
            team=pl.col("home_team"),
            points_for=pl.col("home_score"),
            points_against=pl.col("away_score"),
        ),
        played.select(
            "season",
            team=pl.col("away_team"),
            points_for=pl.col("away_score"),
            points_against=pl.col("home_score"),
        ),
    ])
    return (
        team_games.group_by("season", "team")
        .agg(
            games=pl.len(),
            avg_points_for=pl.col("points_for").mean(),
            avg_points_against=pl.col("points_against").mean(),
            point_diff=(pl.col("points_for") - pl.col("points_against")).mean(),
        )
        .sort("team")
        .to_dicts()
    )


def _prediction_scoring_payload(schedules: pl.DataFrame, season: int) -> dict:
    return {
        "source": "sportsdataverse-py",
        "season": season,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "rows": _prediction_scoring_rows(schedules, season),
    }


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


def _export_full_and_windows(schedules, metadata, eligible, folder: Path) -> int:
    full = _payload(schedules, metadata, eligible)
    _write_json(folder / "full.json", full)
    max_games = full["maxGames"]
    for last_n in range(1, max_games):
        _write_json(
            folder / f"{last_n}.json",
            _payload(schedules, metadata, eligible, last_n),
        )
    return max_games


def _load_schedules(seasons) -> pl.DataFrame:
    try:
        from sportsdataverse.cfb import load_cfb_betting, load_cfb_schedule
    except ImportError as error:
        raise RuntimeError(
            "CFB exports require sportsdataverse-py. Install it with "
            "'pip install --pre sportsdataverse'."
        ) from error

    seasons_to_load = [seasons] if isinstance(seasons, int) else list(seasons)
    schedules = load_cfb_schedule(seasons=seasons_to_load)
    betting_seasons = [season for season in seasons_to_load if season >= 2004]
    if not betting_seasons:
        schedules = schedules.with_columns(
            pl.lit(None).alias("home_team_spread"),
            pl.lit(None).alias("over_under"),
        )
        return canonicalize_schedules(schedules)
    betting = load_cfb_betting(seasons=betting_seasons)
    required_betting_columns = {
        "game_id",
        "season",
        "home_team_spread",
        "over_under",
    }
    missing = required_betting_columns.difference(betting.columns)
    if missing:
        raise ValueError(
            "sportsdataverse CFB betting data is missing required fields: "
            + ", ".join(sorted(missing))
        )
    betting_lines = betting.select(
        "game_id",
        "season",
        "home_team_spread",
        "over_under",
    ).unique(subset=["game_id", "season"], keep="first")
    schedules = schedules.join(
        betting_lines,
        on=["game_id", "season"],
        how="left",
        validate="1:1",
    )
    return canonicalize_schedules(schedules)


def _parse_game_time(value: object) -> datetime | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _current_futures(
    schedules: pl.DataFrame, current_ap_ranks: dict[int, int] | None = None
) -> dict:
    now = datetime.now(timezone.utc)
    if schedules.is_empty():
        return {"season": now.year, "week": None, "games": []}

    season = now.year
    current = schedules.filter(pl.col("season") == season)
    if current.is_empty():
        return {"season": season, "week": None, "games": []}
    metadata = _team_metadata(
        current,
        current_ap_ranks=current_ap_ranks,
        current_season=season,
    )

    candidates = []
    for game in current.to_dicts():
        if not game.get("home_team") or not game.get("away_team"):
            continue
        kickoff = _parse_game_time(game.get("gameday"))
        if kickoff is None or kickoff + CFB_VISIBLE_DURATION <= now:
            continue
        home_info = metadata.get((season, str(game["home_team"])), {})
        away_info = metadata.get((season, str(game["away_team"])), {})
        home_conference = _conference_name(
            game.get("home_conference") or home_info.get("conference")
        )
        away_conference = _conference_name(
            game.get("away_conference") or away_info.get("conference")
        )
        home_rank = game.get("home_ap_rank")
        away_rank = game.get("away_ap_rank")
        if home_info.get("ap_rank") is not None:
            home_rank = home_info["ap_rank"]
        if away_info.get("ap_rank") is not None:
            away_rank = away_info["ap_rank"]
        home_eligible = home_conference in POWER_FOUR or (
            home_rank is not None and 1 <= int(home_rank) <= 25
        )
        away_eligible = away_conference in POWER_FOUR or (
            away_rank is not None and 1 <= int(away_rank) <= 25
        )
        if not home_eligible and not away_eligible:
            continue
        game["kickoff_utc"] = kickoff
        game["home_eligible"] = home_eligible
        game["away_eligible"] = away_eligible
        game["home_conference"] = home_conference
        game["away_conference"] = away_conference
        game["home_ap_rank"] = home_rank
        game["away_ap_rank"] = away_rank
        candidates.append(game)

    candidates.sort(key=lambda game: game["kickoff_utc"])

    next_game_by_team = {}
    for game in candidates:
        if game["home_eligible"]:
            next_game_by_team.setdefault(game["home_team"], game)
        if game["away_eligible"]:
            next_game_by_team.setdefault(game["away_team"], game)

    selected = {}
    for team, game in next_game_by_team.items():
        key = (game.get("week"), game["gameday"], game["away_team"], game["home_team"])
        selected[key] = game

    games = []
    for game in selected.values():
        games.append(
            {
                "event_id": str(game["event_id"]) if game.get("event_id") is not None else None,
                "away_team": game["away_team"],
                "home_team": game["home_team"],
                "away_conference": game.get("away_conference") or None,
                "home_conference": game.get("home_conference") or None,
                "away_ap_rank": game.get("away_ap_rank"),
                "home_ap_rank": game.get("home_ap_rank"),
                "week": game.get("week"),
                "gameday": str(game["gameday"])[:10] if game.get("gameday") else None,
                "commence_time": (
                    game["kickoff_utc"].isoformat()
                    if len(str(game["gameday"]).strip()) > 10
                    and game.get("start_time_tbd") is not True else None
                ),
            }
        )
    games.sort(key=lambda game: (game["gameday"] or "", game["away_team"]))
    weeks = [int(game["week"]) for game in games if game.get("week") is not None]
    return {
        "season": season,
        "week": min(weeks) if weeks else None,
        "games": games,
    }


def _cfb_results_payload(schedules: pl.DataFrame, season: int, current_ap_ranks: dict) -> dict:
    team_info = {
        key: {"conference": info["conference"], "ap_rank": info.get("ap_rank")}
        for key, info in _team_metadata(
            schedules.filter(pl.col("season") == season), current_ap_ranks, season
        ).items()
    }
    payload = prediction_history(
        schedules, season, "CFB", results=True, team_info=team_info
    )
    # Same scope as the Matchup table's filters: Power 4 or AP Top 25 teams.
    payload["games"] = [
        game for game in payload["games"]
        if any(
            game[f"{side}_conference"] in POWER_FOUR or game[f"{side}_ap_rank"] is not None
            for side in ("home", "away")
        )
    ]
    return payload


def export_cfb_data(
    futures_only: bool = False,
    prediction_scoring_only: bool = False,
) -> None:
    current_season = datetime.now(timezone.utc).year
    if futures_only and prediction_scoring_only:
        raise ValueError("Choose either futures-only or prediction-scoring-only.")
    if prediction_scoring_only:
        schedules = _load_schedules([current_season])
        _write_json(
            OUTPUT_DIR / "prediction-scoring.json",
            _prediction_scoring_payload(schedules, current_season),
        )
        return
    current_ap_ranks = _current_ap_ranks()
    if futures_only:
        schedules = _load_schedules([current_season])
        _write_json(
            OUTPUT_DIR / "prediction-scoring.json",
            _prediction_scoring_payload(schedules, current_season),
        )
        _write_json(
            OUTPUT_DIR / "futures.json",
            _current_futures(schedules, current_ap_ranks),
        )
        _write_json(
            OUTPUT_DIR / "matchup-results.json",
            _cfb_results_payload(schedules, current_season, current_ap_ranks),
        )
        return

    schedules = _load_schedules(
        list(range(MIN_CFB_SEASON, current_season + 1))
    ).filter(pl.col("season") >= MIN_CFB_SEASON)
    _write_json(
        OUTPUT_DIR / "prediction-scoring.json",
        _prediction_scoring_payload(schedules, current_season),
    )
    _write_json(OUTPUT_DIR / "prediction-history.json", prediction_history(schedules, current_season, "CFB"))
    _write_json(
        OUTPUT_DIR / "matchup-results.json",
        _cfb_results_payload(schedules, current_season, current_ap_ranks),
    )
    metadata = _team_metadata(schedules, current_ap_ranks, current_season)
    eligible = _eligible_team_keys(metadata)
    measured, _ = compute_team_metrics(schedules)
    measured_keys = {
        (int(row["season"]), str(row["team"])) for row in measured.to_dicts()
    }
    eligible &= measured_keys
    if not eligible:
        raise RuntimeError(
            "sportsdataverse returned no Power 4 or AP Top 25 teams with "
            "completed games and betting lines."
        )

    seasons = sorted({season for season, _ in eligible} | {current_season})
    _write_json(OUTPUT_DIR / "seasons.json", seasons)
    for season in seasons:
        season_schedules = schedules.filter(pl.col("season") == season)
        season_eligible = {key for key in eligible if key[0] == season}
        _export_full_and_windows(
            season_schedules,
            metadata,
            season_eligible,
            OUTPUT_DIR / str(season),
        )
        logger.info("Exported CFB season %s (%s teams)", season, len(season_eligible))

    _export_full_and_windows(
        schedules,
        metadata,
        eligible,
        OUTPUT_DIR / "all",
    )
    _write_json(
        OUTPUT_DIR / "futures.json",
        _current_futures(
            schedules.filter(pl.col("season") == current_season),
            current_ap_ranks,
        ),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--futures-only",
        action="store_true",
        help="Refresh current CFB scoring data and next-game matchups.",
    )
    group.add_argument(
        "--prediction-scoring-only",
        action="store_true",
        help="Refresh current-season scoring averages for every CFB team.",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    export_cfb_data(
        futures_only=args.futures_only,
        prediction_scoring_only=args.prediction_scoring_only,
    )


if __name__ == "__main__":
    main()
