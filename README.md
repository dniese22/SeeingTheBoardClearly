# SeeingTheBoardClear
This repository is for code for a website to view betting trends.

## NFL odds export

GitHub Actions runs `main.py` hourly to fetch public NFL moneyline, spread, and
total odds from ESPN for each team's next unstarted game. No API key is
required. ESPN's public summary endpoint provides the sportsbook lines.

The exporter is implemented in `nfl_betting_lines.py`, which `main.py` calls.
It saves `nflBettingLines.csv` in the repository root,
`pulled_data/nflBettingLines.csv`, and `static/nflBettingLines.csv`. GitHub
Actions commits the generated CSVs and deploys the static copy to GitHub Pages.
The Betting Futures table shows the selected team's opening moneyline in
parentheses beside Win, the game total in parentheses beside the Over
percentage or record, and the selected team's spread in parentheses beside
Cover ATS. A dash means ESPN has not published a line for that matchup. The
FastAPI app also fetches lines when it starts.

You can run the workflow manually from the repository's **Actions** tab by
selecting **Update NFL Betting Lines → Run workflow**. ESPN's summary endpoint
is public and requires no API key. It currently supplies DraftKings lines for
some upcoming games; odds may not be available for every game. The endpoint is
undocumented, so its availability or response format may change. The workflow
fails instead of publishing an empty odds CSV when no lines are returned.
