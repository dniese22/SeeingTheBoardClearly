# SeeingTheBoardClear
This repository is for code for a website to view betting trends.

The `teamrankings_mbb.py` exporter pulls public NCAA basketball win/loss, ATS,
and over/under trend tables beginning with the 2019-20 season and saves a static
cache at `static/data/mbb/teamrankings.json`. In the CBB tab, **TeamRankings**
shows each season's win/ATS/over-under records, percentages, margin of victory,
ATS margin, and total margin. Run `python teamrankings_mbb.py --start-season
2019` to refresh the cache. The exporter honors TeamRankings' 10-second crawl
delay; use `--no-delay` only for testing. These are season-level team trends,
not per-game prediction inputs.

The CBB and CFB **Predictions** tables use team scoring averages and actual
game totals/spreads when available. They show a dash when a matchup is missing
an input, and the status line reports prediction coverage; they do not
substitute season trend percentages or fabricate betting lines.

NFL Team Stats is maintained from the 2016 season onward, and CFB
Team Stats from the 2023 season onward. Seasonal data pulls and exports
use those cutoffs.

The static frontend keeps shared state and event handlers in `static/app.js`,
shared data loading and table rendering in `static/data.js` and
`static/table.js`, and league-specific helpers in `static/nfl.js`,
`static/cfb.js`, and `static/mbb.js`. These scripts share page state and must
load before `app.js`, as ordered in `static/index.html`.

## Manual full refresh

After these workflow changes are published, select **Actions → Run All Betting
Updates → Run workflow**, using the `main` branch, to refresh all production
data and deploy the results to GitHub Pages. It runs the general data export,
NFL lines and team totals, CFB lines and team totals, CBB odds, and CBB schedule
followed by college SportsGameOdds in sequence. Each refresh checks out the
latest `main` so it includes earlier updates.

The workflow itself has no schedule and does not change the existing refresh
schedules. It uses the existing `ODDS_API_KEY` and `SPORTSGAMEODDS_API_KEY`
secrets. Running it can consume API credits; existing daily team-total request
limits still apply. If a refresh fails, later refreshes and deployment are
still attempted, and the overall run reports the failure. Check individual
jobs for details. Shared publishing concurrency can cause a queued update to
be replaced by another run; check the results and rerun if necessary.

## NFL odds export

GitHub Actions runs hourly at the top of each UTC hour to fetch public NFL
moneyline, spread, and total odds from ESPN for each team's next unstarted game.
The same workflow refreshes the Matchup Stats matchup list, so it includes
each team's next game even when teams have byes or their next games fall in
different weeks. GitHub may delay scheduled workflow starts, and the new data
appears on the site after the workflow and Pages deployment complete. No API
key is required.

The exporter is implemented in `nfl_betting_lines.py`, which `main.py` calls.
It saves `nflBettingLines.csv` in the repository root,
`pulled_data/nflBettingLines.csv`, and `static/nflBettingLines.csv`. GitHub
Actions commits the generated CSVs and deploys the static copy to GitHub Pages.
The Matchup Stats table shows the selected team's opening moneyline in
parentheses beside Win, the game total in parentheses beside the Over
percentage or record, and the selected team's spread in parentheses beside
Cover ATS. Record is the default display in both tables. Matchup Stats Over records
identify the away and home teams by their abbreviations. Over and Cover ATS
also show bracketed average point differences:
game total minus total line, and team score minus opponent score, respectively.
In Matchup Stats Record mode, the over/under line and its average point difference
share a dedicated final line in the Over cell.
Positive values indicate points above the total or points outscored. These
averages follow the Previous Games slider and, in Team Stats, the
Overall/Home/Away selection. Matchup Stats Over averages the two teams' total-line
differences; Matchup Stats Cover ATS selects the team with the higher historical
scoring differential and shows that team's scoring difference. A dash means
ESPN has not published a line for that matchup. The FastAPI app also fetches
lines when it starts.

For NFL, CFB, and MBB Matchup Stats, **Avg Scored vs Opp Avg Allowed** shows each
team's average points scored minus its opponent's average points allowed,
using the selected Previous Games window. Either team's result is shown as a
dash if one of its two averages is unavailable.

**Avg Combined Scored vs. Over**, next to Team Totals, adds both teams' average
points scored and subtracts the matchup's over/under line. A positive value is
above the line; a negative value is below it. The averages use the selected
Previous Games window. A dash indicates a missing team average or game total.

**Avg Scored vs. Avg Scored** shows the team with the higher average points
scored and its advantage, using the selected Previous Games window. Equal
averages show a tie; missing averages show a dash. Click the heading to sort
matchups by the advantage, largest first, and click again to reverse the
order. Missing comparisons remain last.

In Matchup Stats, click **Over**, **Cover ATS**, **Avg Combined Scored vs.
Over**, or **Avg Scored vs. Avg Scored** to sort highest first; click the same
heading again for lowest first. Over uses the two teams' average Over
percentage, and Cover ATS uses the higher of their average scoring margins,
matching the displayed selection. Missing values remain last.

Matchups show their scheduled start date and time as `MM/DD @ h:mm` in
the viewer's local time zone. Matchups initially sort by start time, then alphabetically by
away and home team. Games without a precise start time show "Time TBD" and
sort last. Click Matchup in either matchup table to restore that order.
Football start times appear after the next schedule-data refresh.

The **Predictions** tab shows the same upcoming matchups and Previous Games
window as Matchup Stats. **Will It Go Over** calculates the projected total as
`(away avg scored + away avg allowed + home avg scored + home avg allowed) / 2`.
It shows OVER if the projected total exceeds the game total, and UNDER if it
is equal to or below it. A missing average or game total shows a dash. This is
a statistical rule, not a guarantee.
OVER cells are green and UNDER cells are red. The Higher Than filter uses the same
matchup percentages as Matchup Stats; its threshold can be adjusted on the
Team or Matchup view.
Click **Will It Go Over** to sort OVER first; click again for UNDER first.
Unavailable predictions remain last, with matchups ordered by start time and
then alphabetically within each group.

**Will Home Team Cover** shows COVER when both the home team's average scoring
margin (points scored minus points allowed) and its average points scored minus
the away team's average points scored exceed the negated home spread. For
example, a home spread of -3 requires both margins to exceed 3; a home spread
of +3 requires both to exceed -3. Otherwise it shows NOT COVER. Missing inputs
show a dash. COVER is green and NOT COVER is red.

Each prediction column heading shows an overall **If Followed:
wins-losses-pushes** backtest for all available games in the league's current
season, regardless of the visible team or conference filter. For each past
game, the site reconstructs both historical teams' scoring and allowed averages
using their games that started at least 24 hours earlier. The selected Previous
Games window applies to those earlier games. If the original game total and
both teams' inputs were available, it counts one hypothetical bet on OVER or
UNDER according to the rule. A pick wins when the final total is on the
predicted side of the line, loses when it is on the opposite side, and pushes
when the final total equals the line. The cover record similarly counts a
hypothetical bet on the home spread for COVER or the opposing spread for NOT
COVER; a home final scoring margin equal to the negated home spread is a push.
Each game is counted once. The
24-hour buffer conservatively excludes recent games to avoid using
results that might not yet have been final; the export also excludes games
started less than 24 hours before the data refresh.

Historical totals and spreads are the lines reported by the schedule sources
or, for CBB, ESPN DraftKings closing lines or captured pregame lines. They are a backtest
proxy, not proof of an available price or an actual bet. Games without a
usable time, relevant line, or sufficient prior statistics cannot be evaluated; CBB
coverage in particular is incomplete. A 0-0-0 record means no evaluable bets
in the available data, not necessarily that none occurred. A dash means the
history file or relevant historical lines are unavailable. The daily betting-data workflow refreshes these
records along with the underlying statistics.

## College football

The site has NFL and CFB tabs. CFB history is loaded with
[sportsdataverse-py](https://py.sportsdataverse.org/)'s college-football
schedule data, including its historical spread and total lines. The CFB tables
include Power 4 teams (ACC, Big Ten, Big 12, and SEC) plus teams appearing in
the AP Top 25. The CFB Teams filter defaults to AP Top 25 and switches between
all eligible teams, AP Top 25 teams, and each Power 4 conference. For the
active season, AP Top 25 uses the exact current poll; for historical seasons,
it shows teams ranked in the AP Top 25 during that season. Current AP Rank
comes from sportsdataverse-py's live ESPN AP poll feed and is shown for the
active season; historical season rows do not have a current rank.
In CFB Team Stats, two-word team names wrap onto separate lines, and the
Team column is sized to the wider word.

## Men's college basketball

The site also has a **CBB** tab for men's NCAA Division I basketball. SportsDataverse
schedule data provides 2026-27 final scores for Division I teams. The MBB
Teams filter defaults to the current AP Top 25 and can select all teams or
any conference. MBB Team Stats shows each team's conference and current AP rank,
or a dash when unavailable. Common conference names are abbreviated; other
names wrap one word per line. In Matchup Stats, the filter selects teams whose next
games appear.
Conference membership and AP rankings are refreshed with the basketball
exports; rankings come from the current-season ESPN AP poll.

The MBB tab retains only the 2026-27 season. Win and average points For/Against
are calculated from final scores regardless of odds availability. Over and
Cover ATS are calculated using DraftKings total and spread lines. Previously
captured pregame lines are retained; missing lines for completed games are
backfilled from ESPN's DraftKings closing markets where available.
Team Stats supports Overall, Home, and Away splits; the Previous Games window is
selected before the split. Records show pushes as a third number when present,
and percentages exclude pushes. Bracketed Over and ATS differences are the
average result relative to the saved total or team spread.
Scoring Rank Off/Def ranks all Division I teams by average points scored
(highest first) and allowed (lowest first), using the selected Previous Games
window and Overall/Home/Away split. Ties share a rank and skip the subsequent
positions; teams without games in the selected split show a dash. These are
unadjusted scoring ranks, not KenPom efficiency rankings.
NFL and CFB Team Stats also show Scoring Rank Off/Def immediately after average
points. Rankings use the same scoring, ties, Previous Games window, and
Overall/Home/Away rules. NFL ranks its available NFL teams; CFB ranks the
available Power 4 and AP Top 25 teams in the data, not all FBS teams. A dash
indicates no available average for that split. Rankings are calculated per
season before team or conference filters are applied.
The NFL, CFB, and MBB Matchup Stats Win columns include the selected team's win-loss
record in brackets, using the selected Previous Games window. When the win
percentages are tied, both teams' records are shown; unavailable records
appear as `[—]`.
The rightmost Team Stats column sums each opponent's full-season win-loss record
for every matchup in the selected Previous Games window, counting repeat
opponents once per game. Like NFL and CFB, this column remains overall when
Home or Away is selected. Records for non-Division I opponents may be
incomplete because they use only games present in the MBB schedule feed;
teams with no available opponent records show a dash.

MBB Matchup Stats shows the next scheduled matchup for each Division I team,
deduplicating games that are next for both teams. The existing AP Top 25,
conference, and all-team filters select whose next games appear; AP Top 25
remains the default. The
schedule comes from SportsDataverse independently of betting-line availability.
Games that have started are excluded, and the next eligible matchup is selected
from the published schedule when the table loads. The independent **Update Men's
Basketball Schedule** workflow refreshes it at 04:00, 10:00, 16:00, and 22:00 UTC and can also
be run manually without an odds API key. The daily data and MBB odds workflows
also refresh the schedule when they succeed.

MBB Matchup Stats follows the CFB Matchup Stats calculations and columns, using available
DraftKings moneylines, spreads, and totals. A missing betting line shows a dash
without removing the matchup. Win selects the team with the higher
historical win percentage; Cover ATS selects the higher scoring differential.
Over shows both teams' records or their average over percentage. When
DraftKings team-total lines are available, MBB uses them; otherwise, it uses
implied totals calculated from the game total and team spreads. The Team
Totals (Implied = *) and Average vs. Team Total columns mark each implied
total and its corresponding average difference with an asterisk. Average
differences use the selected Previous Games window. Missing lines or
statistics are shown as dashes.
MBB Team Stats wraps team names one word per line and sizes the Team column to
the widest word. In MBB Matchup Stats, the matchup lists the away team above the
home team; on phone-sized screens, names wrap one word per line and the
Matchup column fits the widest word. Other Matchup Stats cells show only the last
word of each team name; the full names remain in Matchup. The Risk Scale and Higher Than filter apply to Win, Over, and
Cover ATS percentages in Team Stats and follows the same Matchup Stats filtering and
coloring rules as NFL and CFB.

The **Update Men's Basketball Odds** workflow runs at 10:30 and 22:30 UTC and
can also be started manually. It requests upcoming DraftKings moneylines,
spreads, and totals from [The Odds API](https://the-odds-api.com/) using the
`ODDS_API_KEY` Actions secret. Each successful update saves the latest
available pregame lines by game; after tipoff these become the historical
lines used for Over and Cover ATS. They are snapshots, not guaranteed closing
lines. Games without saved lines remain blank for those metrics.

The **Update Men's Basketball Schedule** workflow also fetches ESPN's public
men's basketball scoreboard every three hours, without an API key. It collects
available DraftKings moneylines, spreads, and game totals for scheduled games
within seven days, matching ESPN game and team IDs and start times to the
published schedule. It does not collect actual team totals or historical
snapshots. Available ESPN fields take precedence over the existing odds feeds
in Matchup Stats; missing fields fall back to those feeds. Coverage is incomplete,
and the undocumented ESPN feed or its markets may change. A failed ESPN refresh
retains the previous odds file while the schedule can still be published.

**November 2026 temporary scope:** The Odds API is restricted to games involving
Dayton through November 30 UTC. The key-free ESPN scoreboard and historical
backfill are not limited to Dayton. The Odds API event list is
used to identify Dayton games before requesting game lines and team totals
by event ID. CBB SportsGameOdds
requests are paused, including the legacy standalone collector and probe.
Previously saved historical odds and the all-team schedule remain available;
the refreshed Odds API futures file contains only Dayton games. Previously
saved supplemental SportsGameOdds data is not deleted. On December 1 UTC, the
existing all-team Odds API and ESPN behavior and five-conference SportsGameOdds
coverage resume automatically. The normal daily request caps continue to
apply, including attempts already made that UTC day.

The Odds API free plan does not include historical backfill. The daily
**Update Betting Data** workflow separately checks ESPN's public game summary
for DraftKings closing lines for completed games without captured lines.
ESPN's endpoint is undocumented and may omit games or markets; missing lines
remain unavailable, not losses. Already checked games with missing lines can
be rechecked by running `python mbb_espn_history.py --retry-missing`. ESPN
backfills do not replace previously captured pregame lines.

Each scheduled Odds API request
costs up to 3 credits, or up to 186 credits in a 31-day month; manual runs and
other uses of the same key consume additional credits. Missing secrets, API
failures, or exhausted credits fail the odds workflow without replacing saved
lines. The separate daily score export continues to use the saved cache and
ESPN backfill.
Unmatched provider events and remaining credits are reported in workflow logs.

The workflow also requests DraftKings team totals for up to five upcoming
games per UTC day, nearest tipoff first, using The Odds API's per-event
market endpoint. This costs up to one credit per game, or 155 credits in a
31-day month, in addition to the featured-market requests. The daily limit
is shared by scheduled and manual runs, with attempts recorded in
`static/data/mbb/team-total-state.json` and committed even if a refresh fails.
Existing captures are retained for upcoming games when the daily budget is
exhausted; they may be stale and are not guaranteed closing lines. Coverage
depends on DraftKings and The Odds API, and has not been verified for this
account. The free plan does not supply historical team-total backfill.

The score exporter also runs with the daily data workflow. Basketball JSON is
published under `static/data/mbb/`. Each season and Previous Games window has
a small manifest and numbered team-statistics parts capped at 128 KiB each;
the browser loads and combines the parts. The separate schedule, odds cache, and other
JSON files retain the 90 MiB per-file safety check.

CFB JSON is exported under `static/data/cfb/`, separately from the NFL data.
`cfb_data.py` refreshes the history and next-game matchups. The hourly
**Update CFB Betting Lines** workflow fetches current matchup odds from ESPN's
public summary endpoint and publishes `static/cfbBettingLines.csv`. The CFB
odds feed is undocumented and may change or omit lines for some games; a
matchup without odds remains in Matchup Stats with blank line values. The workflow
also uses the `ODDS_API_KEY` Actions secret to request DraftKings team totals
from The Odds API. It matches upcoming events to the CFB schedule and requests
up to three games per UTC day, prioritizing games not yet checked, then kickoff
time. The free event list does not consume credits; the team-total requests
cost up to 93 credits in a 31-day month. Together with the documented MBB
maximum, scheduled usage can reach approximately 434 credits per month;
manual runs and other uses of the same key can consume additional credits.
Attempts are persisted even on failure, and previously captured lines are
retained for matched upcoming games until refreshed; they can be stale.
DraftKings market availability and account access are not guaranteed. If the
team-total refresh fails, the workflow reports the failure while preserving
the prior team-total file and publishing the ESPN lines.

### College SportsGameOdds

The **Update College SportsGameOdds** workflow runs daily at 12:15 UTC and
can also be run manually, including through **Run All Betting Updates**. It
uses `SPORTSGAMEODDS_API_KEY` and supplements the existing ESPN and Odds API
feeds with available DraftKings moneylines, spreads, game totals, and team
totals for the next 14 days. Missing markets fall back independently to the
existing feeds, then to implied team totals when possible. The CBB Odds API
refresh requests all available games except during the November 2026 Dayton-only
period described above.

CBB SportsGameOdds requests are filtered to verified teams in the ACC,
Atlantic 10, Big Ten, Big 12, and SEC; an event may include an opponent from
another conference. Team IDs are discovered from provider metadata and
matched to published conference membership. Discovery pages can contain
metadata for other conferences; only verified eligible IDs are sent in event
requests, and returned events must include one of those IDs. Unmatched teams are skipped and
reported in the workflow logs. Discovery is repeated when the eligible roster
changes, retaining already verified IDs for unchanged teams. Discovery fetches
at most one page of 25 objects per run and at most 100 objects per UTC month,
within the existing CBB 500-object budget. Verified teams can receive event
odds while discovery continues. If either budget runs out, discovery resumes
when the UTC month changes. The old manual college coverage test workflow has
been retired so it cannot bypass this budget.

The workflow requests at most 10 CFB and 20 CBB events per UTC day across
scheduled and manual runs. Each sport has a separate 500-object UTC calendar
month budget, including CBB metadata, and every response counts at least one
object. Before each request the maximum possible usage is committed and
pushed to `main`; failures and interruptions retain that conservative
reservation. Because GitHub Actions cannot guarantee a cancelled run finishes
cleanup, unused reserved objects may remain charged to the local budget.
Caps can leave some games without SportsGameOdds data; earlier saved lines can
remain until their scheduled games leave the published schedule and may be
stale. Existing providers remain independent fallbacks.

These are local workflow budgets, not the provider's account-wide usage meter.
Other programs using the key, including the NFL workflow or standalone probe,
consume the same 2,500-object free-plan allowance and are not included in the
college counters. The provider's billing reset may differ from the UTC
calendar month. Check the SportsGameOdds account usage before relying on
remaining credits.
JSON exporters
stop with an error before writing any file larger than 90 MiB, below GitHub's
100 MB per-file limit.

Team Stats also includes an Avg Points For/Against column after Cover ATS,
displaying the two averages on separate lines as `For: points for` and
`Against: points against`. These averages
follow the Previous Games slider and the Overall/Home/Away selection, and are
not included in Risk Scale coloring or the Higher Than filter.
The final Team Stats column, Overall Record of Opponents, sums the
full-season wins and losses of opponents in the selected games window. Each
opponent is counted once per matchup, including repeat matchups.
NFL and CFB Matchup Stats use available DraftKings team totals and otherwise fall
back independently for each team to an implied total, calculated from the game
total and signed spread: `(game total - team spread) / 2`. The Team Totals
(Implied = *) and Average vs. Team Total columns mark each implied total and
its corresponding average difference with an asterisk. The average comparison subtracts each
team's displayed total from its historical average points scored. Missing
actual lines and missing inputs for an implied total show a dash.
The visible-column controls use compact labels such as `Avg Points F/A` and
`Avg vs. Team Total`.
Most table cells show no more than three lines of content. On narrow screens, the
Team or Matchup column stays fixed while the remaining columns scroll horizontally.
In the Matchup Stats table on phones, team abbreviations stack within a compact Matchup
column; football matchups appear on one line on desktop, with the start time
below. The Matchup heading
stays on one line. Column headings expand as needed to show every word, and
the `(Implied = *)` portion of the Team Totals heading stays on one line.
Table cells wrap between words rather than splitting them.
Each table has a **Show Logic** button under each column. Select one to show
its description below the table; selecting another replaces it. Hiding the
selected column clears the description. W and L mean wins and losses, and
bracketed values are average point margins. Asterisks mark implied team totals.

On all three Team Stats tables, rows start in alphabetical team order.
Click a column heading to sort by its underlying percentage, points-for/against
ratio, or opponents' win/loss ratio, highest first; click it again to reverse
the order. Team sorting also reverses on repeated clicks. Click Scoring Rank Off/Def
once for offensive rank and again for defensive rank; rank 1 appears first.
CFB and CBB Current AP Rank sorts No. 1 first on the first click and reverses
on the next; unranked teams remain last.
The selected Overall/Home/Away and Previous Games settings apply to the
displayed metrics. A positive numerator with a zero denominator sorts as
infinity. Missing values and undefined ratios remain last in either direction.
Ties use team name order; this sorting does not change Matchup Stats.

You can run the workflow manually from the repository's **Actions** tab by
selecting **Update NFL Betting Lines → Run workflow**. ESPN's summary endpoint
is public and requires no API key. It currently supplies DraftKings lines for
some upcoming games; odds may not be available for every game. The endpoint is
undocumented, so its availability or response format may change. The workflow
fails instead of publishing an empty odds CSV when no lines are returned.

## NFL team score totals

The NFL **Matchup Stats** table shows SportsGameOdds' DraftKings team score
total (over/under) line for each team's next-game matchup. The exporter requests
only the home- and away-team full-game score over/under outcomes and writes
DraftKings' bookmaker-specific lines to `static/nflTeamTotals.json`. It does
not substitute provider consensus values when a DraftKings line is unavailable.
NFL Matchup Stats falls back independently to a marked implied total when a
DraftKings team total is missing and a game total and team spread are available.
The average vs. team total column compares each team's historical points
scored with the actual or implied line and marks implied comparisons. The daily **Update NFL Team Totals** workflow
runs at 12:00 UTC and can also be started manually. To enable it, add an Actions
repository secret named `SPORTSGAMEODDS_API_KEY`; the key is used only by the
workflow and is never published with the static site. Pages deploys the
generated JSON after the workflow completes. The workflow also runs when its
exporter or workflow definition changes on `main`, so new setup and exporter
changes trigger an initial data fetch without waiting for the next daily run.

**November 2026 temporary NFL provider:** The daily NFL team-total workflow
uses `ODDS_API_KEY` and The Odds API instead of SportsGameOdds from November 1
through November 30 UTC. It requests DraftKings moneylines, spreads and game
totals once per UTC day, and team totals for up to 16 matching upcoming games per UTC day. A
metadata-only event list allows team totals to be checked even if featured
DraftKings markets are missing. Games without a prior
team-total request are prioritized, then nearest kickoff. Manual runs share these daily counters and
reuse that day's featured-odds snapshot; the free hourly ESPN game-line update
continues and fills missing featured markets. The Odds API lines can therefore
be up to a day old. On December 1 UTC the workflow automatically returns to
SportsGameOdds team totals and ESPN game lines.

The NFL requests can cost up to **19 Odds API credits per day** (3 for featured
markets and 1 per team-total event), including up to 418 credits for November
9–30 if run every day. Actual charges depend on returned markets. This is in
addition to CFB, CBB, manual, and other usage of the same key; these independent
limits do not enforce an account-wide Odds API allowance. Check the provider's
remaining credits before running. The NFL workflow commits its daily attempts
even after a normal refresh failure, but a cancelled or interrupted job may
prevent that commit. Missing DraftKings markets remain unavailable, and a
failed refresh retains the previously published file.

The export covers games in the next 14 days. SportsGameOdds lists the free
Amateur plan at 2,500 objects per month, 10 requests per minute, and a 10-minute
provider update frequency. This site requests data once daily, so published
lines may be stale between updates. Lines are not guaranteed to be available
for every team or game. The exporter rejects JSON above 90 MiB to stay below
GitHub's 100 MB per-file limit.
