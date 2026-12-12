function getMbbHistoryColumns() {
  return [
    { key: "team_name", label: "Team", type: "team" },
    {
      key: "win_pct",
      label: metricDisplayMode === "record" ? "Win" : "Win%",
      type: "percentage",
    },
    {
      key: "over_pct",
      label: metricDisplayMode === "record" ? "Over" : "Over%",
      type: "percentage",
    },
    {
      key: "ats_pct",
      label: metricDisplayMode === "record" ? "Cover ATS" : "Cover ATS%",
      type: "percentage",
    },
    { key: "avg_points_for_against", label: "Avg Points For/Against", type: "metric" },
    { key: "scoring_rank_off_def", label: "Scoring Rank Off/Def", type: "metric" },
    { key: "ap_rank", label: "Current AP Rank", type: "metric" },
    { key: "conference", label: "Conference", type: "conference" },
    { key: "opponents_record", label: "Overall Record of Opponents", type: "record" },
    { key: "group_record", label: groupRecordLabel(), type: "record" },
  ];
}

function formatMbbConference(value) {
  if (typeof value !== "string" || !value.trim()) {
    return "—";
  }
  const name = value.trim().replace(/\s+/g, " ");
  const abbreviations = {
    "American Conference": "AAC",
    "Atlantic 10 Conference": "A-10",
    "Atlantic Coast Conference": "ACC",
    "Conference USA": "C-USA",
    "Metro Atlantic Athletic Conference": "MAAC",
    "Mid-American Conference": "MAC",
    "Mid-Eastern Athletic Conference": "MEAC",
    "Missouri Valley Conference": "MVC",
    "Mountain West Conference": "MW",
    "Ohio Valley Conference": "OVC",
    "Southeastern Conference": "SEC",
    "Southern Conference": "SoCon",
    "Southwestern Athletic Conference": "SWAC",
    "West Coast Conference": "WCC",
  };
  return abbreviations[name] ?? name.split(" ").join("\n");
}

function mbbTeamMatchesFilter(row) {
  if (mbbTeamFilterValue === "all") {
    return true;
  }
  if (mbbTeamFilterValue === "ap_top_25") {
    return Number(row.ap_rank) >= 1 && Number(row.ap_rank) <= 25;
  }
  return row.conference === mbbTeamFilterValue;
}

function marchMadnessCandidates(rows) {
  return addScoringRanks(rows).filter((row) =>
    Number.isInteger(row.scoring_off_rank) && row.scoring_off_rank <= 50 &&
    Number.isInteger(row.scoring_def_rank) && row.scoring_def_rank <= 50
  );
}

// Average game length (2h) plus a half hour buffer.
const MBB_VISIBLE_DURATION_MS = 2.5 * 60 * 60 * 1000;

function nextMbbMatchups(schedule, teamRows, now = Date.now()) {
  const teams = new Set(teamRows.map((row) => String(row.team_id)));
  const nextTeams = new Set();
  const nextGames = [];
  const games = [...schedule.games].sort((a, b) =>
    Date.parse(a.commence_time) - Date.parse(b.commence_time) ||
    String(a.game_id).localeCompare(String(b.game_id))
  );
  for (const game of games) {
    if (Date.parse(game.commence_time) + MBB_VISIBLE_DURATION_MS <= now) {
      continue;
    }
    const ids = [String(game.away_team_id), String(game.home_team_id)];
    if (!ids.some((id) => teams.has(id) && !nextTeams.has(id))) {
      continue;
    }
    nextGames.push(game);
    ids.forEach((id) => {
      if (teams.has(id)) {
        nextTeams.add(id);
      }
    });
  }
  return nextGames;
}

async function loadMbbFutures(version, view, league) {
  const schedule = await fetchJSON("./data/mbb/schedule.json", { cache: "no-store" });
  if (
    schedule.source !== "SportsDataverse" ||
    !Array.isArray(schedule.games) ||
    schedule.games.some((game) =>
      !game || game.game_id == null || game.home_team_id == null ||
      game.away_team_id == null || typeof game.home_team !== "string" ||
      typeof game.away_team !== "string" ||
      !Number.isFinite(Date.parse(game.commence_time))
    ) ||
    new Set(schedule.games.map((game) => String(game.game_id))).size !== schedule.games.length
  ) {
    throw new Error("Men's basketball schedule data is invalid.");
  }
  let oddsByGame = new Map();
  let oddsError = null;
  try {
    const futures = await fetchFutures(league);
    if (
      !["SportsGameOdds", "The Odds API"].includes(futures.source) ||
      futures.bookmaker !== "DraftKings" ||
      !Array.isArray(futures.games) ||
      futures.games.some((game) => !game || game.game_id == null) ||
      new Set(futures.games.map((game) => String(game.game_id))).size !== futures.games.length
    ) {
      throw new Error("DraftKings men's basketball futures data is invalid.");
    }
    oddsByGame = new Map(futures.games.map((game) => [String(game.game_id), game]));
  } catch (error) {
    console.error(error);
    oddsError = error;
  }
  let supplementalOdds = new Map();
  let supplementalError = null;
  try {
    supplementalOdds = await fetchCollegeSportsGameOdds(league);
  } catch (error) {
    console.error(error);
    supplementalError = error;
  }
  let espnOdds = new Map();
  let espnError = null;
  try {
    const data = await fetchJSON("./data/mbb/espn-futures.json", { cache: "no-store" });
    const fields = ["away_moneyline", "home_moneyline", "away_spread", "home_spread", "total_line"];
    if (data.source !== "ESPN" || data.bookmaker !== "DraftKings" ||
        !Array.isArray(data.games) ||
        data.games.some((game) => !game || game.game_id == null ||
          game.home_team_id == null || game.away_team_id == null ||
          !Number.isFinite(Date.parse(game.commence_time)) ||
          fields.some((field) => game[field] != null &&
            (game[field] === "" || !Number.isFinite(Number(game[field]))))) ||
        new Set(data.games.map((game) => String(game.game_id))).size !== data.games.length) {
      throw new Error("ESPN men's basketball futures data is invalid.");
    }
    espnOdds = new Map(data.games.map((game) => [String(game.game_id), game]));
  } catch (error) {
    console.error(error);
    espnError = error;
  }
  const latestSeason = seasons[seasons.length - 1];
  const full = await fetchMetrics(latestSeason, null, league);
  if (version !== requestVersion || currentView !== view || currentLeague !== league) {
    return;
  }
  setGamesBounds(full.maxGames);
  const lastN = effectiveLastN();
  const seasonMetrics = lastN === null
    ? full
    : await fetchMetrics(latestSeason, lastN, league);
  if (version !== requestVersion || currentView !== view || currentLeague !== league) {
    return;
  }
  const matchupGames = nextMbbMatchups(schedule, seasonMetrics.rows.filter(mbbTeamMatchesFilter))
    .map((game) => {
        let espn = espnOdds.get(String(game.game_id));
        if (espn && (String(espn.home_team_id) !== String(game.home_team_id) ||
            String(espn.away_team_id) !== String(game.away_team_id) ||
            Math.abs(Date.parse(espn.commence_time) - Date.parse(game.commence_time)) > 6 * 60 * 60 * 1000)) {
          console.warn(`Skipping ESPN odds for game ${game.game_id}: schedule no longer matches.`);
          espn = null;
        }
        return {
          ...mergeAvailableOdds(
            mergeAvailableOdds(oddsByGame.get(String(game.game_id)), supplementalOdds.get(String(game.game_id))),
            espn
          ),
          ...game,
        };
      });
  let predictionLineFallbacks = new Map();
  let predictionLineError = null;
  if (view === "predictions") {
    try {
      predictionLineFallbacks = await fetchTeamRankingsPredictionFallbacks(
        matchupGames,
        league,
        latestSeason,
        full.rows
      );
      if (version !== requestVersion || currentView !== view || currentLeague !== league) return;
    } catch (error) {
      console.error(error);
      predictionLineError = error;
    }
  }
  metrics = buildFuturesMetrics(
    matchupGames,
    seasonMetrics.rows,
    new Map(),
    new Map(),
    new Map(),
    predictionLineFallbacks
  );
  let predictionHistoryError = null;
  if (view === "predictions") {
    try {
      const history = await fetchPredictionHistory(league, latestSeason);
      if (version !== requestVersion || currentView !== view || currentLeague !== league) return;
      if (history.some((game) => game.total !== null)) {
        predictionRecord = calculatePredictionRecord(history, league, lastN);
        venueTotalPredictionRecord = calculatePredictionRecord(history, league, lastN, "venue-total");
      } else {
        predictionHistoryError = new Error("Historical game totals unavailable for Over/Under records.");
      }
      if (history.some((game) => game.home_spread !== null)) {
        coverPredictionRecord = calculatePredictionRecord(history, league, lastN, "cover");
      } else {
        const message = "Historical home spreads unavailable for cover records.";
        predictionHistoryError = new Error(
          predictionHistoryError ? `${predictionHistoryError.message} ${message}` : message
        );
      }
    } catch (error) {
      console.error(error);
      predictionHistoryError = error;
    }
  }
  if (version !== requestVersion || currentView !== view || currentLeague !== league) return;
  renderTable();
  const impliedNote = view === "predictions"
    ? "" : " * indicates an implied team total.";
  const oddsNote = oddsError ? ` DraftKings odds unavailable: ${oddsError.message}.` : "";
  const supplementalNote = supplementalError ? ` SportsGameOdds unavailable: ${supplementalError.message}.` : "";
  const espnNote = espnError ? ` ESPN odds unavailable: ${espnError.message}.` : "";
  statusEl.textContent = (metrics.length
    ? `Loaded ${metrics.length} next-game men's college basketball matchups${describeWindow(lastN)}.${view === "predictions" ? ` ${predictionCoverageNote(metrics)}` : ""}${predictionLineError ? ` Historical line estimates unavailable: ${predictionLineError.message}.` : ""}`
    : "No upcoming men's college basketball matchups match the selected filter.") +
    impliedNote + oddsNote + supplementalNote + espnNote +
    (predictionHistoryError ? ` Prediction records unavailable: ${predictionHistoryError.message}` : "");
}

function populateMbbTeamFilter(teamRows) {
  const conferences = [...new Set(teamRows.map((row) => row.conference).filter(Boolean))]
    .sort((a, b) => a.localeCompare(b));
  const options = [["all", "All Teams"], ["ap_top_25", "AP Top 25"],
    ...conferences.map((conference) => [conference, conference])];
  mbbTeamFilter.replaceChildren();
  options.forEach(([value, label]) => {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    mbbTeamFilter.appendChild(option);
  });
  mbbTeamFilter.value = mbbTeamFilterValue;
}

function wrapTeamWords(teamName) {
  return String(teamName).trim().split(/\s+/).join("\n");
}

function formatMbbRecord(row, metric, prefix = "") {
  const wins = row?.[`${prefix}${metric}_wins`];
  const losses = row?.[`${prefix}${metric}_losses`];
  const pushes = row?.[`${prefix}${metric}_pushes`] ?? 0;
  if (wins == null || losses == null || wins + losses + pushes === 0) {
    return "—";
  }
  return `${wins}-${losses}${pushes ? `-${pushes}` : ""}`;
}
