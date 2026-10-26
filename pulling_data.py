"""Export nflreadpy datasets to CSV files in pulled_data/."""
from pathlib import Path

import nflreadpy as nfl
import polars as pl


OUTPUT_DIR = Path(__file__).resolve().parent / "pulled_data"
LOADERS = {
    "load_player_stats": (nfl.load_player_stats, {"seasons": True}),
    "load_team_stats": (nfl.load_team_stats, {"seasons": True}),
    "load_schedules": (nfl.load_schedules, {"seasons": True}),
    "load_players": (nfl.load_players, {}),
    "load_rosters": (nfl.load_rosters, {"seasons": True}),
    "load_rosters_weekly": (nfl.load_rosters_weekly, {"seasons": True}),
    "load_nextgen_stats": (nfl.load_nextgen_stats, {"seasons": True}),
}


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    for name, (loader, options) in LOADERS.items():
        data: pl.DataFrame = loader(**options)
        output_path = OUTPUT_DIR / f"{name}.csv"
        data.write_csv(output_path)
        print(f"{output_path.name}: {data.height:,} rows")


if __name__ == "__main__":
    main()
