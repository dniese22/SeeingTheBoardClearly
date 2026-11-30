const RESULTS_LATEST_WEEK = "latest";
const RESULTS_ALL_WEEKS = "all";
const RESULTS_ALL_TEAMS = "all";

async function fetchMatchupResults(league, season) {
  const data = await fetchJSON(`${leagueDataPath(league)}/matchup-results.json`, { cache: "no-store" });
  const isNumber = (value) => typeof value === "number" && Number.isFinite(value);
  if (data.league !== league || data.season !== season ||
      !Array.isArray(data.games) ||
      data.games.some((game) => !game || typeof game.home !== "string" ||
        typeof game.away !== "string" || !Number.isFinite(Date.parse(game.start)) ||
        !isNumber(game.home_score) || !isNumber(game.away_score) ||
        (game.total !== null && !isNumber(game.total)) ||
        (game.home_spread !== null && !isNumber(game.home_spread)))) {
    throw new Error("Matchup results data is invalid or does not match the current season.");
  }
  return data.games;
}

// College basketball has no week number, so weeks run Monday through Sunday in local time.
function resultsWeekInfo(game, league) {
  if (league !== "MBB") {
    return game.week == null ? null
      : { key: String(game.week), label: `Week ${game.week}`, sort: Number(game.week) };
  }
  const start = new Date(game.start);
  const monday = new Date(start.getFullYear(), start.getMonth(), start.getDate());
  monday.setDate(monday.getDate() - ((monday.getDay() + 6) % 7));
  const sunday = new Date(monday.getFullYear(), monday.getMonth(), monday.getDate() + 6);
  const format = (date) => date.toLocaleDateString(undefined, { month: "short", day: "numeric" });
  return { key: String(monday.getTime()), label: `${format(monday)} – ${format(sunday)}`, sort: monday.getTime() };
}

function resultsWeekOptions(games, league) {
  const weeks = new Map();
  games.forEach((game) => {
    const info = resultsWeekInfo(game, league);
    if (info) weeks.set(info.key, info);
  });
  return [...weeks.values()].sort((a, b) => b.sort - a.sort);
}

function resultsGameMatchesTeamFilter(game, league) {
  if (league === "CFB") {
    return cfbGameMatchesFilter(game);
  }
  if (league === "MBB") {
    return ["home", "away"].some((side) => mbbTeamMatchesFilter({
      conference: game[`${side}_conference`],
      ap_rank: game[`${side}_ap_rank`],
    }));
  }
  return true;
}

function resultsTeamNames(game, league) {
  return league === "MBB" ? [game.away_name, game.home_name] : [game.away, game.home];
}

function buildResultsRows(games, league, weekFilter, teamFilter = RESULTS_ALL_TEAMS) {
  const weeks = resultsWeekOptions(games, league);
  const selectedWeek = weekFilter === RESULTS_LATEST_WEEK ? weeks[0]?.key ?? null : weekFilter;
  const byTeam = teamFilter !== RESULTS_ALL_TEAMS;
  return games
    .filter((game) => byTeam
      ? resultsTeamNames(game, league).includes(teamFilter)
      : resultsGameMatchesTeamFilter(game, league) &&
        (selectedWeek === RESULTS_ALL_WEEKS || selectedWeek === null ||
          resultsWeekInfo(game, league)?.key === selectedWeek))
    .map((game) => {
      const away = league === "MBB" ? game.away_name : game.away;
      const home = league === "MBB" ? game.home_name : game.home;
      return {
        matchup: `${away} @ ${home}`,
        away_team: away,
        home_team: home,
        _commence_time: game.start,
        away_score: game.away_score,
        home_score: game.home_score,
        total_line: game.total,
        home_spread: game.home_spread,
      };
    });
}

function sortResultsRows(rows) {
  return [...rows].sort((a, b) =>
    Date.parse(b._commence_time) - Date.parse(a._commence_time) ||
    String(a.matchup).localeCompare(String(b.matchup), undefined, { sensitivity: "base" })
  );
}

function formatResultsSpread(value) {
  const number = Number(value);
  return number > 0 ? `+${number}` : String(number);
}

function formatResultsScore(row) {
  const { away_score: awayScore, home_score: homeScore } = row;
  const awayName = formatFuturesTeamName(row.away_team);
  const homeName = formatFuturesTeamName(row.home_team);
  if (awayScore === homeScore) {
    return `${awayName} ${awayScore} | ${homeName} ${homeScore} TIE`;
  }
  const awayWon = awayScore > homeScore;
  return `${awayName} ${awayScore}${awayWon ? " ✓" : ""} | ${homeName} ${homeScore}${awayWon ? "" : " ✓"}`;
}

function formatResultsOver(row) {
  if (row.total_line === null) return "—";
  const total = row.away_score + row.home_score;
  const difference = total - row.total_line;
  const label = difference > 0 ? "OVER" : difference < 0 ? "UNDER" : "PUSH";
  return `${label} (${row.total_line}) ${formatAverageDifference(difference)}`;
}

function formatResultsCover(row) {
  if (row.home_spread === null) return "—";
  const margin = row.home_score - row.away_score + row.home_spread;
  if (margin === 0) {
    return `PUSH (${formatResultsSpread(row.home_spread)})`;
  }
  const homeCovered = margin > 0;
  const team = formatFuturesTeamName(homeCovered ? row.home_team : row.away_team);
  const spread = homeCovered ? row.home_spread : -row.home_spread;
  return `${team} (${formatResultsSpread(spread)}) [+${Math.abs(margin)}]`;
}

async function loadMatchupResults(version, view, league) {
  statusEl.textContent = "Loading matchup results...";
  const season = league === "MBB" ? seasons[seasons.length - 1] : (await fetchFutures(league)).season;
  const games = await fetchMatchupResults(league, season);
  if (version !== requestVersion || currentView !== view || currentLeague !== league) return;
  resultsGames = games;
  populateResultsWeekFilter();
  applyResultsFilters();
}

function populateResultsWeekFilter() {
  const options = [[RESULTS_LATEST_WEEK, "Latest Week"], [RESULTS_ALL_WEEKS, "All Weeks"],
    ...resultsWeekOptions(resultsGames, currentLeague).map((week) => [week.key, week.label])];
  resultsWeekFilter.replaceChildren();
  options.forEach(([value, label]) => {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    resultsWeekFilter.appendChild(option);
  });
  if (!options.some(([value]) => value === resultsWeek)) {
    resultsWeek = RESULTS_LATEST_WEEK;
  }
  resultsWeekFilter.value = resultsWeek;
  populateResultsTeamFilter();
}

function populateResultsTeamFilter() {
  const teams = [...new Set(resultsGames.flatMap((game) => resultsTeamNames(game, currentLeague)))]
    .sort((a, b) => a.localeCompare(b, undefined, { sensitivity: "base" }));
  resultsTeamFilter.replaceChildren();
  [RESULTS_ALL_TEAMS, ...teams].forEach((team) => {
    const option = document.createElement("option");
    option.value = team;
    option.textContent = team === RESULTS_ALL_TEAMS ? "All Teams" : team;
    resultsTeamFilter.appendChild(option);
  });
  if (resultsTeam !== RESULTS_ALL_TEAMS && !teams.includes(resultsTeam)) {
    resultsTeam = RESULTS_ALL_TEAMS;
  }
  resultsTeamFilter.value = resultsTeam;
}

function applyResultsFilters() {
  metrics = buildResultsRows(resultsGames, currentLeague, resultsWeek, resultsTeam);
  renderTable();
  statusEl.textContent = metrics.length
    ? `Loaded ${metrics.length} completed matchup${metrics.length === 1 ? "" : "s"}.`
    : "No completed matchups match the selected filters.";
}
