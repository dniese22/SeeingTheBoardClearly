"""Load NFL schedules and calculate data for the static site export."""
import logging
from datetime import date, datetime, time as datetime_time, timedelta, timezone

import nflreadpy as nfl
import polars as pl

from game_windows import NFL_VISIBLE_DURATION

logger = logging.getLogger(__name__)

MIN_DATA_SEASON = 2016


def load_schedules() -> pl.DataFrame:
    """Fresh, uncached schedules load from the minimum supported season onward."""
    seasons = range(MIN_DATA_SEASON, int(nfl.get_current_season()) + 1)
    return nfl.load_schedules(seasons=list(seasons))


def get_seasons(schedules: pl.DataFrame) -> list[int]:
    return (
        schedules.select(pl.col("season").drop_nulls().unique().sort())
        .to_series()
        .to_list()
    )


def _season_team_records(schedules: pl.DataFrame) -> pl.DataFrame:
    played_games = (
        schedules.select(
            "season",
            "home_team",
            "away_team",
            "home_score",
            "away_score",
        )
        .with_columns(
            pl.col("home_score").cast(pl.Float64, strict=False),
            pl.col("away_score").cast(pl.Float64, strict=False),
        )
        .filter(
            pl.col("season").is_not_null()
            & pl.col("home_team").is_not_null()
            & pl.col("away_team").is_not_null()
            & pl.col("home_score").is_not_null()
            & pl.col("away_score").is_not_null()
        )
    )
    team_games = pl.concat(
        [
            played_games.select(
                "season",
                team=pl.col("home_team"),
                win=pl.col("home_score") > pl.col("away_score"),
                loss=pl.col("home_score") < pl.col("away_score"),
            ),
            played_games.select(
                "season",
                team=pl.col("away_team"),
                win=pl.col("away_score") > pl.col("home_score"),
                loss=pl.col("away_score") < pl.col("home_score"),
            ),
        ]
    )
    return team_games.group_by("season", "team").agg(
        wins=pl.col("win").sum(),
        losses=pl.col("loss").sum(),
    )


def compute_opponent_records(schedules: pl.DataFrame) -> pl.DataFrame:
    """Return each team's full-season opponent W-L, counting each matchup."""
    played_games = (
        schedules.select(
            "season",
            "home_team",
            "away_team",
            "home_score",
            "away_score",
        )
        .with_columns(
            pl.col("home_score").cast(pl.Float64, strict=False),
            pl.col("away_score").cast(pl.Float64, strict=False),
        )
        .filter(
            pl.col("season").is_not_null()
            & pl.col("home_team").is_not_null()
            & pl.col("away_team").is_not_null()
            & pl.col("home_score").is_not_null()
            & pl.col("away_score").is_not_null()
        )
    )
    team_games = pl.concat(
        [
            played_games.select(
                "season",
                team=pl.col("home_team"),
                opponent=pl.col("away_team"),
            ),
            played_games.select(
                "season",
                team=pl.col("away_team"),
                opponent=pl.col("home_team"),
            ),
        ]
    )
    opponent_records = _season_team_records(schedules).select(
        "season",
        opponent=pl.col("team"),
        opponent_wins=pl.col("wins"),
        opponent_losses=pl.col("losses"),
    )
    return (
        team_games.join(opponent_records, on=["season", "opponent"], how="left")
        .group_by("season", "team")
        .agg(
            opponent_wins=pl.col("opponent_wins").sum(),
            opponent_losses=pl.col("opponent_losses").sum(),
        )
    )


def schedule_kickoff_utc(gameday: object, gametime: object) -> datetime:
    game_date = date.fromisoformat(str(gameday)[:10])
    start_time = (
        gametime
        if isinstance(gametime, datetime_time)
        else datetime_time.fromisoformat(str(gametime))
    )
    first_sunday = date(game_date.year, 3, 1)
    dst_start = first_sunday + timedelta(days=(6 - first_sunday.weekday()) % 7 + 7)
    dst_end = date(game_date.year, 11, 1)
    dst_end += timedelta(days=(6 - dst_end.weekday()) % 7)
    eastern_offset = -4 if dst_start <= game_date < dst_end else -5
    eastern_timezone = timezone(timedelta(hours=eastern_offset))
    return datetime.combine(game_date, start_time, tzinfo=eastern_timezone).astimezone(
        timezone.utc
    )


def get_next_unplayed_games(
    schedules: pl.DataFrame, season: int, now: datetime
) -> list[dict]:
    """Return each team's next unstarted game, grouped into unique matchups."""
    if now.tzinfo is None:
        raise ValueError("'now' must include timezone information.")
    now = now.astimezone(timezone.utc)
    upcoming = schedules.filter(
        (pl.col("season") == season)
        & pl.col("result").is_null()
        & pl.col("home_team").is_not_null()
        & pl.col("away_team").is_not_null()
        & pl.col("gameday").is_not_null()
        & pl.col("gametime").is_not_null()
    )
    if upcoming.is_empty():
        return []

    candidates = []
    for game in upcoming.to_dicts():
        try:
            kickoff = schedule_kickoff_utc(game["gameday"], game["gametime"])
        except (TypeError, ValueError):
            logger.warning(
                "Skipping unplayed game %s at %s because its date or time is invalid.",
                game.get("away_team"),
                game.get("home_team"),
            )
            continue
        if kickoff + NFL_VISIBLE_DURATION <= now:
            continue
        game["kickoff_utc"] = kickoff
        candidates.append(game)

    candidates.sort(key=lambda game: game["kickoff_utc"])
    next_game_by_team = {}
    for game in candidates:
        for team in (game["away_team"], game["home_team"]):
            next_game_by_team.setdefault(str(team), game)

    selected_games = {}
    for team, game in next_game_by_team.items():
        game_key = (
            game["season"],
            game.get("week"),
            game["gameday"],
            game["gametime"],
            game["away_team"],
            game["home_team"],
        )
        selected_games.setdefault(game_key, {"game": game, "teams": set()})[
            "teams"
        ].add(team)
    return sorted(
        selected_games.values(),
        key=lambda selected: selected["game"]["kickoff_utc"],
    )


def get_next_week_games(
    schedules: pl.DataFrame, now: datetime | None = None
) -> dict:
    """Return the next unstarted game for each team in the current season."""
    season = int(nfl.get_current_season())
    selected_games = get_next_unplayed_games(
        schedules, season, now or datetime.now(timezone.utc)
    )
    weeks = [
        int(selected["game"]["week"])
        for selected in selected_games
        if selected["game"].get("week") is not None
    ]
    games = [
        {
            "away_team": selected["game"]["away_team"],
            "home_team": selected["game"]["home_team"],
            "commence_time": selected["game"]["kickoff_utc"].isoformat(),
        }
        for selected in selected_games
    ]
    return {
        "season": season,
        "week": min(weeks) if weeks else None,
        "games": games,
    }


def compute_team_metrics(schedules: pl.DataFrame, last_n: int | None = None):
    """Return per-team season metrics and the maximum games played."""
    required = [
        "season",
        "home_team",
        "away_team",
        "home_score",
        "away_score",
        "spread_line",
        "total_line",
        "result",
    ]
    order_columns = [column for column in ("week", "gameday") if column in schedules.columns]
    # A game is in-division (NFL) or in-conference (CFB) per whichever fields the schedule has.
    if "div_game" in schedules.columns:
        same_group = pl.col("div_game").cast(pl.Float64, strict=False) == 1
    elif {"home_conference", "away_conference"} <= set(schedules.columns):
        same_group = (
            pl.col("home_conference").is_not_null()
            & (pl.col("home_conference") == pl.col("away_conference"))
        )
    else:
        same_group = pl.lit(False)
    games = schedules.with_columns(same_group.fill_null(False).alias("same_group")).select(
        required + order_columns + ["same_group"]
    ).filter(
        pl.col("season").is_not_null()
        & pl.col("home_team").is_not_null()
        & pl.col("away_team").is_not_null()
        & pl.col("home_score").is_not_null()
        & pl.col("away_score").is_not_null()
        & pl.col("spread_line").is_not_null()
        & pl.col("total_line").is_not_null()
        & pl.col("result").is_not_null()
    )
    games = games.with_columns(
        pl.col("result").cast(pl.Float64, strict=False).alias("result_num")
    ).filter(pl.col("result_num").is_not_null())

    order_expressions = [pl.col(column) for column in order_columns]
    over_game = pl.col("home_score") + pl.col("away_score") > pl.col("total_line")
    home = games.select(
        *order_expressions,
        season=pl.col("season"),
        team=pl.col("home_team"),
        opponent=pl.col("away_team"),
        venue=pl.lit("home"),
        same_group=pl.col("same_group"),
        win=pl.col("result_num") > 0,
        over_game=over_game,
        points_for=pl.col("home_score"),
        points_against=pl.col("away_score"),
        over_line_diff=(
            pl.col("home_score") + pl.col("away_score") - pl.col("total_line")
        ),
        point_diff=pl.col("home_score") - pl.col("away_score"),
        ats=pl.when(pl.col("result_num") == pl.col("spread_line"))
        .then(None)
        .otherwise(pl.col("result_num") > pl.col("spread_line")),
    )
    away = games.select(
        *order_expressions,
        season=pl.col("season"),
        team=pl.col("away_team"),
        opponent=pl.col("home_team"),
        venue=pl.lit("away"),
        same_group=pl.col("same_group"),
        win=pl.col("result_num") < 0,
        over_game=over_game,
        points_for=pl.col("away_score"),
        points_against=pl.col("home_score"),
        over_line_diff=(
            pl.col("home_score") + pl.col("away_score") - pl.col("total_line")
        ),
        point_diff=pl.col("away_score") - pl.col("home_score"),
        ats=pl.when(pl.col("result_num") == pl.col("spread_line"))
        .then(None)
        .otherwise(pl.col("result_num") < pl.col("spread_line")),
    )
    opponent_records = _season_team_records(schedules).select(
        "season",
        opponent=pl.col("team"),
        opponent_wins=pl.col("wins"),
        opponent_losses=pl.col("losses"),
    )
    stacked = pl.concat([home, away]).join(
        opponent_records,
        on=["season", "opponent"],
        how="left",
    )

    if stacked.is_empty():
        return stacked, 0

    sort_columns = ["season", "team"] + order_columns
    stacked = (
        stacked.sort(sort_columns)
        .with_row_index("_row")
        .with_columns(
            pl.col("_row")
            .rank("ordinal", descending=True)
            .over(["season", "team"])
            .alias("games_back")
        )
    )
    max_games = int(stacked.group_by("season", "team").len()["len"].max())

    if last_n is not None and last_n > 0:
        stacked = stacked.filter(pl.col("games_back") <= last_n)

    metrics = {
        "win": pl.col("win"),
        "over": pl.col("over_game"),
        "ats": pl.col("ats"),
    }
    averages = {
        "win_pct": "win",
        "over_pct": "over_game",
        "ats_pct": "ats",
        "avg_points_for": "points_for",
        "avg_points_against": "points_against",
        "over_line_diff": "over_line_diff",
        "point_diff": "point_diff",
    }
    aggregations = {
        "games": pl.len(),
        "win_pct": metrics["win"].mean(),
        "over_pct": metrics["over"].mean(),
        "ats_pct": metrics["ats"].mean(),
        "opponent_wins": pl.col("opponent_wins").sum(),
        "opponent_losses": pl.col("opponent_losses").sum(),
        "group_wins": (pl.col("win") & pl.col("same_group")).sum(),
        "group_losses": (~pl.col("win") & pl.col("same_group")).sum(),
        "pushes": metrics["ats"].is_null().sum(),
        "avg_points_for": pl.col("points_for").mean(),
        "avg_points_against": pl.col("points_against").mean(),
        "over_line_diff": pl.col("over_line_diff").mean(),
        "point_diff": pl.col("point_diff").mean(),
    }
    for venue in ("home", "away"):
        venue_filter = pl.col("venue") == venue
        aggregations.update(
            {
                f"{venue}_{name}": pl.col(column)
                .filter(venue_filter)
                .mean()
                for name, column in averages.items()
            }
        )
    for venue in ("overall", "home", "away"):
        venue_filter = (
            pl.lit(True) if venue == "overall" else pl.col("venue") == venue
        )
        prefix = "" if venue == "overall" else f"{venue}_"
        for name, expression in metrics.items():
            outcomes = expression.filter(venue_filter)
            aggregations[f"{prefix}{name}_wins"] = outcomes.sum()
            aggregations[f"{prefix}{name}_losses"] = (~outcomes).sum()

    result = (
        stacked.group_by("season", "team")
        .agg(**aggregations)
        .with_columns(cover_pct=pl.col("ats_pct"))
        .sort("season", "team")
    )
    return result, max_games