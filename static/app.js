const statusEl = document.getElementById("status");
const tbody = document.getElementById("metricsTbody");
const headerRow = document.getElementById("metricsHeaderRow");
const tableTitle = document.getElementById("tableTitle");
const percentagesViewButton = document.getElementById("percentagesViewButton");
const futuresViewButton = document.getElementById("futuresViewButton");
const teamLocationToggle = document.getElementById("teamLocationToggle");
const overallLocationButton = document.getElementById("overallLocationButton");
const homeLocationButton = document.getElementById("homeLocationButton");
const awayLocationButton = document.getElementById("awayLocationButton");
const percentageModeButton = document.getElementById("percentageModeButton");
const recordModeButton = document.getElementById("recordModeButton");
const gamesCard = document.getElementById("gamesCard");
const riskCard = document.querySelector(".risk-card:not(.games-card)");
const teamControl = document.getElementById("teamControl");
const seasonControl = document.getElementById("seasonControl");
const lowerMarker = document.getElementById("lowerMarker");
const higherMarker = document.getElementById("higherMarker");
const lowerLabel = document.getElementById("lowerLabel");
const higherLabel = document.getElementById("higherLabel");
const segLower = document.getElementById("segLower");
const segMiddle = document.getElementById("segMiddle");
const segHigher = document.getElementById("segHigher");

// NEW: previous-games slider elements
const gamesSlider = document.getElementById("gamesSlider");
const gamesLabel = document.getElementById("gamesLabel");
const gamesMaxLabel = document.getElementById("gamesMaxLabel");
const segGames = document.getElementById("segGames");
const teamSelect = document.getElementById("teamSelect");
const seasonSelect = document.getElementById("seasonSelect");
const highPercentageToggle = document.getElementById(
  "highPercentageToggle"
);
const highPercentageToggleLabel = document.getElementById(
  "highPercentageToggleLabel"
);
const toggleIndicator = highPercentageToggle.querySelector(
  ".toggle-indicator"
);
const columnToggles = document.getElementById("columnToggles");
const showAllColumnsButton = document.getElementById("showAllColumns");
const columnVisibilityPanel = document.getElementById("columnVisibilityPanel");
const metricControls = document.getElementById("metricControls");
const nflTab = document.getElementById("nflTab");
const cfbTab = document.getElementById("cfbTab");
const mbbTab = document.getElementById("mbbTab");
const bettingViewToggle = document.getElementById("bettingViewToggle");
const cfbTeamFilterControl = document.getElementById("cfbTeamFilterControl");
const cfbTeamFilter = document.getElementById("cfbTeamFilter");
const mbbTeamFilterControl = document.getElementById("mbbTeamFilterControl");
const mbbTeamFilter = document.getElementById("mbbTeamFilter");
const narrowTableViewport = window.matchMedia("(max-width: 600px)");
let isNarrowTableViewport = narrowTableViewport.matches;
let metrics = [];
let seasons = [];
let currentLeague = "NFL";
let cfbTeamFilterValue = "ap_top_25";
let mbbTeamFilterValue = "ap_top_25";
let latestTeamRows = [];
let selectedTeam = "";
let currentView = "percentages";
let teamLocation = "overall";
let metricDisplayMode = "record";
let highPercentageFilterEnabled = false;
let requestVersion = 0;

// NEW: previous-games window state
// gamesMax   = most games any team has played (season, or any season in team-history view)
// gamesValue = number of most recent games currently included
// When gamesValue === gamesMax the full season is shown (no last_n sent).
let gamesMax = null;
let gamesValue = null;
let gamesDebounceTimer = null;
const GAMES_DEBOUNCE_MS = 250;

// Cache key: "<league>:<season|all>:<lastN|full>" -> { rows, maxGames }
const seasonMetricsCache = new Map();
const columnVisibility = new Map();
const POWER_FOUR_CONFERENCES = ["ACC", "BIG TEN", "BIG 12", "SEC"];
const TEAM_KEYS = [
  "team_name",
  "team",
  "Team",
  "abbr",
  "team_abbr",
];
const PREFERRED_METRIC_ORDER = [
  "win_pct",
  "over_pct",
  "ats_pct",
];

// Fields that should never appear in the table or column controls.
const EXCLUDED_METRIC_KEYS = new Set([
  "cover_pct",
  "cover_percent",
  "cover_percentage",
  "games",
  "pushes",
  "away_moneyline",
  "home_moneyline",
  "away_spread",
  "home_spread",
  "total_line",
  "over_line_diff",
  "ats_line_diff",
  "point_diff",
  "home_over_line_diff",
  "home_point_diff",
  "away_over_line_diff",
  "away_point_diff",
  "avg_points_for",
  "avg_points_against",
  "home_avg_points_for",
  "home_avg_points_against",
  "away_avg_points_for",
  "away_avg_points_against",
  "away_team",
  "home_team",
  "winning_team_tie",
  "covering_team_tie",
  "implied_vs_average",
  "away_implied_vs_average",
  "home_implied_vs_average",
  "implied_team_totals",
  "away_implied_total",
  "home_implied_total",
  "away_team_total",
  "home_team_total",
  "is_ap_top_25",
]);

// ------------------------------
// General helpers
// ------------------------------

function clamp(value, min, max) {
  return Math.max(min, Math.min(max, value));
}

function getTeamName(row) {
  return (
    row.team_name ??
    row.team ??
    row.Team ??
    row.abbr ??
    row.team_abbr ??
    "Unknown"
  );
}

function getPercentageValue(value) {
  if (value === null || value === undefined || value === "") {
    return null;
  }
  const number = Number(value);
  if (!Number.isFinite(number)) {
    return null;
  }

  // API percentages are decimals: 0.65 = 65%.
  return number * 100;
}

function formatPct(value) {
  const percentage = getPercentageValue(value);
  return percentage === null
    ? "—"
    : `${percentage.toFixed(1)}%`;
}

function formatColumnLabel(key) {
  const knownLabels = {
    season: "Season",
    team_name: "Team",
    team: "Team",
    Team: "Team",
    abbr: "Team",
    team_abbr: "Team",
    conference: "Conference",
    ap_rank: "Current AP Rank",
    win_pct: "Win",
    over_pct: "Over",
    ats_pct: "Cover ATS",
    cover_pct: "Cover Pct",
    cover_percent: "Cover Pct",
    cover_percentage: "Cover Pct",
    games: "Games",
    pushes: "Pushes",
  };
  if (knownLabels[key]) {
    return knownLabels[key];
  }
  return String(key)
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .replace(/[_-]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .replace(/\b\w/g, (character) => character.toUpperCase());
}

function isPercentageColumn(key) {
  return (
    /(?:_pct|_percent|_percentage)$/i.test(key) ||
    key === "win_pct" ||
    key === "over_pct" ||
    key === "ats_pct"
  );
}

function isTeamKey(key) {
  return TEAM_KEYS.includes(key);
}

function isExcludedMetricKey(key) {
  const normalizedKey = String(key)
    .toLowerCase()
    .replace(/[\s-]+/g, "_");
  const label = formatColumnLabel(key).toLowerCase();
  return (
    isTeamKey(key) ||
    key === "season" ||
    key.startsWith("_") ||
    EXCLUDED_METRIC_KEYS.has(normalizedKey) ||
    label === "cover pct" ||
    label === "games" ||
    label === "pushes"
  );
}

// Find all available metric fields across the loaded data.
// Excluded fields are removed before table columns are created.
function getMetricKeys(rows) {
  const keys = new Set();
  rows.forEach((row) => {
    Object.keys(row).forEach((key) => {
      if (
        !isExcludedMetricKey(key) &&
        !/^(home|away)_(win|over|ats)_pct$/.test(key) &&
        !/_(?:wins|losses)$/.test(key)
      ) {
        keys.add(key);
      }
    });
  });
  return [...keys].sort((a, b) => {
    const aIndex = PREFERRED_METRIC_ORDER.indexOf(a);
    const bIndex = PREFERRED_METRIC_ORDER.indexOf(b);
    if (aIndex !== -1 && bIndex !== -1) {
      return aIndex - bIndex;
    }
    if (aIndex !== -1) {
      return -1;
    }
    if (bIndex !== -1) {
      return 1;
    }
    return formatColumnLabel(a).localeCompare(formatColumnLabel(b));
  });
}

function mbbHasActualTeamTotals() {
  return currentLeague === "MBB" && metrics.some(
    (row) => row.away_actual_team_total || row.home_actual_team_total
  );
}

function getTableColumns() {
  const columns = [];

  if (currentLeague === "MBB" && currentView !== "futures") {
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
    ];
  }

  if (currentView === "futures") {
    const mbbHasActualTotals = mbbHasActualTeamTotals();
    const showTeamTotals = currentLeague === "NFL" || mbbHasActualTotals;
    columns.push({ key: "matchup", label: "Matchup", type: "matchup" });
    columns.push(
      { key: "win_pct", label: "Win", type: "team-pick", teamKey: "winning_team" },
      { key: "over_pct", label: formatColumnLabel("over_pct"), type: "percentage" },
      { key: "ats_pct", label: "Cover ATS", type: "team-pick", teamKey: "covering_team" },
      {
        key: "implied_vs_average",
        label:
          showTeamTotals
            ? "Average vs. Team Total"
            : "Average vs. Implied TT",
        type: "implied-vs-average",
      },
      {
        key: showTeamTotals ? "team_score_totals" : "implied_team_totals",
        label:
          showTeamTotals
            ? (mbbHasActualTotals ? "Team Totals (implied *)" : "Team Totals")
            : "Implied Team Totals",
        type:
          showTeamTotals
            ? "team-score-totals"
            : "implied-team-totals",
      },
    );
  } else {
    if (selectedTeam) {
      columns.push({ key: "season", label: "Season", type: "season" });
    }

    // Team is always visible and cannot be toggled off.
    columns.push({ key: "team_name", label: "Team", type: "team" });
  }

  const metricColumns = (currentLeague === "MBB" ? [] : getMetricKeys(metrics))
    .filter(
      (key) =>
        !["matchup", "winning_team", "covering_team"].includes(key) &&
        (currentView !== "futures" ||
          !["win_pct", "over_pct", "ats_pct"].includes(key))
    )
    .map((key) => ({
        key,
        label: formatColumnLabel(key),
        type: isPercentageColumn(key) ? "percentage" : "metric",
      }));
  if (currentView !== "futures" && currentLeague === "CFB") {
    const averagePointsColumn = {
      key: "avg_points_for_against",
      label: "Avg Points For/Against",
      type: "metric",
    };
    columns.push(...metricColumns.slice(0, 3));
    columns.push(averagePointsColumn);
    columns.push(...metricColumns.slice(3));
  } else {
    columns.push(...metricColumns);
  }
  if (currentView !== "futures" && currentLeague !== "CFB") {
    columns.push({
      key: "avg_points_for_against",
      label: "Avg Points For/Against",
      type: "metric",
    });
  }
  if (currentView !== "futures") {
    columns.push({
      key: "opponents_record",
      label: "Overall Record of Opponents",
      type: "record",
    });
  }
  return columns;
}

// ------------------------------
// Risk scale
// ------------------------------

function updateRiskUI(lowerPct, higherPct) {
  lowerPct = clamp(Number(lowerPct), 0, 100);
  higherPct = clamp(Number(higherPct), 0, 100);
  if (lowerPct > higherPct) {
    [lowerPct, higherPct] = [higherPct, lowerPct];
  }
  lowerMarker.value = String(lowerPct);
  higherMarker.value = String(higherPct);
  lowerLabel.textContent = `${lowerPct}%`;
  higherLabel.textContent = `${higherPct}%`;
  segLower.style.left = "0%";
  segLower.style.width = `${lowerPct}%`;
  segMiddle.style.left = `${lowerPct}%`;
  segMiddle.style.width = `${higherPct - lowerPct}%`;
  segHigher.style.left = `${higherPct}%`;
  segHigher.style.width = `${100 - higherPct}%`;
}

// ------------------------------
// Previous games slider
// ------------------------------
// Redraw the slider, labels, and filled bar from gamesMax / gamesValue.
function updateGamesUI() {
  if (gamesMax === null || gamesValue === null) {
    gamesSlider.disabled = true;
    gamesLabel.textContent = "—";
    gamesMaxLabel.textContent = "—";
    segGames.style.width = "0%";
    return;
  }
  gamesSlider.disabled = false;

  // Set min/max BEFORE value so the browser doesn't clamp it.
  gamesSlider.min = "1";
  gamesSlider.max = String(gamesMax);
  gamesSlider.value = String(gamesValue);
  gamesLabel.textContent =
    gamesValue === gamesMax ? `All (${gamesMax})` : String(gamesValue);
  gamesMaxLabel.textContent = String(gamesMax);
  const span = gamesMax - 1;
  const percent = span > 0 ? ((gamesValue - 1) / span) * 100 : 100;
  segGames.style.width = `${percent}%`;
}

// Called whenever a new max is learned (season change, team history, startup).
// If the slider was at "All", it stays at "All" for the new max.
// Otherwise the chosen value is kept, clamped to the new max.
function setGamesBounds(newMax) {
  if (!Number.isFinite(newMax) || newMax < 1) {
    gamesMax = null;
    gamesValue = null;
  } else {
    const wasAll =
      gamesMax === null ||
      gamesValue === null ||
      gamesValue >= gamesMax;
    gamesMax = newMax;
    gamesValue = wasAll ? newMax : clamp(gamesValue, 1, newMax);
  }
  updateGamesUI();
}

// The last_n value to send to the API, or null for the full season.
function effectiveLastN() {
  if (gamesMax === null || gamesValue === null) {
    return null;
  }
  return gamesValue < gamesMax ? gamesValue : null;
}

function describeWindow(lastN) {
  if (lastN === null) {
    return "";
  }
  return ` (last ${lastN} game${lastN === 1 ? "" : "s"})`;
}

function formatSeasonLabel(season, league = currentLeague) {
  const year = Number(season);
  if (league === "MBB" && Number.isFinite(year)) {
    return `${year - 1}-${String(year).slice(-2)}`;
  }
  return String(season);
}

// ------------------------------
// Higher Than toggle
// ------------------------------

function updateToggleUI() {
  highPercentageToggle.setAttribute(
    "aria-pressed",
    String(highPercentageFilterEnabled)
  );
  highPercentageToggleLabel.textContent =
    highPercentageFilterEnabled
      ? "Filter ≥ Higher Than: On"
      : "Filter ≥ Higher Than: Off";
  Object.assign(highPercentageToggle.style, {
    padding: "9px 13px",
    borderRadius: "12px",
    border: "1px solid rgba(255,255,255,0.22)",
    color: "#e5efff",
    fontWeight: "700",
    fontSize: "13px",
    cursor: "pointer",
    display: "inline-flex",
    alignItems: "center",
    gap: "8px",
    transition: "background 0.2s ease",
    background: highPercentageFilterEnabled
      ? "rgba(34,197,94,0.25)"
      : "rgba(255,255,255,0.08)",
  });
  Object.assign(toggleIndicator.style, {
    display: "inline-block",
    width: "9px",
    height: "9px",
    borderRadius: "50%",
    background: highPercentageFilterEnabled
      ? "#4ade80"
      : "#94a3b8",
  });
}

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
  sportsGameOddsTeamTotals = new Map()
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
    const awayTeamTotal = formatBettingLine(currentLeague === "MBB" ? game.away_team_total : teamTotals?.awayTotal);
    const homeTeamTotal = formatBettingLine(currentLeague === "MBB" ? game.home_team_total : teamTotals?.homeTotal);
    const matchup = {
      matchup: `${awayTeam} @ ${homeTeam}`,
      away_team: awayTeam,
      home_team: homeTeam,
      away_moneyline: formatBettingLine(bettingLine?.away_moneyline_open),
      home_moneyline: formatBettingLine(bettingLine?.home_moneyline_open),
      away_spread: formatBettingLine(bettingLine?.away_spread_close_line),
      home_spread: formatBettingLine(bettingLine?.home_spread_close_line),
      total_line: formatBettingLine(bettingLine?.total_line),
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
    if (currentLeague === "NFL") {
      matchup.away_implied_total =
        awayTeamTotal === null ? null : Number(awayTeamTotal);
      matchup.home_implied_total =
        homeTeamTotal === null ? null : Number(homeTeamTotal);
    } else if (currentLeague === "MBB") {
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
    }
    matchup.away_implied_vs_average = calculateImpliedVsAverage(
      matchup.away_implied_total,
      awayStats?.avg_points_for
    );
    matchup.home_implied_vs_average = calculateImpliedVsAverage(
      matchup.home_implied_total,
      homeStats?.avg_points_for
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

// ------------------------------
// Dropdown initialization
// ------------------------------

function cfbTeamMatchesFilter(row) {
  if (currentLeague !== "CFB" || cfbTeamFilterValue === "all") {
    return currentLeague !== "CFB" ||
      POWER_FOUR_CONFERENCES.includes(String(row.conference ?? "").toUpperCase()) ||
      row.is_ap_top_25 === true ||
      (Number(row.ap_rank) >= 1 && Number(row.ap_rank) <= 25);
  }
  if (cfbTeamFilterValue === "ap_top_25") {
    if (Object.prototype.hasOwnProperty.call(row, "ap_rank")) {
      return Number(row.ap_rank) >= 1 && Number(row.ap_rank) <= 25;
    }
    return row.is_ap_top_25 === true;
  }
  return String(row.conference ?? "").toUpperCase() === cfbTeamFilterValue;
}

function cfbGameMatchesFilter(game) {
  if (currentLeague !== "CFB") {
    return true;
  }
  const teams = [
    { conference: game.away_conference, rank: game.away_ap_rank },
    { conference: game.home_conference, rank: game.home_ap_rank },
  ];
  if (cfbTeamFilterValue === "all") {
    return teams.some(
      (team) =>
        POWER_FOUR_CONFERENCES.includes(
          String(team.conference ?? "").toUpperCase()
        ) ||
        (Number(team.rank) >= 1 && Number(team.rank) <= 25)
    );
  }
  if (cfbTeamFilterValue === "ap_top_25") {
    return teams.some(
      (team) => Number(team.rank) >= 1 && Number(team.rank) <= 25
    );
  }
  return teams.some(
    (team) =>
      String(team.conference ?? "").toUpperCase() === cfbTeamFilterValue
  );
}

function teamMatchesFilter(row) {
  if (currentLeague !== "MBB") {
    return cfbTeamMatchesFilter(row);
  }
  if (mbbTeamFilterValue === "all") {
    return true;
  }
  if (mbbTeamFilterValue === "ap_top_25") {
    return Number(row.ap_rank) >= 1 && Number(row.ap_rank) <= 25;
  }
  return row.conference === mbbTeamFilterValue;
}

function mbbGameMatchesFilter(game) {
  if (mbbTeamFilterValue === "all") {
    return true;
  }
  return ["away", "home"].some((side) => {
    const id = game[`${side}_team_id`];
    const row = latestTeamRows.find((team) =>
      id != null ? String(team.team_id) === String(id) : getTeamName(team) === game[`${side}_team`]
    );
    return row && teamMatchesFilter(row);
  });
}

function updateViewUI() {
  const futuresView = currentView === "futures";
  const isMbb = currentLeague === "MBB";
  tableTitle.textContent = futuresView
    ? isMbb
      ? "Men's College Basketball Futures"
      : "Betting Futures"
    : isMbb
      ? "Men's College Basketball Game History"
      : "Betting History";
  percentagesViewButton.setAttribute(
    "aria-pressed",
    String(currentView === "percentages")
  );
  futuresViewButton.setAttribute("aria-pressed", String(futuresView));
  gamesCard.hidden = false;
  riskCard.hidden = false;
  metricControls.hidden = false;
  columnVisibilityPanel.hidden = false;
  teamControl.hidden = futuresView;
  seasonControl.hidden = futuresView;
  bettingViewToggle.hidden = false;
  highPercentageToggle.hidden = false;
  cfbTeamFilterControl.hidden = currentLeague !== "CFB";
  mbbTeamFilterControl.hidden = !isMbb;
  teamLocationToggle.hidden = futuresView;
  seasonSelect.disabled = !futuresView && selectedTeam !== "";
  nflTab.setAttribute("aria-selected", String(currentLeague === "NFL"));
  cfbTab.setAttribute("aria-selected", String(currentLeague === "CFB"));
  mbbTab.setAttribute("aria-selected", String(isMbb));
  overallLocationButton.setAttribute(
    "aria-pressed",
    String(teamLocation === "overall")
  );
  homeLocationButton.setAttribute(
    "aria-pressed",
    String(teamLocation === "home")
  );
  awayLocationButton.setAttribute(
    "aria-pressed",
    String(teamLocation === "away")
  );
  percentageModeButton.setAttribute(
    "aria-pressed",
    String(metricDisplayMode === "percentage")
  );
  recordModeButton.setAttribute(
    "aria-pressed",
    String(metricDisplayMode === "record")
  );
}

function populateSeasonDropdown() {
  seasonSelect.replaceChildren();
  seasons.forEach((season) => {
    const option = document.createElement("option");
    option.value = String(season);
    option.textContent = formatSeasonLabel(season);
    seasonSelect.appendChild(option);
  });
  if (seasons.length) {
    seasonSelect.value = String(seasons[seasons.length - 1]);
  }
}

function populateTeamDropdown(teamRows) {
  teamSelect.replaceChildren();
  const allOption = document.createElement("option");
  allOption.value = "";
  allOption.textContent = "All Teams";
  teamSelect.appendChild(allOption);
  const teams = [
    ...new Set(
      teamRows
        .filter(teamMatchesFilter)
        .map(getTeamName)
        .filter((name) => name && name !== "Unknown")
    ),
  ].sort((a, b) => a.localeCompare(b));
  teams.forEach((team) => {
    const option = document.createElement("option");
    option.value = team;
    option.textContent = team;
    teamSelect.appendChild(option);
  });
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

function populateCfbTeamFilter() {
  const options = [
    ["all", "All Power 4 + AP Top 25"],
    ["ap_top_25", "AP Top 25"],
    ...POWER_FOUR_CONFERENCES.map((conference) => [
      conference,
      conference === "BIG TEN" ? "Big Ten" : conference === "BIG 12" ? "Big 12" : conference,
    ]),
  ];
  cfbTeamFilter.replaceChildren();
  options.forEach(([value, label]) => {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    cfbTeamFilter.appendChild(option);
  });
  cfbTeamFilter.value = cfbTeamFilterValue;
}

// ------------------------------
// Column visibility controls
// ------------------------------

function styleColumnControls() {
  if (!columnToggles) {
    return;
  }
  Object.assign(columnToggles.style, {
    display: "flex",
    flexWrap: "wrap",
    alignItems: "center",
    gap: "8px",
    marginTop: "10px",
  });
  if (showAllColumnsButton) {
    Object.assign(showAllColumnsButton.style, {
      cursor: "pointer",
      padding: "6px 10px",
      borderRadius: "8px",
      border: "1px solid rgba(255,255,255,0.2)",
      background: "rgba(255,255,255,0.08)",
      color: "inherit",
      fontSize: "12px",
      fontWeight: "600",
    });
  }
}

function renderColumnToggles(columns) {
  if (!columnToggles) {
    return;
  }
  columnToggles.replaceChildren();
  columns.forEach((column) => {
    // Keep the identifying column visible and non-toggleable.
    if (
      column.type === "team" ||
      column.type === "matchup" ||
      column.key === "team_name"
    ) {
      return;
    }

    // Excluded fields are never offered as toggles.
    const derivedDisplayColumn =
      column.type === "implied-vs-average" ||
      column.type === "implied-team-totals";
    if (isExcludedMetricKey(column.key) && !derivedDisplayColumn) {
      return;
    }

    // New columns default to visible.
    if (!columnVisibility.has(column.key)) {
      columnVisibility.set(column.key, true);
    }
    const label = document.createElement("label");
    const checkbox = document.createElement("input");
    const text = document.createElement("span");
    checkbox.type = "checkbox";
    checkbox.checked = columnVisibility.get(column.key);
    checkbox.dataset.columnKey = column.key;
    text.textContent = getColumnToggleLabel(column);
    Object.assign(label.style, {
      display: "inline-flex",
      alignItems: "center",
      gap: "6px",
      padding: "6px 9px",
      borderRadius: "8px",
      border: "1px solid rgba(255,255,255,0.16)",
      background: "rgba(255,255,255,0.04)",
      cursor: "pointer",
      fontSize: "12px",
      userSelect: "none",
    });
    checkbox.style.cursor = "pointer";
    checkbox.addEventListener("change", () => {
      columnVisibility.set(column.key, checkbox.checked);
      applyColumnVisibility();
    });
    label.appendChild(checkbox);
    label.appendChild(text);
    columnToggles.appendChild(label);
  });
  styleColumnControls();
}

function getColumnToggleLabel(column) {
  if (column.key === "implied_vs_average" && column.label === "Average vs. Team Total") {
    return "Avg vs. Team Total";
  }
  const compactLabels = {
    avg_points_for_against: "Avg Points F/A",
    implied_vs_average: "Avg vs. Imp TT",
    implied_team_totals: "Imp TT",
  };
  return compactLabels[column.key] ?? column.label;
}

function applyColumnVisibility() {
  const columns = getTableColumns();
  columns.forEach((column, index) => {

    // Team always remains visible.
    const visible =
      column.type === "team" ||
      column.type === "matchup" ||
      columnVisibility.get(column.key) !== false;
    const header = headerRow.children[index];
    if (header) {
      header.hidden = !visible;
    }
    Array.from(tbody.querySelectorAll("tr")).forEach((row) => {
      const cell = row.children[index];
      if (cell) {
        cell.hidden = !visible;
      }
    });
  });
}

function showAllColumns() {
  getTableColumns().forEach((column) => {
    columnVisibility.set(column.key, true);
  });
  renderTable();
}

function handleMetricDisplayModeChange(mode) {
  if (metricDisplayMode === mode) {
    return;
  }
  metricDisplayMode = mode;
  updateViewUI();
  renderTable();
}

// ------------------------------
// Table rendering
// ------------------------------

function setCellContent(cell, text) {
  let content = cell.querySelector(".cell-content");
  if (!content) {
    content = document.createElement("span");
    content.className = "cell-content";
    cell.replaceChildren(content);
  }
  content.textContent = text;
}

function createCell(text, className = "") {
  const cell = document.createElement("td");
  if (className) {
    cell.className = className;
  }
  setCellContent(cell, text);
  return cell;
}

function wrapTeamWords(teamName) {
  return String(teamName).trim().split(/\s+/).join("\n");
}

function getDisplayValue(row, column) {
  if (column.type === "season") {
    return row.season === null || row.season === undefined
      ? "—"
      : formatSeasonLabel(row.season);
  }
  if (column.type === "matchup") {
    if (currentLeague === "MBB") {
      const away = String(row.away_team ?? "—");
      const home = String(row.home_team ?? "—");
      return narrowTableViewport.matches
        ? `${wrapTeamWords(away)}\n@\n${wrapTeamWords(home)}`
        : `${away}\n@\n${home}`;
    }
    const matchup = String(row.matchup ?? "—");
    return narrowTableViewport.matches
      ? matchup.replace(" @ ", "\n@\n")
      : matchup;
  }
  if (column.type === "team-score-totals") {
    return `${row.away_team} ${row.away_team_total ?? "—"}\n${row.home_team} ${row.home_team_total ?? "—"}`;
  }
  if (column.type === "implied-team-totals") {
    if (
      row.away_implied_total === null ||
      row.away_implied_total === undefined ||
      row.home_implied_total === null ||
      row.home_implied_total === undefined
    ) {
      return "—";
    }
    return `${row.away_team} ${Number(row.away_implied_total).toFixed(1)} / ${row.home_team} ${Number(row.home_implied_total).toFixed(1)}`;
  }
  if (column.type === "implied-vs-average") {
    const showImpliedMarker = mbbHasActualTeamTotals();
    const awayMarker = showImpliedMarker && !row.away_actual_team_total && row.away_implied_vs_average !== null ? "*" : "";
    const homeMarker = showImpliedMarker && !row.home_actual_team_total && row.home_implied_vs_average !== null ? "*" : "";
    return `${row.away_team} ${formatAverageDifference(
      row.away_implied_vs_average
    )}${awayMarker}\n${row.home_team} ${formatAverageDifference(
      row.home_implied_vs_average
    )}${homeMarker}`;
  }
  if (column.type === "team-pick") {
    const team = row[column.teamKey];
    if (
      currentView === "futures" &&
      column.teamKey === "winning_team" &&
      row.winning_team_tie
    ) {
      return `${row.away_team} (${row.away_moneyline ?? "—"}) | ${row.home_team} (${row.home_moneyline ?? "—"})`;
    }
    if (
      currentView === "futures" &&
      column.teamKey === "covering_team" &&
      row.covering_team_tie
    ) {
      const spreadValue =
        row.away_spread !== null &&
        row.away_spread !== undefined &&
        row.away_spread !== "" &&
        Number.isFinite(Number(row.away_spread))
          ? row.away_spread
          : row.home_spread;
      const spread = Number(spreadValue);
      const absoluteSpread =
        spreadValue !== null &&
        spreadValue !== undefined &&
        spreadValue !== "" &&
        Number.isFinite(spread)
          ? String(Math.abs(spread))
          : "—";
      return `TIE (${absoluteSpread}) ${formatAverageDifference(
        row.away_point_diff
      )}`;
    }
    if (!team) {
      return "—";
    }
    if (currentView !== "futures") {
      return String(team);
    }
    const isAwayTeam = team === row.matchup.split(" @ ")[0];
    let line =
      column.teamKey === "winning_team"
        ? isAwayTeam
          ? row.away_moneyline
          : row.home_moneyline
        : isAwayTeam
          ? row.away_spread
          : row.home_spread;
    if (currentLeague === "MBB" && column.teamKey === "covering_team" &&
        line !== null && line !== undefined && line !== "" && Number(line) > 0) {
      line = `+${Number(line)}`;
    }
    const pointDiff =
      isAwayTeam ? row.away_point_diff : row.home_point_diff;
    const pointDiffDisplay =
      column.key === "ats_pct"
        ? ` ${formatAverageDifference(pointDiff)}`
        : "";
    return `${team} (${line ?? "—"})${pointDiffDisplay}`;
  }
  if (column.type === "team") {
    const teamName = getTeamName(row);
    if (currentLeague === "MBB" && currentView !== "futures") {
      return wrapTeamWords(teamName);
    }
    if (currentLeague === "CFB" && currentView !== "futures") {
      const words = teamName.trim().split(/\s+/);
      if (words.length === 2) {
        return words.join("\n");
      }
    }
    return teamName;
  }
  if (column.key === "avg_points_for_against") {
    const pointsFor = getMetricValue(row, "avg_points_for");
    const pointsAgainst = getMetricValue(row, "avg_points_against");
    if (
      pointsFor === null ||
      pointsFor === undefined ||
      pointsAgainst === null ||
      pointsAgainst === undefined ||
      !Number.isFinite(Number(pointsFor)) ||
      !Number.isFinite(Number(pointsAgainst))
    ) {
      return "—";
    }
    return `For: ${Number(pointsFor).toFixed(1)}\nAgainst: ${Number(pointsAgainst).toFixed(1)}`;
  }
  if (column.key === "scoring_rank_off_def") {
    const offense = getMetricValue(row, "scoring_off_rank");
    const defense = getMetricValue(row, "scoring_def_rank");
    return `Off: ${offense ?? "—"}\nDef: ${defense ?? "—"}`;
  }
  if (column.key === "opponents_record") {
    return formatRecord(row.opponent_wins, row.opponent_losses);
  }
  const value = getMetricValue(row, column.key);
  if (
    currentLeague === "MBB" &&
    ["avg_points_for", "avg_points_against"].includes(column.key)
  ) {
    return value === null || value === undefined || !Number.isFinite(Number(value))
      ? "—"
      : Number(value).toFixed(1);
  }
  if (column.type === "percentage") {
    const displayValue = metricDisplayMode === "record"
      ? formatMetricRecord(row, column.key)
      : formatPct(value);
    if (currentView === "futures" && column.key === "over_pct") {
      if (metricDisplayMode === "record") {
        return `${displayValue}\n(${row.total_line ?? "—"})\u00a0${formatAverageDifference(row.over_line_diff)}`;
      }
      return `${displayValue} (${row.total_line ?? "—"}) ${formatAverageDifference(row.over_line_diff)}`;
    }
    if (column.key === "over_pct") {
      return `${displayValue} ${formatAverageDifference(
        getMetricValue(row, "over_line_diff")
      )}`;
    }
    if (column.key === "ats_pct") {
      return `${displayValue} ${formatAverageDifference(
        getMetricValue(row, currentLeague === "MBB" ? "ats_line_diff" : "point_diff")
      )}`;
    }
    return displayValue;
  }
  if (value === null || value === undefined || value === "") {
    return "—";
  }
  return String(value);
}

function formatMetricRecord(row, key) {
  const metric = key.replace(/_pct$/, "");
  if (currentView === "futures" && metric === "over") {
    const awayRecord = currentLeague === "MBB"
      ? formatMbbRecord({over_wins: row.over_away_wins, over_losses: row.over_away_losses,
          over_pushes: row.over_away_pushes}, "over")
      : formatRecord(row.over_away_wins, row.over_away_losses);
    const homeRecord = currentLeague === "MBB"
      ? formatMbbRecord({over_wins: row.over_home_wins, over_losses: row.over_home_losses,
          over_pushes: row.over_home_pushes}, "over")
      : formatRecord(row.over_home_wins, row.over_home_losses);
    return `${row.away_team} ${awayRecord} | ${row.home_team} ${homeRecord}`;
  }
  const prefix = teamLocation === "overall" ? "" : `${teamLocation}_`;
  if (currentLeague === "MBB") {
    return formatMbbRecord(row, metric, prefix);
  }
  return formatRecord(
    row[`${prefix}${metric}_wins`],
    row[`${prefix}${metric}_losses`]
  );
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

function formatRecord(wins, losses) {
  if (
    wins === null ||
    wins === undefined ||
    losses === null ||
    losses === undefined
  ) {
    return "—";
  }
  return `${wins}-${losses}`;
}

function getMetricValue(row, key) {
  if (
    currentView === "percentages" &&
    teamLocation !== "overall" &&
    [
      "win_pct",
      "over_pct",
      "ats_pct",
      "over_line_diff",
      "point_diff",
      "avg_points_for",
      "avg_points_against",
    ].concat(currentLeague === "MBB"
      ? ["ats_line_diff", "scoring_off_rank", "scoring_def_rank"]
      : []).includes(key)
  ) {
    return row[`${teamLocation}_${key}`];
  }
  return row[key];
}

function addMbbScoringRanks(rows) {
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

function formatAverageDifference(value) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) {
    return "[—]";
  }
  const difference = Number(Number(value).toFixed(1));
  const formatted = Math.abs(difference).toFixed(1);
  return `[${difference > 0 ? "+" : difference < 0 ? "-" : ""}${formatted}]`;
}

function getWrappedLineCount(text, maxWidth, context) {
  let lineCount = 0;
  for (const explicitLine of String(text).split(/\r?\n/)) {
    lineCount += 1;
    let lineWidth = 0;
    for (const word of explicitLine.split(/\s+/).filter(Boolean)) {
      const spaceWidth = lineWidth > 0 ? context.measureText(" ").width : 0;
      const wordWidth = context.measureText(word).width;
      if (wordWidth > maxWidth) {
        return Infinity;
      }
      if (lineWidth + spaceWidth + wordWidth <= maxWidth) {
        lineWidth += spaceWidth + wordWidth;
        continue;
      }
      if (lineWidth > 0) {
        lineCount += 1;
        lineWidth = 0;
      }
      lineWidth = wordWidth;
    }
  }
  return lineCount;
}

function getColumnWidth(texts, context, minimumWidth) {
  const content = texts.map(String);
  const widestText = Math.max(
    1,
    ...content.map((text) => context.measureText(text.replace(/\r?\n/g, " ")).width)
  );
  let low = 1;
  let high = widestText;
  while (high - low > 1) {
    const middle = (low + high) / 2;
    if (content.every((text) => getWrappedLineCount(text, middle, context) <= 3)) {
      high = middle;
    } else {
      low = middle;
    }
  }
  return Math.max(minimumWidth, Math.ceil(high) + 24);
}

function renderTable() {
  tbody.replaceChildren();
  headerRow.replaceChildren();
  const columns = getTableColumns();
  const table = document.getElementById("metricsTable");
  table.classList.toggle(
    "cfb-history",
    currentLeague === "CFB" && currentView !== "futures"
  );
  table.classList.toggle(
    "mbb-history",
    currentLeague === "MBB" && currentView !== "futures"
  );
  table.classList.toggle(
    "mbb-futures",
    currentLeague === "MBB" && currentView === "futures"
  );
  const displayRows = metrics.map((row) =>
    columns.map((column) => getDisplayValue(row, column))
  );
  const historicalView = selectedTeam !== "";
  const measuringCanvas = document.createElement("canvas");
  const measuringContext = measuringCanvas.getContext("2d");
  const headingContext = document.createElement("canvas").getContext("2d");
  if (!measuringContext) {
    throw new Error("Unable to measure table column widths.");
  }
  measuringContext.font = getComputedStyle(table).font;
  if (!headingContext) {
    throw new Error("Unable to measure table heading widths.");
  }
  headingContext.font = getComputedStyle(
    table.querySelector("th") ?? table
  ).font;
  const columnWidths = columns.map((column, index) => {
    const values = displayRows.map((row) => row[index]);
    const headingWidth = getColumnWidth(
      [column.label],
      headingContext,
      0
    );
    if (
      (currentLeague === "CFB" || currentLeague === "MBB") &&
      currentView !== "futures" &&
      column.type === "team"
    ) {
      const widestTeamWord = Math.max(
        0,
        ...values.flatMap((value) =>
          String(value)
            .split(/\r?\n/)
            .map((line) => measuringContext.measureText(line).width)
        )
      );
      return Math.max(headingWidth, Math.ceil(widestTeamWord + 24));
    }
    if (index === 0 && (column.type === "team" || column.type === "matchup")) {
      if (column.type === "matchup" && (narrowTableViewport.matches || currentLeague === "MBB")) {
        const widestLine = Math.max(
          headingWidth - 24,
          measuringContext.measureText("@").width,
          ...values.flatMap((value) =>
            String(value)
              .split(/\r?\n/)
              .map((line) => measuringContext.measureText(line).width)
          )
        );
        return Math.max(64, Math.ceil(widestLine + 24));
      }
      const maxCharacters = Math.max(
        column.label.length,
        ...values.map((value) => String(value).length)
      );
      const characterWidth = measuringContext.measureText("0").width;
      return Math.max(
        Math.ceil((maxCharacters + 4) * characterWidth + 24),
        headingWidth
      );
    }
    const minWidth =
      column.key === "avg_points_for_against" ? 200 : 112;
    return Math.max(
      minWidth,
      getColumnWidth(values, measuringContext, 0),
      headingWidth
    );
  });
  table.style.setProperty(
    "--table-min-width",
    `${columnWidths.reduce((total, width) => total + width, 0)}px`
  );
  table.querySelector("colgroup")?.remove();
  const colgroup = document.createElement("colgroup");
  columnWidths.forEach((width) => {
    const col = document.createElement("col");
    col.style.width = `${width}px`;
    colgroup.appendChild(col);
  });
  table.prepend(colgroup);
  columns.forEach((column) => {
    const th = document.createElement("th");
    const content = document.createElement("span");
    content.className = "cell-content";
    content.textContent = column.label;
    th.appendChild(content);
    th.dataset.columnKey = column.key;
    headerRow.appendChild(th);
  });
  if (metrics.length === 0) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = columns.length;
    cell.textContent =
      currentView === "futures"
        ? "No upcoming matchups found."
        : historicalView
          ? `No historical statistics found for ${selectedTeam}.`
          : "No statistics available for this season.";
    row.appendChild(cell);
    tbody.appendChild(row);
    renderColumnToggles(columns);
    applyColumnVisibility();
    return;
  }
  displayRows.forEach((values, rowIndex) => {
    const data = metrics[rowIndex];
    const row = document.createElement("tr");
    columns.forEach((column, columnIndex) => {
      const value = values[columnIndex];
      const percentageColumn =
        column.type === "percentage" ||
        (column.type === "team-pick" && currentView === "futures");
      const cell = createCell(
        value,
        percentageColumn ? "metric-cell" : ""
      );
      cell.dataset.columnKey = column.key;
      if (percentageColumn) {
        const percentage = getPercentageValue(
          getMetricValue(data, column.key)
        );
        cell.dataset.metric = column.key;
        cell.dataset.colorable = String(
          column.type === "percentage"
        );
        cell.dataset.percentage =
          percentage === null ? "" : String(percentage);
        cell.dataset.originalText = value;
      }
      row.appendChild(cell);
    });
    tbody.appendChild(row);
  });
  renderColumnToggles(columns);
  applyPercentageFilter();
  applyColumnVisibility();
}

// ------------------------------
// Percentage filtering and coloring
// ------------------------------

function applyPercentageFilter() {
  const lower = Number(lowerMarker.value);
  const higher = Number(higherMarker.value);
  const rows = tbody.querySelectorAll("tr");
  rows.forEach((row) => {
    const cells = row.querySelectorAll("td.metric-cell");
    const riskItems = Array.from(cells);
    const hasQualifyingPercentage = riskItems.some(
      (item) => {
        if (item.dataset.percentage === "") {
          return false;
        }
        const value = Number(item.dataset.percentage);
        return Number.isFinite(value) && value >= higher;
      }
    );

    // If filtering is enabled, hide rows where no percentage
    // reaches the selected Higher Than threshold.
    row.hidden =
      highPercentageFilterEnabled &&
      cells.length > 0 &&
      !hasQualifyingPercentage;
    riskItems.forEach((item) => {
      item.classList.remove(
        "val-red",
        "val-yellow",
        "val-green"
      );
      const setContent = (text) => setCellContent(item, text);
      setContent(item.dataset.originalText);
      if (item.dataset.percentage === "" && currentLeague !== "MBB") {
        setContent("—");
        return;
      }
      if (item.dataset.percentage === "") {
        return;
      }
      const value = Number(item.dataset.percentage);
      if (!Number.isFinite(value)) {
        setContent("—");
        return;
      }

      // Hide individual percentages below the threshold.
      if (highPercentageFilterEnabled && value < higher) {
        setContent("");
        return;
      }

      if (item.dataset.colorable !== "true") {
        return;
      }

      // Apply risk-scale coloring.
      if (value < lower) {
        item.classList.add("val-red");
      } else if (value > higher) {
        item.classList.add("val-green");
      } else {
        item.classList.add("val-yellow");
      }
    });
  });
  applyColumnVisibility();
}

async function loadCurrentView() {
  const version = ++requestVersion;
  const view = currentView;
  const league = currentLeague;
  const team = view !== "futures" ? selectedTeam : "";
  const season = Number(seasonSelect.value);

  try {
    if (view === "futures") {
      statusEl.textContent = "Loading betting futures...";
      const futures = await fetchFutures(league);
      if (
        version !== requestVersion ||
        currentView !== view ||
        currentLeague !== league
      ) {
        return;
      }
      if (league === "MBB") {
        if (
          !["SportsGameOdds", "The Odds API"].includes(futures.source) ||
          futures.bookmaker !== "DraftKings" ||
          !Array.isArray(futures.games)
        ) {
          throw new Error("DraftKings men's basketball futures data is invalid.");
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
        metrics = buildFuturesMetrics(
          futures.games.filter(mbbGameMatchesFilter),
          seasonMetrics.rows
        );
        renderTable();
        const impliedNote = mbbHasActualTeamTotals()
          ? " * indicates an implied total and its corresponding average difference."
          : "";
        statusEl.textContent = metrics.length
          ? `Loaded ${metrics.length} upcoming men's college basketball games with DraftKings lines${describeWindow(lastN)}.${impliedNote}`
          : "No upcoming men's college basketball games with DraftKings odds match the selected filter.";
        return;
      }
      let bettingLines = new Map();
      let bettingLinesError = null;
      let sportsGameOddsTeamTotals = new Map();
      let teamTotalsError = null;
      try {
        bettingLines = await fetchBettingLines(league);
      } catch (error) {
        console.error(error);
        bettingLinesError = error;
      }
      if (league === "NFL") {
        try {
          const data = await fetchJSON("./nflTeamTotals.json", {
            cache: "no-store",
          });
          if (
            data.bookmaker !== "DraftKings" ||
            !Array.isArray(data.teamTotals)
          ) {
            throw new Error(
              "SportsGameOdds DraftKings team totals data is invalid."
            );
          }
          sportsGameOddsTeamTotals = new Map(
            data.teamTotals.map((totals) => [
              `${canonicalTeamCode(totals.awayTeam)}@${canonicalTeamCode(totals.homeTeam)}`,
              totals,
            ])
          );
        } catch (error) {
          console.error(error);
          teamTotalsError = error;
        }
      }
      if (
        version !== requestVersion ||
        currentView !== view ||
        currentLeague !== league
      ) {
        return;
      }
      const full = await fetchMetrics(futures.season, null, league);
      if (
        version !== requestVersion ||
        currentView !== view ||
        currentLeague !== league
      ) {
        return;
      }
      setGamesBounds(full.maxGames);
      const lastN = effectiveLastN();
      const seasonMetrics =
        lastN === null
          ? full
          : await fetchMetrics(futures.season, lastN, league);
      if (
        version !== requestVersion ||
        currentView !== view ||
        currentLeague !== league
      ) {
        return;
      }

      metrics = buildFuturesMetrics(
        futures.games.filter(cfbGameMatchesFilter),
        seasonMetrics.rows,
        bettingLines,
        sportsGameOddsTeamTotals
      );
      renderTable();
      const teamTotalsErrorMessage = teamTotalsError
        ? ` SportsGameOdds team totals unavailable: ${teamTotalsError.message}. Run the "Update NFL Team Totals" workflow and verify its API secret.`
        : "";
      statusEl.textContent = metrics.length
        ? `Loaded ${metrics.length} next-game matchups using ${futures.season}${describeWindow(lastN)} statistics.${bettingLinesError ? ` Betting lines unavailable: ${bettingLinesError.message}` : ""}${teamTotalsErrorMessage}`
        : "No upcoming matchups found.";
      return;
    }

    if (!Number.isFinite(season)) {
      return;
    }

    statusEl.textContent = team
      ? `Loading historical statistics for ${team}...`
      : `Loading metrics for season ${formatSeasonLabel(season, league)}...`;
    const full = await fetchMetrics(team ? null : season, null, league);
    if (
      version !== requestVersion ||
      currentView !== view ||
      currentLeague !== league ||
      selectedTeam !== team
    ) {
      return;
    }
    setGamesBounds(full.maxGames);
    const lastN = effectiveLastN();
    const result =
      lastN === null
        ? full
        : await fetchMetrics(team ? null : season, lastN, league);
    if (
      version !== requestVersion ||
      currentView !== view ||
      currentLeague !== league ||
      selectedTeam !== team
    ) {
      return;
    }
    const historyRows = league === "MBB" ? addMbbScoringRanks(result.rows) : result.rows;
    metrics = team
      ? historyRows
          .filter((row) => getTeamName(row) === team)
          .sort((a, b) => Number(b.season) - Number(a.season))
      : historyRows.filter(teamMatchesFilter);
    renderTable();
    const viewType = team ? "seasons" : "teams";
    statusEl.textContent =
      `Loaded ${metrics.length} ${viewType} for ${team || formatSeasonLabel(season, league)}${describeWindow(lastN)}.`;
  } catch (error) {
    if (version !== requestVersion) {
      return;
    }
    console.error(error);
    statusEl.textContent = `Failed: ${error.message}`;
  }
}

// ------------------------------
// Event handlers
// ------------------------------

function handleTeamChange() {
  selectedTeam = teamSelect.value;
  updateViewUI();
  loadCurrentView();
}

function handleLeagueChange(league) {
  if (currentLeague === league) {
    return;
  }
  currentLeague = league;
  selectedTeam = "";
  cfbTeamFilterValue = "ap_top_25";
  mbbTeamFilterValue = "ap_top_25";
  if (league === "MBB") {
    currentView = "percentages";
    teamLocation = "overall";
  }
  updateViewUI();
  initializeLeagueData(league);
}

function handleCfbTeamFilterChange() {
  cfbTeamFilterValue = cfbTeamFilter.value;
  selectedTeam = "";
  populateTeamDropdown(latestTeamRows);
  updateViewUI();
  loadCurrentView();
}

function handleMbbTeamFilterChange() {
  mbbTeamFilterValue = mbbTeamFilter.value;
  selectedTeam = "";
  populateTeamDropdown(latestTeamRows);
  updateViewUI();
  loadCurrentView();
}

function handleViewChange(view) {
  if (currentView === view) {
    return;
  }
  currentView = view;
  updateViewUI();
  loadCurrentView();
}

function handleRiskChange() {
  updateRiskUI(
    Number(lowerMarker.value),
    Number(higherMarker.value)
  );
  applyPercentageFilter();
}

// Update the label immediately, but wait for the slider to settle
// before asking the API for new numbers.
function handleGamesChange() {
  if (gamesMax === null) {
    return;
  }
  gamesValue = clamp(Number(gamesSlider.value), 1, gamesMax);
  updateGamesUI();
  clearTimeout(gamesDebounceTimer);
  gamesDebounceTimer = setTimeout(loadCurrentView, GAMES_DEBOUNCE_MS);
}

function handleToggleChange() {
  highPercentageFilterEnabled = !highPercentageFilterEnabled;
  updateToggleUI();
  applyPercentageFilter();
}

function handleTeamLocationChange(location) {
  if (teamLocation === location) {
    return;
  }
  teamLocation = location;
  updateViewUI();
  renderTable();
}

window.addEventListener("resize", () => {
  const isNarrowViewport = narrowTableViewport.matches;
  if (isNarrowTableViewport !== isNarrowViewport) {
    isNarrowTableViewport = isNarrowViewport;
    renderTable();
  }
});
teamSelect.addEventListener("change", handleTeamChange);
seasonSelect.addEventListener("change", loadCurrentView);
nflTab.addEventListener("click", () => handleLeagueChange("NFL"));
cfbTab.addEventListener("click", () => handleLeagueChange("CFB"));
mbbTab.addEventListener("click", () => handleLeagueChange("MBB"));
cfbTeamFilter.addEventListener("change", handleCfbTeamFilterChange);
mbbTeamFilter.addEventListener("change", handleMbbTeamFilterChange);
percentagesViewButton.addEventListener("click", () => {
  handleViewChange("percentages");
});
futuresViewButton.addEventListener("click", () => {
  handleViewChange("futures");
});
overallLocationButton.addEventListener("click", () => {
  handleTeamLocationChange("overall");
});
homeLocationButton.addEventListener("click", () => {
  handleTeamLocationChange("home");
});
awayLocationButton.addEventListener("click", () => {
  handleTeamLocationChange("away");
});
percentageModeButton.addEventListener("click", () => {
  handleMetricDisplayModeChange("percentage");
});
recordModeButton.addEventListener("click", () => {
  handleMetricDisplayModeChange("record");
});
lowerMarker.addEventListener("input", handleRiskChange);
higherMarker.addEventListener("input", handleRiskChange);
gamesSlider.addEventListener("input", handleGamesChange);
highPercentageToggle.addEventListener(
  "click",
  handleToggleChange
);
if (showAllColumnsButton) {
  showAllColumnsButton.addEventListener(
    "click",
    showAllColumns
  );
}

// ------------------------------
// Application initialization
// ------------------------------

async function initializeLeagueData(league) {
  const version = ++requestVersion;
  try {
    statusEl.textContent = `Loading ${league} seasons...`;
    seasons = await fetchSeasons(league);
    if (version !== requestVersion || currentLeague !== league) {
      return;
    }
    if (!seasons.length) {
      throw new Error(`No ${league} seasons returned by the data source.`);
    }
    populateSeasonDropdown();
    const latestSeason = seasons[seasons.length - 1];
    statusEl.textContent =
      `Loading ${league} teams for season ${formatSeasonLabel(latestSeason, league)}...`;
    const latest = await fetchMetrics(latestSeason, null, league);
    if (version !== requestVersion || currentLeague !== league) {
      return;
    }
    latestTeamRows = latest.rows;
    populateCfbTeamFilter();
    populateMbbTeamFilter(latestTeamRows);
    populateTeamDropdown(latestTeamRows);
    selectedTeam = "";
    updateViewUI();
    setGamesBounds(latest.maxGames);
    if (currentView !== "percentages") {
      loadCurrentView();
      return;
    }
    const historyRows = league === "MBB" ? addMbbScoringRanks(latest.rows) : latest.rows;
    metrics = historyRows.filter(teamMatchesFilter);
    renderTable();
    statusEl.textContent =
      `Loaded ${metrics.length} ${league} teams for ${formatSeasonLabel(latestSeason, league)}.`;
  } catch (error) {
    if (version !== requestVersion || currentLeague !== league) {
      return;
    }
    console.error(error);
    statusEl.textContent = `Failed: ${error.message}`;
  }
}
updateRiskUI(
  Number(lowerMarker.value),
  Number(higherMarker.value)
);
updateGamesUI();
updateToggleUI();
styleColumnControls();
populateCfbTeamFilter();
initializeLeagueData("NFL");
