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

function calculateProjectedScores(awayFor, awayAgainst, homeFor, homeAgainst) {
  const values = [awayFor, awayAgainst, homeFor, homeAgainst]
    .map((value) => calculateAverageDifference(value, 0));
  if (values.some((value) => value === null)) return null;
  const away = (values[0] + values[3]) / 2;
  const home = (values[2] + values[1]) / 2;
  const total = away + home;
  const homeMargin = home - away;
  if (![away, home, total, homeMargin].every(Number.isFinite)) return null;
  return { away, home, total, homeMargin };
}

function calculateHomeCoverEdge(homeMargin, homeSpread) {
  const margin = calculateAverageDifference(homeMargin, 0);
  const spread = calculateAverageDifference(homeSpread, 0);
  if (margin === null || spread === null) return null;
  const edge = margin + spread;
  return Number.isFinite(edge) ? edge : null;
}

function predictGameTotal(projectedTotal, total) {
  const values = [projectedTotal, total]
    .map((value) => calculateAverageDifference(value, 0));
  if (values.some((value) => value === null)) return null;
  return values[0] > values[1] ? "OVER" : "UNDER";
}

function predictHomeCover(homeCoverEdge) {
  const edge = calculateAverageDifference(homeCoverEdge, 0);
  if (edge === null) return null;
  return edge > 0 ? "COVER" : "NOT COVER";
}

function predictVenueTotal(homeOver, awayOver) {
  if ([homeOver, awayOver].some((value) =>
    typeof value !== "number" || !Number.isFinite(value) || value < 0 || value > 1
  )) return null;
  return homeOver > 0.5 && awayOver > 0.5 ? "OVER" : "UNDER";
}

function priorVenueOverPercentage(games, team, venue, league) {
  const outcomes = games
    .filter((game) => game[venue] === team && game.total !== null)
    .map((game) => Math.sign(game.home_score + game.away_score - game.total))
    .filter((outcome) => league !== "MBB" || outcome !== 0);
  return outcomes.length ? outcomes.filter((outcome) => outcome > 0).length / outcomes.length : null;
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
    const totalPrediction = kind === "total" || kind === "venue-total";
    if (totalPrediction ? game.total === null : game.home_spread == null) continue;
    const previousGames = [game.away, game.home].map((team) => {
      const available = priorByTeam.get(team) ?? [];
      return lastN === null ? available : available.slice(-lastN);
    });
    let prediction;
    if (kind === "venue-total") {
      prediction = predictVenueTotal(
        priorVenueOverPercentage(previousGames[1], game.home, "home", league),
        priorVenueOverPercentage(previousGames[0], game.away, "away", league)
      );
    } else {
      const stats = previousGames.map((previous, index) => {
        const team = [game.away, game.home][index];
        if (!previous.length) return null;
        const pointsFor = previous.reduce((sum, prior) =>
          sum + (prior.home === team ? prior.home_score : prior.away_score), 0) / previous.length;
        const pointsAgainst = previous.reduce((sum, prior) =>
          sum + (prior.home === team ? prior.away_score : prior.home_score), 0) / previous.length;
        return { pointsFor, pointsAgainst };
      });
      if (stats.some((stat) => stat === null)) continue;
      const projectedScores = calculateProjectedScores(
        stats[0].pointsFor, stats[0].pointsAgainst,
        stats[1].pointsFor, stats[1].pointsAgainst
      );
      if (projectedScores === null) continue;
      prediction = kind === "total"
        ? predictGameTotal(projectedScores.total, game.total)
        : predictHomeCover(calculateHomeCoverEdge(projectedScores.homeMargin, game.home_spread));
    }
    if (prediction === null) continue;
    const difference = totalPrediction ? game.home_score + game.away_score - game.total
      : game.home_score - game.away_score + game.home_spread;
    const outcome = difference === 0 ? "pushes"
      : (difference > 0) === (prediction === (totalPrediction ? "OVER" : "COVER")) ? "wins" : "losses";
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
  const venueTotals = rows.filter((row) => row._venue_total_prediction != null).length;
  const spreads = rows.filter((row) => row._home_cover_prediction != null).length;
  const historicalTotals = rows.filter(
    (row) => row._total_line_source === "TeamRankings"
  ).length;
  const historicalSpreads = rows.filter(
    (row) => row._home_spread_source === "TeamRankings"
  ).length;
  const historical = historicalTotals || historicalSpreads
    ? ` † uses current scoring averages adjusted by prior-season TeamRankings trends (${historicalTotals} totals, ${historicalSpreads} spreads).`
    : "";
  return `Predictions available: Over/Under ${totals}/${total}; Home and Away Are Overs ${venueTotals}/${total}; Home Cover ${spreads}/${total}.${historical} Missing inputs show as —.`;
}

function normalizeHistoricalTeamName(value) {
  return String(value ?? "")
    .toLowerCase()
    .replace(/[.'’]/g, "")
    .replace(/[()]/g, " ")
    .replace(/&/g, " and ")
    .replace(/\bwestern\b/g, "w")
    .replace(/\b(north|n)\b/g, "n")
    .replace(/\b(south|s)\b/g, "s")
    .replace(/\b(east|e)\b/g, "e")
    .replace(/\b(west|w)\b/g, "w")
    .replace(/\b(state|st)\b/g, "st")
    .replace(/\bsaint\b/g, "st")
    .replace(/\buconn\b/g, "connecticut")
    .replace(/[^a-z0-9]+/g, " ")
    .trim()
    .replace(/\s+/g, " ")
    .replace(/\bole miss\b/g, "mississippi");
}

const HISTORICAL_MASCOT_SUFFIXES = new Set([
  "aggies", "bears", "blue devils", "bruins", "buckeyes", "bulldogs",
  "cardinals", "chargers", "colonials", "commodores", "cougars", "cowboys",
  "crimson tide", "demons", "devils", "eagles", "fighting irish", "flames",
  "gators", "golden bears", "golden eagles", "golden gophers", "golden knights",
  "golden hurricane", "golden flashes", "hawks", "huskies", "hurricanes",
  "jaguars", "jayhawks", "knights", "lancers", "longhorns", "lumberjacks",
  "mountaineers", "mustangs", "paladins", "panthers", "patriots", "phoenix",
  "pirates", "rebels", "red raiders", "rams", "razorbacks", "runnin rebels",
  "scarlet knights", "seminoles", "sooners", "spartans", "terrapins", "tigers",
  "tommies", "trojans", "volunteers", "warriors", "wildcats", "wolf pack",
  "wolverines",
]);

function isSafeHistoricalPrefix(shorter, longer) {
  const shorterWords = shorter.split(" ");
  const longerWords = longer.split(" ");
  if (shorterWords.length !== 1) return true;
  const suffix = longerWords.slice(shorterWords.length).join(" ");
  return HISTORICAL_MASCOT_SUFFIXES.has(suffix);
}

function findHistoricalTeamRow(rows, teamName) {
  const target = normalizeHistoricalTeamName(teamName);
  if (!target) return null;
  const matches = rows.filter((row) => {
    const candidate = normalizeHistoricalTeamName(row.team);
    if (candidate === target) return true;
    if (candidate.startsWith(`${target} `)) {
      return isSafeHistoricalPrefix(target, candidate);
    }
    if (target.startsWith(`${candidate} `)) {
      return isSafeHistoricalPrefix(candidate, target);
    }
    return false;
  });
  if (matches.length === 1) return matches[0];
  const exact = matches.filter(
    (row) => normalizeHistoricalTeamName(row.team) === target
  );
  return exact.length === 1 ? exact[0] : null;
}

function buildTeamRankingsPredictionFallbacks(
  games,
  rankingData,
  scoringMetrics,
  league,
  season,
  marketLines = new Map()
) {
  const rankingSeason = String(league === "MBB" ? season - 2 : season - 1);
  const source = rankingData?.seasons?.[rankingSeason];
  if (rankingData?.source !== "TeamRankings" || !source) {
    throw new Error(`TeamRankings historical data is unavailable for ${rankingSeason}.`);
  }
  const required = league === "MBB" ? "MBB" : "CFB";
  if (rankingData.league && rankingData.league !== required) {
    throw new Error(`TeamRankings data is for ${rankingData.league}, not ${required}.`);
  }
  const winRows = source.win;
  const atsRows = source.ats;
  const totalRows = source.over_under;
  if (![winRows, atsRows, totalRows].every(Array.isArray)) {
    throw new Error(`TeamRankings historical tables are incomplete for ${rankingSeason}.`);
  }
  const metricRows = scoringMetrics.map((row) => ({
    ...row,
    team: row.team_name ?? row.team,
  }));
  const isMissing = (value) => value === null || value === undefined || value === "";
  const finite = (value) => {
    const number = Number(value);
    return !isMissing(value) && Number.isFinite(number) ? number : null;
  };
  const estimatedTeamLines = new Map();
  for (const team of new Set([
    ...winRows.map((row) => row.team),
    ...atsRows.map((row) => row.team),
    ...totalRows.map((row) => row.team),
  ])) {
    const win = findHistoricalTeamRow(winRows, team);
    const ats = findHistoricalTeamRow(atsRows, team);
    const totals = findHistoricalTeamRow(totalRows, team);
    const metric = findHistoricalTeamRow(metricRows, team);
    const marginOfVictory = finite(win?.MOV);
    const atsMargin = finite(ats?.["ATS +/-"] ?? win?.["ATS +/-"]);
    const totalMargin = finite(totals?.["Total +/-"]);
    const avgFor = finite(metric?.avg_points_for);
    const avgAgainst = finite(metric?.avg_points_against);
    estimatedTeamLines.set(normalizeHistoricalTeamName(team), {
      total: avgFor === null || avgAgainst === null || totalMargin === null
        ? null : avgFor + avgAgainst - totalMargin,
      spread: marginOfVictory === null || atsMargin === null
        ? null : atsMargin - marginOfVictory,
    });
  }

  const lineForTeam = (team) => {
    const target = normalizeHistoricalTeamName(team);
    const exact = estimatedTeamLines.get(target);
    if (exact) return exact;
    const matches = [...estimatedTeamLines.entries()].filter(
      ([candidate]) =>
        (candidate.startsWith(`${target} `) && isSafeHistoricalPrefix(target, candidate)) ||
        (target.startsWith(`${candidate} `) && isSafeHistoricalPrefix(candidate, target))
    );
    return matches.length === 1 ? matches[0][1] : null;
  };
  return new Map(games.map((game) => {
    const id = String(league === "MBB" ? game.game_id : game.event_id);
    const market = marketLines.get(id) ??
      marketLines.get(`${canonicalTeamCode(game.away_team)}@${canonicalTeamCode(game.home_team)}`) ??
      {};
    const away = lineForTeam(game.away_team);
    const home = lineForTeam(game.home_team);
    const historicalTotal = [away?.total, home?.total].filter(Number.isFinite);
    const historicalHomeSpreads = [
      Number.isFinite(home?.spread) ? home.spread : null,
      Number.isFinite(away?.spread) ? -away.spread : null,
    ].filter(Number.isFinite);
    const actualTotal = finite(market.total_line ?? game.total_line);
    const actualSpread = finite(
      market.home_spread_close_line ?? market.home_spread ?? game.home_spread
    );
    return [id, {
      total: actualTotal === null && historicalTotal.length
        ? historicalTotal.reduce((sum, value) => sum + value, 0) / historicalTotal.length
        : null,
      homeSpread: actualSpread === null && historicalHomeSpreads.length
        ? historicalHomeSpreads.reduce((sum, value) => sum + value, 0) / historicalHomeSpreads.length
        : null,
    }];
  }));
}

async function fetchTeamRankingsPredictionFallbacks(
  games,
  league,
  season,
  scoringRows,
  marketLines = new Map()
) {
  const rankingData = await fetchJSON(
    `${leagueDataPath(league)}/teamrankings.json`,
    { cache: "no-store" }
  );
  return buildTeamRankingsPredictionFallbacks(
    games,
    rankingData,
    scoringRows,
    league,
    Number(season),
    marketLines
  );
}

async function fetchSupplementalCfbPredictionScoring(season, primaryRows) {
  const data = await fetchJSON(
    `${leagueDataPath("CFB")}/prediction-scoring.json`,
    { cache: "no-store" }
  );
  if (
    data.source !== "sportsdataverse-py" ||
    data.season !== Number(season) ||
    !Number.isFinite(Date.parse(data.generated_at)) ||
    !Array.isArray(data.rows) ||
    data.rows.some((row) =>
      !row || row.season !== Number(season) ||
      typeof row.team !== "string" || !row.team.trim() ||
      !Number.isInteger(row.games) || row.games < 1 ||
      !Number.isFinite(row.avg_points_for) ||
      !Number.isFinite(row.avg_points_against) ||
      !Number.isFinite(row.point_diff)
    ) ||
    new Set(data.rows.map((row) => row.team)).size !== data.rows.length
  ) {
    throw new Error("Supplemental CFB prediction scoring data is invalid.");
  }
  const primaryTeams = new Set(
    primaryRows.map((row) => String(row.team_name ?? row.team))
  );
  return data.rows.filter((row) => !primaryTeams.has(row.team));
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
  cfbTeamTotals = new Map(),
  predictionLineFallbacks = new Map(),
  supplementalPredictionRows = []
) {
  const teamStats = new Map(
    supplementalPredictionRows.map((row) => [getTeamName(row), row])
  );
  seasonRows.forEach((row) => teamStats.set(getTeamName(row), row));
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
    const fallbackLines = predictionLineFallbacks.get(String(game.game_id ?? game.event_id)) ?? {};
    const hasLine = (value) => value !== null && value !== undefined &&
      value !== "" && Number.isFinite(Number(value));
    const hasMarketTotal = hasLine(bettingLine?.total_line);
    const hasMarketSpread = hasLine(bettingLine?.home_spread_close_line);
    const totalLine = hasMarketTotal ? bettingLine.total_line : fallbackLines.total;
    const homeSpread = hasMarketSpread
      ? bettingLine.home_spread_close_line : fallbackLines.homeSpread;
    const projectedScores = calculateProjectedScores(
      awayStats?.avg_points_for, awayStats?.avg_points_against,
      homeStats?.avg_points_for, homeStats?.avg_points_against
    );
    const homeCoverEdge = calculateHomeCoverEdge(projectedScores?.homeMargin, homeSpread);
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
      _projected_total: projectedScores?.total ?? null,
      _home_cover_edge: homeCoverEdge,
      _prediction_total_line: totalLine,
      _prediction_home_spread: homeSpread,
      _total_prediction: predictGameTotal(projectedScores?.total, totalLine),
      _venue_total_prediction: predictVenueTotal(homeStats?.home_over_pct, awayStats?.away_over_pct),
      _home_cover_prediction: predictHomeCover(homeCoverEdge),
      _total_line_source: hasMarketTotal
        ? "market" : fallbackLines.total != null ? "TeamRankings" : null,
      _home_spread_source: hasMarketSpread
        ? "market" : fallbackLines.homeSpread != null ? "TeamRankings" : null,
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
