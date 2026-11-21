// ------------------------------
// API calls
// ------------------------------

async function fetchJSON(url, options = {}) {
  const response = await fetch(url, options);
  if (!response.ok) {
    throw new Error(
      `HTTP ${response.status} - ${response.statusText}`
    );
  }
  return response.json();
}

// ------------------------------
// Static data calls (no backend)
// ------------------------------

function leagueDataPath(league = currentLeague) {
  if (league === "CFB") {
    return "/data/cfb";
  }
  return league === "MBB" ? "/data/mbb" : "/data";
}

async function fetchSeasons(league = currentLeague) {
  const data = await fetchJSON(`${leagueDataPath(league)}/seasons.json`);
  return data;
}

function buildTeamRankingsMbbRows(data, season) {
  const startSeason = Number(season) - 1;
  const seasonData = data?.seasons?.[String(startSeason)];
  if (data?.source !== "TeamRankings" || !seasonData) {
    throw new Error(`TeamRankings CBB data is unavailable for ${season}.`);
  }
  const records = (value, label) => {
    const match = /^(\d+)-(\d+)-(\d+)$/.exec(String(value ?? ""));
    if (!match) {
      throw new Error(`TeamRankings returned an invalid ${label}: ${value}`);
    }
    return { wins: Number(match[1]), losses: Number(match[2]), pushes: Number(match[3]) };
  };
  const number = (value) => {
    if (value === null || value === undefined || value === "") return null;
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  };
  const winRows = seasonData.win;
  const atsRows = seasonData.ats;
  const totalRows = seasonData.over_under;
  if (![winRows, atsRows, totalRows].every(Array.isArray)) {
    throw new Error(`TeamRankings CBB data is incomplete for ${season}.`);
  }
  const byTeam = (rows) => new Map(rows.map((row) => [row.team, row]));
  const winsByTeam = byTeam(winRows);
  const atsByTeam = byTeam(atsRows);
  const totalsByTeam = byTeam(totalRows);
  const teams = [...new Set([...winsByTeam.keys(), ...atsByTeam.keys(), ...totalsByTeam.keys()])];
  if (!teams.length || teams.some((team) => !team)) {
    throw new Error(`TeamRankings CBB data has no valid teams for ${season}.`);
  }
  return teams.map((team) => {
    const win = winsByTeam.get(team);
    const ats = atsByTeam.get(team);
    const totals = totalsByTeam.get(team);
    const winRecord = records(win?.["Win-Loss Record"], "win record");
    const atsRecord = records(ats?.["ATS Record"], "ATS record");
    const overRecord = records(totals?.["Over Record"], "over record");
    return {
      season: Number(season),
      team_name: team,
      source: "TeamRankings",
      games: winRecord.wins + winRecord.losses + winRecord.pushes,
      win_wins: winRecord.wins,
      win_losses: winRecord.losses,
      win_pushes: winRecord.pushes,
      win_pct: number(win?.["Win %"]),
      ats_wins: atsRecord.wins,
      ats_losses: atsRecord.losses,
      ats_pushes: atsRecord.pushes,
      ats_pct: number(ats?.["Cover %"]),
      ats_line_diff: number(ats?.["ATS +/-"]),
      over_wins: overRecord.wins,
      over_losses: overRecord.losses,
      over_pushes: overRecord.pushes,
      over_pct: number(totals?.["Over %"]),
      over_line_diff: number(totals?.["Total +/-"]),
      under_wins: overRecord.losses,
      under_losses: overRecord.wins,
      under_pushes: overRecord.pushes,
      under_pct: number(totals?.["Under %"]),
      point_diff: number(win?.MOV),
    };
  });
}

let teamRankingsMbbDataCache = null;
async function fetchTeamRankingsMbbData() {
  if (!teamRankingsMbbDataCache) {
    teamRankingsMbbDataCache = fetchJSON("./data/mbb/teamrankings.json", { cache: "no-store" })
      .catch((error) => {
        teamRankingsMbbDataCache = null;
        throw error;
      });
  }
  return teamRankingsMbbDataCache;
}

async function fetchMetrics(season, lastN, league = currentLeague) {
  const key = `${league}:${season ?? "all"}:${lastN ?? "full"}`;
  if (seasonMetricsCache.has(key)) {
    return seasonMetricsCache.get(key);
  }
  const seasonPath = season ?? "all";
  const lastNPath = lastN ?? "full";
  const url = `${leagueDataPath(league)}/${seasonPath}/${lastNPath}.json`;
  let data = await fetchJSON(url, { cache: "no-store" });
  if (league === "MBB" && Array.isArray(data.parts)) {
    if (
      !Number.isInteger(data.rowCount) || data.rowCount < 0 ||
      data.parts.some((part) => typeof part !== "string" ||
        !new RegExp(`^${lastNPath}\\.part[0-9]{3,}\\.json$`).test(part)) ||
      new Set(data.parts).size !== data.parts.length
    ) {
      throw new Error("Invalid MBB metrics manifest.");
    }
    const parts = await Promise.all(
      data.parts.map((part) =>
        fetchJSON(`${leagueDataPath(league)}/${seasonPath}/${part}`, { cache: "no-store" })
      )
    );
    if (parts.some((part) => !Array.isArray(part))) {
      throw new Error("Invalid MBB metrics part.");
    }
    const rows = parts.flat();
    if (rows.length !== data.rowCount) {
      throw new Error("MBB metrics parts do not match the manifest row count.");
    }
    data = { maxGames: data.maxGames, rows };
  }
  seasonMetricsCache.set(key, data);
  return data;
}

async function fetchTeamRankingsMbbRows(season) {
  const data = await fetchTeamRankingsMbbData();
  return buildTeamRankingsMbbRows(data, season);
}

async function fetchFutures(league = currentLeague) {
  return fetchJSON(`${leagueDataPath(league)}/futures.json`, { cache: "no-store" });
}

async function fetchPredictionHistory(league, season) {
  const data = await fetchJSON(`${leagueDataPath(league)}/prediction-history.json`, { cache: "no-store" });
  if (data.league !== league || data.season !== season || !Number.isFinite(Date.parse(data.generated_at)) || !Array.isArray(data.games) ||
      data.games.some((game) => !game || typeof game.home !== "string" ||
        typeof game.away !== "string" || !Number.isFinite(Date.parse(game.start)) ||
        !Number.isFinite(game.home_score) || !Number.isFinite(game.away_score) ||
        (game.total !== null && !Number.isFinite(game.total)) ||
        (game.home_spread !== null && !Number.isFinite(game.home_spread)) ||
        typeof game.stats_eligible !== "boolean")) {
    throw new Error("Prediction history is invalid or does not match the current season.");
  }
  return data.games;
}

function predictGameTotal(awayFor, awayAgainst, homeFor, homeAgainst, total) {
  const values = [awayFor, awayAgainst, homeFor, homeAgainst, total]
    .map((value) => calculateAverageDifference(value, 0));
  if (values.some((value) => value === null)) return null;
  const projected = (values[0] + values[1] + values[2] + values[3]) / 2;
  if (!Number.isFinite(projected)) return null;
  return projected > values[4] ? "OVER" : "UNDER";
}

function predictHomeCover(homeMargin, homeFor, awayFor, homeSpread) {
  const values = [homeMargin, homeFor, awayFor, homeSpread]
    .map((value) => calculateAverageDifference(value, 0));
  if (values.some((value) => value === null)) return null;
  const threshold = -values[3];
  return values[0] > threshold && values[1] - values[2] > threshold
    ? "COVER" : "NOT COVER";
}

function calculatePredictionBets(games, league, lastN, kind = "total") {
  const ordered = [...games].sort((a, b) => Date.parse(a.start) - Date.parse(b.start));
  const priorByTeam = new Map();
  const bets = [];
  let priorIndex = 0;
  const day = 24 * 60 * 60 * 1000;
  for (const game of ordered) {
    const start = Date.parse(game.start);
    while (priorIndex < ordered.length && Date.parse(ordered[priorIndex].start) <= start - day) {
      const prior = ordered[priorIndex++];
      if (!prior.stats_eligible) continue;
      for (const team of [prior.home, prior.away]) {
        if (!priorByTeam.has(team)) priorByTeam.set(team, []);
        priorByTeam.get(team).push(prior);
      }
    }
    if (kind === "total" ? game.total === null : game.home_spread == null) continue;
    const stats = [game.away, game.home].map((team) => {
      const available = priorByTeam.get(team) ?? [];
      const previous = lastN === null ? available : available.slice(-lastN);
      if (!previous.length) return null;
      const pointsFor = previous.reduce((sum, prior) =>
        sum + (prior.home === team ? prior.home_score : prior.away_score), 0) / previous.length;
      const pointsAgainst = previous.reduce((sum, prior) =>
        sum + (prior.home === team ? prior.away_score : prior.home_score), 0) / previous.length;
      return { pointsFor, pointsAgainst };
    });
    if (stats.some((stat) => stat === null)) continue;
    const prediction = kind === "total"
      ? predictGameTotal(stats[0].pointsFor, stats[0].pointsAgainst,
          stats[1].pointsFor, stats[1].pointsAgainst, game.total)
      : predictHomeCover(stats[1].pointsFor - stats[1].pointsAgainst,
          stats[1].pointsFor, stats[0].pointsFor, game.home_spread);
    if (prediction === null) continue;
    const difference = kind === "total" ? game.home_score + game.away_score - game.total
      : game.home_score - game.away_score + game.home_spread;
    const outcome = difference === 0 ? "pushes"
      : (difference > 0) === (prediction === (kind === "total" ? "OVER" : "COVER")) ? "wins" : "losses";
    bets.push({ home: game.home, away: game.away, prediction, outcome });
  }
  return bets;
}

function calculatePredictionRecord(games, league, lastN, kind = "total") {
  const record = { wins: 0, losses: 0, pushes: 0 };
  for (const bet of calculatePredictionBets(games, league, lastN, kind)) {
    record[bet.outcome]++;
  }
  return record;
}

function predictionCoverageNote(rows) {
  const total = rows.length;
  const totals = rows.filter((row) => row._total_prediction != null).length;
  const spreads = rows.filter((row) => row._home_cover_prediction != null).length;
  return `Predictions available: Over/Under ${totals}/${total}; Home Cover ${spreads}/${total}. Missing inputs show as —.`;
}

async function fetchCollegeSportsGameOdds(league) {
  const data = await fetchJSON(`${leagueDataPath(league)}/sports-game-odds.json`, { cache: "no-store" });
  const key = league === "CFB" ? "event_id" : "game_id";
  const fields = ["away_moneyline", "home_moneyline", "away_spread", "home_spread",
    "total_line", "away_team_total", "home_team_total"];
  if (data.source !== "SportsGameOdds" || data.bookmaker !== "DraftKings" ||
      !Array.isArray(data.games) ||
      data.games.some((game) => !game || game[key] == null ||
        fields.some((field) => game[field] != null &&
          (game[field] === "" || !Number.isFinite(Number(game[field]))))) ||
      new Set(data.games.map((game) => String(game[key]))).size !== data.games.length) {
    throw new Error("College SportsGameOdds data is invalid.");
  }
  return new Map(data.games.map((game) => [String(game[key]), game]));
}

function mergeAvailableOdds(base, supplement) {
  const result = { ...base };
  for (const [key, value] of Object.entries(supplement ?? {})) {
    if (value !== null && value !== undefined && value !== "") {
      result[key] = value;
    }
  }
  return result;
}

async function fetchBettingLines(league = currentLeague) {
  const filename = league === "CFB" ? "cfbBettingLines.csv" : "nflBettingLines.csv";
  const response = await fetch(`./${filename}`, { cache: "no-store" });
  if (!response.ok) {
    throw new Error(`${league} betting lines CSV: HTTP ${response.status}`);
  }
  const csv = await response.text();
  const records = parseCSV(csv);
  const lines = new Map();
  records
    .filter((row) => row.away_team && row.home_team)
    .forEach((row) => {
      if (row.event_id) {
        lines.set(String(row.event_id), row);
      }
      lines.set(
        `${canonicalTeamCode(row.away_team)}@${canonicalTeamCode(row.home_team)}`,
        row
      );
    });
  return lines;
}

function parseCSV(csv) {
  const records = [];
  let record = [];
  let field = "";
  let quoted = false;

  for (let index = 0; index < csv.length; index += 1) {
    const character = csv[index];
    if (quoted) {
      if (character === '"' && csv[index + 1] === '"') {
        field += '"';
        index += 1;
      } else if (character === '"') {
        quoted = false;
      } else {
        field += character;
      }
    } else if (character === '"' && field.length === 0) {
      quoted = true;
    } else if (character === ",") {
      record.push(field);
      field = "";
    } else if (character === "\n") {
      record.push(field.replace(/\r$/, ""));
      if (record.some((value) => value !== "")) {
        records.push(record);
      }
      record = [];
      field = "";
    } else {
      field += character;
    }
  }
  if (field !== "" || record.length > 0) {
    record.push(field.replace(/\r$/, ""));
    records.push(record);
  }

  if (records.length === 0) {
    return [];
  }
  const headers = records[0];
  return records.slice(1).map((values) =>
    Object.fromEntries(headers.map((header, index) => [header, values[index] ?? ""]))
  );
}

function canonicalTeamCode(value) {
  const abbreviation = String(value ?? "").trim().toUpperCase();
  if (abbreviation === "LA" || abbreviation === "LAR") {
    return "LAR";
  }
  if (abbreviation === "JAC" || abbreviation === "JAX") {
    return "JAC";
  }
  if (abbreviation === "WAS" || abbreviation === "WSH") {
    return "WAS";
  }
  return abbreviation;
}

function formatBettingLine(value) {
  if (value === null || value === undefined || value === "") {
    return null;
  }
  return String(value);
}

function calculateImpliedTeamTotal(totalLine, teamSpread) {
  const total = Number(totalLine);
  const spread = Number(teamSpread);
  if (
    totalLine === null ||
    totalLine === undefined ||
    totalLine === "" ||
    teamSpread === null ||
    teamSpread === undefined ||
    teamSpread === "" ||
    !Number.isFinite(total) ||
    !Number.isFinite(spread)
  ) {
    return null;
  }
  return (total - spread) / 2;
}

function calculateAverageDifference(minuend, subtrahend) {
  const isMissing = (value) =>
    value === null ||
    value === undefined ||
    (typeof value === "string" && value.trim() === "");
  if (
    isMissing(minuend) ||
    isMissing(subtrahend) ||
    !["number", "string"].includes(typeof minuend) ||
    !["number", "string"].includes(typeof subtrahend)
  ) {
    return null;
  }
  const first = Number(minuend);
  const second = Number(subtrahend);
  if (!Number.isFinite(first) || !Number.isFinite(second)) {
    return null;
  }
  return first - second;
}

function calculateCombinedScoredVsOver(awayAverage, homeAverage, totalLine) {
  const away = calculateAverageDifference(awayAverage, 0);
  const homeVsLine = calculateAverageDifference(homeAverage, totalLine);
  if (away === null || homeVsLine === null) {
    return null;
  }
  const difference = away + homeVsLine;
  return Number.isFinite(difference) ? difference : null;
}

function addScoringRanks(rows) {
  const rankedRows = rows.map((row) => ({ ...row }));
  const seasons = new Map();
  rankedRows.forEach((row) => {
    if (!seasons.has(row.season)) {
      seasons.set(row.season, []);
    }
    seasons.get(row.season).push(row);
  });
  seasons.forEach((seasonRows) => {
    for (const prefix of ["", "home_", "away_"]) {
      for (const [metric, rankKey, direction] of [
        ["avg_points_for", "scoring_off_rank", -1],
        ["avg_points_against", "scoring_def_rank", 1],
      ]) {
        const key = `${prefix}${metric}`;
        const rankField = `${prefix}${rankKey}`;
        const eligible = seasonRows.filter((row) =>
          row[key] !== null && row[key] !== undefined && row[key] !== "" &&
          Number.isFinite(Number(row[key]))
        );
        eligible.sort((a, b) => direction * (Number(a[key]) - Number(b[key])));
        eligible.forEach((row, index) => {
          row[rankField] = index > 0 && Number(row[key]) === Number(eligible[index - 1][key])
            ? eligible[index - 1][rankField]
            : index + 1;
        });
      }
    }
  });
  return rankedRows;
}

function calculateImpliedVsAverage(impliedTotal, averagePointsFor) {
  const average = Number(averagePointsFor);
  if (
    impliedTotal === null ||
    impliedTotal === undefined ||
    averagePointsFor === null ||
    averagePointsFor === undefined ||
    averagePointsFor === "" ||
    !Number.isFinite(impliedTotal) ||
    !Number.isFinite(average)
  ) {
    return null;
  }
  return average - impliedTotal;
}

function buildFuturesMetrics(
  games,
  seasonRows,
  bettingLines = new Map(),
  sportsGameOddsTeamTotals = new Map(),
  cfbTeamTotals = new Map()
) {
  const teamStats = new Map(seasonRows.map((row) => [getTeamName(row), row]));
  const teamStatsById = new Map(
    seasonRows.filter((row) => row.team_id != null).map((row) => [String(row.team_id), row])
  );
  const metricKeys = currentLeague === "MBB"
    ? ["win_pct", "over_pct", "ats_pct"]
    : getMetricKeys(seasonRows).filter(
        (key) => key !== "conference" && key !== "ap_rank"
      );

  function leadingTeam(awayTeam, homeTeam, awayValue, homeValue) {
    const awayPercentage = Number(awayValue);
    const homePercentage = Number(homeValue);
    if (
      !Number.isFinite(awayPercentage) ||
      !Number.isFinite(homePercentage) ||
      awayPercentage === homePercentage
    ) {
      return null;
    }

    return awayPercentage > homePercentage
      ? { team: awayTeam, percentage: awayPercentage }
      : { team: homeTeam, percentage: homePercentage };
  }

  return games.map((game) => {
    const awayTeam = game.away_team;
    const homeTeam = game.home_team;
    const awayStats = (currentLeague === "MBB" && game.away_team_id != null
      ? teamStatsById.get(String(game.away_team_id))
      : null) ?? teamStats.get(awayTeam);
    const homeStats = (currentLeague === "MBB" && game.home_team_id != null
      ? teamStatsById.get(String(game.home_team_id))
      : null) ?? teamStats.get(homeTeam);
    const bettingLine =
      currentLeague === "MBB"
        ? {
            away_moneyline_open: game.away_moneyline,
            home_moneyline_open: game.home_moneyline,
            away_spread_close_line: game.away_spread,
            home_spread_close_line: game.home_spread,
            total_line: game.total_line,
          }
        : (game.event_id && bettingLines.get(String(game.event_id))) ??
          bettingLines.get(
            `${canonicalTeamCode(awayTeam)}@${canonicalTeamCode(homeTeam)}`
          );
    const teamTotals = sportsGameOddsTeamTotals.get(
      `${canonicalTeamCode(awayTeam)}@${canonicalTeamCode(homeTeam)}`
    );
    const cfbTotals = game.event_id ? cfbTeamTotals.get(String(game.event_id)) : null;
    const awayTeamTotal = formatBettingLine(
      currentLeague === "MBB" ? game.away_team_total :
        currentLeague === "CFB" ? cfbTotals?.away_team_total : teamTotals?.awayTotal
    );
    const homeTeamTotal = formatBettingLine(
      currentLeague === "MBB" ? game.home_team_total :
        currentLeague === "CFB" ? cfbTotals?.home_team_total : teamTotals?.homeTotal
    );
    const matchup = {
      matchup: `${awayTeam} @ ${homeTeam}`,
      away_team: awayTeam,
      home_team: homeTeam,
      _commence_time: game.start_time_tbd === true ? null : game.commence_time ?? null,
      away_moneyline: formatBettingLine(bettingLine?.away_moneyline_open),
      home_moneyline: formatBettingLine(bettingLine?.home_moneyline_open),
      away_spread: formatBettingLine(bettingLine?.away_spread_close_line),
      home_spread: formatBettingLine(bettingLine?.home_spread_close_line),
      total_line: formatBettingLine(bettingLine?.total_line),
      _scored_average_difference: calculateAverageDifference(
        awayStats?.avg_points_for,
        homeStats?.avg_points_for
      ),
      _combined_scored_vs_over: calculateCombinedScoredVsOver(
        awayStats?.avg_points_for,
        homeStats?.avg_points_for,
        bettingLine?.total_line
      ),
      _total_prediction: predictGameTotal(
        awayStats?.avg_points_for, awayStats?.avg_points_against,
        homeStats?.avg_points_for, homeStats?.avg_points_against,
        bettingLine?.total_line
      ),
      _home_cover_prediction: predictHomeCover(
        homeStats?.point_diff, homeStats?.avg_points_for,
        awayStats?.avg_points_for, bettingLine?.home_spread_close_line
      ),
      away_implied_total: calculateImpliedTeamTotal(
        bettingLine?.total_line,
        bettingLine?.away_spread_close_line
      ),
      home_implied_total: calculateImpliedTeamTotal(
        bettingLine?.total_line,
        bettingLine?.home_spread_close_line
      ),
      away_team_total: awayTeamTotal,
      home_team_total: homeTeamTotal,
    };
    matchup.away_actual_team_total = awayTeamTotal !== null;
    matchup.home_actual_team_total = homeTeamTotal !== null;
    if (matchup.away_actual_team_total) {
      matchup.away_implied_total = Number(awayTeamTotal);
    }
    if (matchup.home_actual_team_total) {
      matchup.home_implied_total = Number(homeTeamTotal);
    }
    matchup.away_team_total = matchup.away_implied_total === null
      ? null : `${matchup.away_implied_total.toFixed(1)}${matchup.away_actual_team_total ? "" : "*"}`;
    matchup.home_team_total = matchup.home_implied_total === null
      ? null : `${matchup.home_implied_total.toFixed(1)}${matchup.home_actual_team_total ? "" : "*"}`;
    matchup.away_implied_vs_average = calculateImpliedVsAverage(
      matchup.away_implied_total,
      awayStats?.avg_points_for
    );
    matchup.home_implied_vs_average = calculateImpliedVsAverage(
      matchup.home_implied_total,
      homeStats?.avg_points_for
    );
    matchup.away_for_vs_opponent_against = calculateAverageDifference(
      awayStats?.avg_points_for,
      homeStats?.avg_points_against
    );
    matchup.home_for_vs_opponent_against = calculateAverageDifference(
      homeStats?.avg_points_for,
      awayStats?.avg_points_against
    );

    metricKeys.forEach((key) => {
      const awayValue = awayStats?.[key];
      const homeValue = homeStats?.[key];
      const bothValuesAvailable =
        awayValue !== null &&
        awayValue !== undefined &&
        homeValue !== null &&
        homeValue !== undefined &&
        Number.isFinite(Number(awayValue)) &&
        Number.isFinite(Number(homeValue));

      if (key === "win_pct" || key === "ats_pct") {
        const leader = bothValuesAvailable
          ? leadingTeam(awayTeam, homeTeam, awayValue, homeValue)
          : null;
        const recommendationKey =
          key === "win_pct" ? "winning_team" : "covering_team";
        matchup[recommendationKey] = leader?.team ?? null;
        if (key === "win_pct") {
          matchup.winning_team_tie =
            bothValuesAvailable &&
            Number(awayValue) === Number(homeValue);
          matchup[key] = matchup.winning_team_tie
            ? Number(awayValue)
            : leader?.percentage ?? null;
        } else {
          matchup[key] = leader?.percentage ?? null;
        }
        return;
      }

      matchup[key] = bothValuesAvailable
        ? (Number(awayValue) + Number(homeValue)) / 2
        : null;
    });

    matchup.win_away_wins = awayStats?.win_wins ?? null;
    matchup.win_away_losses = awayStats?.win_losses ?? null;
    matchup.win_home_wins = homeStats?.win_wins ?? null;
    matchup.win_home_losses = homeStats?.win_losses ?? null;
    matchup.over_away_wins = awayStats?.over_wins ?? null;
    matchup.over_away_losses = awayStats?.over_losses ?? null;
    matchup.over_home_wins = homeStats?.over_wins ?? null;
    matchup.over_home_losses = homeStats?.over_losses ?? null;
    if (currentLeague === "MBB") {
      matchup.over_away_pushes = awayStats?.over_pushes ?? null;
      matchup.over_home_pushes = homeStats?.over_pushes ?? null;
    }
    const awayOverLineDiff = awayStats?.over_line_diff;
    const homeOverLineDiff = homeStats?.over_line_diff;
    matchup.over_line_diff =
      awayOverLineDiff !== null &&
      awayOverLineDiff !== undefined &&
      homeOverLineDiff !== null &&
      homeOverLineDiff !== undefined &&
      Number.isFinite(Number(awayOverLineDiff)) &&
      Number.isFinite(Number(homeOverLineDiff))
        ? (Number(awayStats.over_line_diff) +
            Number(homeStats.over_line_diff)) /
          2
        : null;
    matchup.away_point_diff = awayStats?.point_diff ?? null;
    matchup.home_point_diff = homeStats?.point_diff ?? null;
    matchup.covering_team_tie =
      awayStats?.point_diff !== null &&
      awayStats?.point_diff !== undefined &&
      homeStats?.point_diff !== null &&
      homeStats?.point_diff !== undefined &&
      Number.isFinite(Number(awayStats.point_diff)) &&
      Number.isFinite(Number(homeStats.point_diff)) &&
      Number(awayStats.point_diff) === Number(homeStats.point_diff);
    const pointDifferentialLeader =
      awayStats?.point_diff !== null &&
      awayStats?.point_diff !== undefined &&
      homeStats?.point_diff !== null &&
      homeStats?.point_diff !== undefined
        ? leadingTeam(
            awayTeam,
            homeTeam,
            awayStats.point_diff,
            homeStats.point_diff
          )
        : null;
    matchup.covering_team = pointDifferentialLeader?.team ?? null;
    const selectedAtsPercentage = pointDifferentialLeader
      ? pointDifferentialLeader.team === awayTeam
        ? awayStats.ats_pct
        : homeStats.ats_pct
      : matchup.covering_team_tie &&
          awayStats?.ats_pct !== null &&
          awayStats?.ats_pct !== undefined &&
          homeStats?.ats_pct !== null &&
          homeStats?.ats_pct !== undefined &&
          Number.isFinite(Number(awayStats?.ats_pct)) &&
          Number.isFinite(Number(homeStats?.ats_pct))
        ? (Number(awayStats.ats_pct) + Number(homeStats.ats_pct)) / 2
        : null;
    matchup.ats_pct =
      selectedAtsPercentage !== null &&
      selectedAtsPercentage !== undefined &&
      Number.isFinite(Number(selectedAtsPercentage))
        ? Number(selectedAtsPercentage)
        : null;

    return matchup;
  });
}
