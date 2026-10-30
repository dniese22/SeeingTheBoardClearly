# SeeingTheBoardClear
This repository is for code for a website to view betting trends.

## NFL odds export

GitHub Actions runs hourly at the top of each UTC hour to fetch public NFL
moneyline, spread, and total odds from ESPN for each team's next unstarted game.
The same workflow refreshes the Betting Futures matchup list, so it includes
each team's next game even when teams have byes or their next games fall in
different weeks. GitHub may delay scheduled workflow starts, and the new data
appears on the site after the workflow and Pages deployment complete. No API
key is required.

The exporter is implemented in `nfl_betting_lines.py`, which `main.py` calls.
It saves `nflBettingLines.csv` in the repository root,
`pulled_data/nflBettingLines.csv`, and `static/nflBettingLines.csv`. GitHub
Actions commits the generated CSVs and deploys the static copy to GitHub Pages.
The Betting Futures table shows the selected team's opening moneyline in
parentheses beside Win, the game total in parentheses beside the Over
percentage or record, and the selected team's spread in parentheses beside
Cover ATS. Record is the default display in both tables. Futures Over records
identify the away and home teams by their abbreviations. Over and Cover ATS
also show bracketed average point differences:
game total minus total line, and team score minus opponent score, respectively.
In Futures Record mode, the over/under line and its average point difference
share a dedicated final line in the Over cell.
Positive values indicate points above the total or points outscored. These
averages follow the Previous Games slider and, in Betting History, the
Overall/Home/Away selection. Futures Over averages the two teams' total-line
differences; Futures Cover ATS selects the team with the higher historical
scoring differential and shows that team's scoring difference. A dash means
ESPN has not published a line for that matchup. The FastAPI app also fetches
lines when it starts.

Betting History also includes an Avg Points For/Against column after Cover ATS,
displaying the two averages on separate lines as `For: points for` and
`Against: points against`. These averages
follow the Previous Games slider and the Overall/Home/Away selection, and are
not included in Risk Scale coloring or the Higher Than filter.
Betting Futures also shows implied team totals in away/home order, calculated
from the game total and each team's signed spread: `(game total - team spread) / 2`.
Its Average vs. Implied TT column shows each team's historical average points
scored minus its implied total, with one team per line.
The visible-column controls use compact labels such as `Avg Points F/A`,
`Avg vs. Imp TT`, and `Imp TT`.
Table cells show no more than three lines of content. On narrow screens, the
Team or Matchup column stays fixed while the remaining columns scroll horizontally.
In the Futures table on phones, team abbreviations stack within a compact Matchup
column; desktop matchups retain their single-line layout. The Matchup heading
stays on one line. Column headings expand as needed to show every word, and
table cells wrap between words rather than splitting them.

You can run the workflow manually from the repository's **Actions** tab by
selecting **Update NFL Betting Lines → Run workflow**. ESPN's summary endpoint
is public and requires no API key. It currently supplies DraftKings lines for
some upcoming games; odds may not be available for every game. The endpoint is
undocumented, so its availability or response format may change. The workflow
fails instead of publishing an empty odds CSV when no lines are returned.
