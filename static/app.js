const statusEl = document.getElementById("status");
const tbody = document.getElementById("metricsTbody");
const headerRow = document.getElementById("metricsHeaderRow");
const footerRow = document.getElementById("metricsFooterRow");
const columnLogic = document.getElementById("columnLogic");
const tableTitle = document.getElementById("tableTitle");
const percentagesViewButton = document.getElementById("percentagesViewButton");
const futuresViewButton = document.getElementById("futuresViewButton");
const predictionsViewButton = document.getElementById("predictionsViewButton");
const resultsViewButton = document.getElementById("resultsViewButton");
const mmWinnersViewButton = document.getElementById("mmWinnersViewButton");
const resultsWeekControl = document.getElementById("resultsWeekControl");
const resultsWeekFilter = document.getElementById("resultsWeekFilter");
const resultsTeamControl = document.getElementById("resultsTeamControl");
const resultsTeamFilter = document.getElementById("resultsTeamFilter");
const teamLocationToggle = document.getElementById("teamLocationToggle");
const valueModeToggle = document.getElementById("valueModeToggle");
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
let predictionRecord = null;
let venueTotalPredictionRecord = null;
let coverPredictionRecord = null;
let seasons = [];
let currentLeague = "NFL";
let cfbTeamFilterValue = "ap_top_25";
let mbbTeamFilterValue = "ap_top_25";
let latestTeamRows = [];
let selectedTeam = "";
let currentView = "percentages";
let resultsGames = [];
let resultsWeek = RESULTS_LATEST_WEEK;
let resultsTeam = RESULTS_ALL_TEAMS;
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
  "scoring_off_rank",
  "scoring_def_rank",
  "home_scoring_off_rank",
  "home_scoring_def_rank",
  "away_scoring_off_rank",
  "away_scoring_def_rank",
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
  "away_actual_team_total",
  "home_actual_team_total",
  "away_for_vs_opponent_against",
  "home_for_vs_opponent_against",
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

function getTableColumns() {
  const columns = [];

  if (currentView === "mm-winners") {
    return [
      { key: "team_name", label: "Team", type: "team" },
      { key: "scoring_off_rank", label: "Offensive Scoring Rank", type: "mm-rank" },
      { key: "scoring_def_rank", label: "Defensive Scoring Rank", type: "mm-rank" },
    ];
  }

  if (currentView === "results") {
    return [
      { key: "matchup", label: "Matchup", type: "matchup" },
      { key: "result", label: "Result", type: "game-result" },
      { key: "over_result", label: "Over", type: "over-result" },
      { key: "cover_result", label: "Cover ATS", type: "cover-result" },
    ];
  }

  if (currentView === "predictions") {
    return [
      { key: "matchup", label: "Matchup", type: "matchup" },
      { key: "will_go_over", label: "Will It Go Over", type: "over-prediction" },
      { key: "home_away_over", label: "Home and Away Are Overs", type: "venue-over-prediction" },
      { key: "will_home_cover", label: "Will Home Team Cover", type: "cover-prediction" },
    ];
  }

  if (currentLeague === "MBB" && currentView !== "futures") {
    return getMbbHistoryColumns();
  }

  if (currentView === "futures") {
    columns.push({ key: "matchup", label: "Matchup", type: "matchup" });
    columns.push(
      { key: "win_pct", label: "Win", type: "team-pick", teamKey: "winning_team" },
      { key: "over_pct", label: formatColumnLabel("over_pct"), type: "percentage" },
      { key: "ats_pct", label: "Cover ATS", type: "team-pick", teamKey: "covering_team" },
      {
        key: "implied_vs_average",
        label: "Average vs. Team Total (*)",
        type: "implied-vs-average",
      },
      {
        key: "combined_scored_vs_over",
        label: "Avg Combined Scored vs. Over",
        type: "combined-scored-vs-over",
      },
      {
        key: "scored_average_comparison",
        label: "Avg Scored vs. Avg Scored",
        type: "scored-average-comparison",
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
    columns.push({ key: "scoring_rank_off_def", label: "Scoring Rank Off/Def", type: "metric" });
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
    columns.push({ key: "scoring_rank_off_def", label: "Scoring Rank Off/Def", type: "metric" });
  }
  if (currentView !== "futures") {
    columns.push({
      key: "opponents_record",
      label: "Overall Record of Opponents",
      type: "record",
    });
    columns.push({ key: "group_record", label: groupRecordLabel(), type: "record" });
  }
  return columns;
}

function groupRecordLabel() {
  return currentLeague === "NFL" ? "In Division Record" : "In Conference Record";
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
    `Filter ≥ Higher Than${currentView === "predictions" ? ` (${higherMarker.value}%)` : ""}: ${highPercentageFilterEnabled ? "On" : "Off"}`;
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
// Dropdown initialization
// ------------------------------

function teamMatchesFilter(row) {
  if (currentLeague !== "MBB") {
    return cfbTeamMatchesFilter(row);
  }
  return mbbTeamMatchesFilter(row);
}

function updateViewUI() {
  const resultsView = currentView === "results";
  const mmWinnersView = currentView === "mm-winners";
  const matchupView = currentView === "futures" || currentView === "predictions" || resultsView;
  const predictionsView = currentView === "predictions";
  const isMbb = currentLeague === "MBB";
  tableTitle.textContent = mmWinnersView ? "MM Winners" : resultsView ? "Matchup Results"
    : predictionsView ? "Matchup Predictions"
    : matchupView ? "Matchup Stats" : "Team Stats";
  percentagesViewButton.setAttribute(
    "aria-pressed",
    String(currentView === "percentages")
  );
  futuresViewButton.setAttribute("aria-pressed", String(currentView === "futures"));
  predictionsViewButton.setAttribute("aria-pressed", String(predictionsView));
  resultsViewButton.setAttribute("aria-pressed", String(resultsView));
  mmWinnersViewButton.hidden = !isMbb;
  mmWinnersViewButton.setAttribute("aria-pressed", String(mmWinnersView));
  gamesCard.hidden = resultsView || mmWinnersView;
  riskCard.hidden = predictionsView || resultsView || mmWinnersView;
  metricControls.hidden = false;
  valueModeToggle.hidden = predictionsView || resultsView || mmWinnersView;
  columnVisibilityPanel.hidden = false;
  teamControl.hidden = matchupView || mmWinnersView;
  seasonControl.hidden = matchupView || mmWinnersView;
  resultsWeekControl.hidden = !resultsView;
  resultsTeamControl.hidden = !resultsView;
  bettingViewToggle.hidden = false;
  highPercentageToggle.hidden = resultsView || predictionsView || mmWinnersView;
  cfbTeamFilterControl.hidden = currentLeague !== "CFB";
  mbbTeamFilterControl.hidden = !isMbb || mmWinnersView;
  teamLocationToggle.hidden = matchupView || mmWinnersView;
  seasonSelect.disabled = !matchupView && selectedTeam !== "";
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
  updateToggleUI();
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
  if (!teams.includes(selectedTeam)) {
    selectedTeam = "";
  }
  teamSelect.value = selectedTeam;
}

async function loadCurrentView() {
  const version = ++requestVersion;
  const view = currentView;
  const league = currentLeague;
  const team = view === "percentages" ? selectedTeam : "";
  const season = Number(seasonSelect.value);
  if (view === "predictions") {
    predictionRecord = null;
    venueTotalPredictionRecord = null;
    coverPredictionRecord = null;
  }

  try {
    if (view === "mm-winners") {
      statusEl.textContent = "Loading MM Winners...";
      const currentSeason = seasons[seasons.length - 1];
      if (!Number.isInteger(currentSeason)) {
        throw new Error("Current CBB season is unavailable.");
      }
      const full = await fetchMetrics(currentSeason, null, league);
      if (version !== requestVersion || currentView !== view || currentLeague !== league) return;
      metrics = marchMadnessCandidates(full.rows);
      renderTable();
      statusEl.textContent = `${metrics.length} CBB teams have top-50 offensive and defensive scoring ranks for ${formatSeasonLabel(currentSeason, league)}.`;
      return;
    }
    if (view === "results") {
      await loadMatchupResults(version, view, league);
      return;
    }
    if (view !== "percentages") {
      statusEl.textContent = "Loading betting futures...";
      if (league === "MBB") {
        await loadMbbFutures(version, view, league);
        return;
      }
      const futures = await fetchFutures(league);
      if (
        version !== requestVersion ||
        currentView !== view ||
        currentLeague !== league
      ) {
        return;
      }
      let bettingLines = new Map();
      let bettingLinesError = null;
      let sportsGameOddsTeamTotals = new Map();
      let cfbTeamTotals = new Map();
      let collegeOdds = new Map();
      let collegeOddsError = null;
      let teamTotalsError = null;
      try {
        bettingLines = await fetchBettingLines(league);
      } catch (error) {
        console.error(error);
        bettingLinesError = error;
      }
      if (league === "NFL") {
        try {
          sportsGameOddsTeamTotals = await fetchNflTeamTotals();
        } catch (error) {
          console.error(error);
          teamTotalsError = error;
        }
      } else if (league === "CFB") {
        try {
          cfbTeamTotals = await fetchCfbTeamTotals();
        } catch (error) {
          console.error(error);
          teamTotalsError = error;
        }
        try {
          collegeOdds = await fetchCollegeSportsGameOdds(league);
        } catch (error) {
          console.error(error);
          collegeOddsError = error;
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

      const matchupGames = futures.games.filter(cfbGameMatchesFilter).map((game) => {
          if (league === "NFL") {
            mergeNflBettingLines(game, bettingLines, sportsGameOddsTeamTotals);
            return game;
          }
          const supplemental = collegeOdds.get(String(game.event_id));
          if (!supplemental) {
            return game;
          }
          const base = bettingLines.get(String(game.event_id)) ??
            bettingLines.get(`${canonicalTeamCode(game.away_team)}@${canonicalTeamCode(game.home_team)}`);
          bettingLines.set(String(game.event_id), mergeAvailableOdds(base, {
            away_moneyline_open: supplemental.away_moneyline,
            home_moneyline_open: supplemental.home_moneyline,
            away_spread_close_line: supplemental.away_spread,
            home_spread_close_line: supplemental.home_spread,
            total_line: supplemental.total_line,
          }));
          cfbTeamTotals.set(String(game.event_id), mergeAvailableOdds(
            cfbTeamTotals.get(String(game.event_id)),
            { away_team_total: supplemental.away_team_total, home_team_total: supplemental.home_team_total }
          ));
          return game;
        });
      let predictionLineFallbacks = new Map();
      let predictionLineError = null;
      let supplementalPredictionRows = [];
      let predictionScoringError = null;
      if (view === "predictions" && league === "CFB") {
        try {
          supplementalPredictionRows = await fetchSupplementalCfbPredictionScoring(
            futures.season,
            full.rows
          );
          if (version !== requestVersion || currentView !== view || currentLeague !== league) return;
        } catch (error) {
          console.error(error);
          predictionScoringError = error;
        }
        try {
          predictionLineFallbacks = await fetchTeamRankingsPredictionFallbacks(
            matchupGames,
            league,
            futures.season,
            [...full.rows, ...supplementalPredictionRows],
            bettingLines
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
        bettingLines,
        sportsGameOddsTeamTotals,
        cfbTeamTotals,
        predictionLineFallbacks,
        supplementalPredictionRows
      );
      let predictionHistoryError = null;
      if (view === "predictions") {
        try {
          const history = await fetchPredictionHistory(league, futures.season);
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
      const teamTotalsErrorMessage = teamTotalsError
        ? league === "CFB"
          ? ` CFB team totals unavailable: ${teamTotalsError.message}. Using other available lines and implied totals.`
          : ` NFL team totals unavailable: ${teamTotalsError.message}. Using implied totals when possible.`
        : "";
      const impliedNote = view === "predictions"
        ? "" : " * indicates an implied team total.";
      statusEl.textContent = metrics.length
        ? `Loaded ${metrics.length} next-game matchups using ${futures.season}${describeWindow(lastN)} statistics.${view === "predictions" ? ` ${predictionCoverageNote(metrics)}` : ""}${predictionLineError ? ` Historical line estimates unavailable: ${predictionLineError.message}.` : ""}${predictionScoringError ? ` Supplemental CFB scoring unavailable: ${predictionScoringError.message}.` : ""}${bettingLinesError ? ` Betting lines unavailable: ${bettingLinesError.message}` : ""}${teamTotalsErrorMessage}${collegeOddsError ? ` SportsGameOdds unavailable: ${collegeOddsError.message}.` : ""}${predictionHistoryError ? ` Prediction records unavailable: ${predictionHistoryError.message}` : ""}${impliedNote}`
        : `No upcoming matchups found.${teamTotalsErrorMessage}`;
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
    const historyRows = addScoringRanks(result.rows);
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
  clearColumnLogic();
  futuresSortDirection = null;
  futuresSortKey = null;
  predictionSortDirection = null;
  predictionSortKey = null;
  historySort = { key: "team_name", rank: "offense", direction: "ascending" };
  selectedTeam = "";
  cfbTeamFilterValue = "ap_top_25";
  mbbTeamFilterValue = "ap_top_25";
  resultsWeek = RESULTS_LATEST_WEEK;
  resultsTeam = RESULTS_ALL_TEAMS;
  resultsGames = [];
  if (currentView === "mm-winners") currentView = "percentages";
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
  clearColumnLogic();
  futuresSortDirection = null;
  futuresSortKey = null;
  predictionSortDirection = null;
  predictionSortKey = null;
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
predictionsViewButton.addEventListener("click", () => {
  handleViewChange("predictions");
});
resultsViewButton.addEventListener("click", () => {
  handleViewChange("results");
});
mmWinnersViewButton.addEventListener("click", () => {
  handleViewChange("mm-winners");
});
resultsWeekFilter.addEventListener("change", () => {
  resultsWeek = resultsWeekFilter.value;
  applyResultsFilters();
});
resultsTeamFilter.addEventListener("change", () => {
  resultsTeam = resultsTeamFilter.value;
  applyResultsFilters();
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
    const historyRows = addScoringRanks(latest.rows);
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
