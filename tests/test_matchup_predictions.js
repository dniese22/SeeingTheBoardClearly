const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const context = vm.createContext({console, Date, Intl});
for (const file of ["data.js", "table.js"]) {
  vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "static", file), "utf8"), context);
}
vm.runInContext(`
  globalThis.currentView = "predictions";
  globalThis.getTeamName = row => row.team;
  globalThis.getMetricKeys = () => ["over_pct"];
  globalThis.canonicalTeamCode = team => team;
  globalThis.makeRow = (league, awayFor, awayAgainst, homeFor, homeAgainst, total) => {
    currentLeague = league;
    const game = {event_id: "1", away_team: "Away", home_team: "Home",
      away_team_id: 1, home_team_id: 2, total_line: total};
    const stats = [{team: "Away", team_id: 1, avg_points_for: awayFor, avg_points_against: awayAgainst},
      {team: "Home", team_id: 2, avg_points_for: homeFor, avg_points_against: homeAgainst}];
    return buildFuturesMetrics([game], stats, new Map([["1", {total_line: total}]]))[0];
  };
`, context);

for (const league of ["NFL", "CFB", "MBB"]) {
  for (const [awayFor, awayAgainst, homeFor, homeAgainst, total, expected] of [
    [24, 21, 27, 23, 45.5, "OVER"],
    [24, 21, 27, 23, 47.5, "UNDER"],
    [24, 21, 27, 23, 48, "UNDER"],
    [28, 10, 25, 10, 45, "UNDER"],
    [0, 0, 0, 0, 0, "UNDER"],
    [null, 21, 27, 23, 45, "—"],
    [24, null, 27, 23, 45, "—"],
    [24, 21, null, 23, 45, "—"],
    [24, 21, 27, null, 45, "—"],
    [24, 21, 27, 23, null, "—"],
    [24, 21, 27, "", 45, "—"],
    [24, 21, 27, Infinity, 45, "—"],
  ]) {
    const row = context.makeRow(league, awayFor, awayAgainst, homeFor, homeAgainst, total);
    assert.equal(context.getDisplayValue(row, {type: "over-prediction"}), expected, league);
  }
}
assert.equal(context.getDisplayValue({}, {type: "over-prediction"}), "—");
assert.equal(context.getPredictionCellClass("OVER"), "prediction-over");
assert.equal(context.getPredictionCellClass("UNDER"), "prediction-under");
assert.equal(context.getPredictionCellClass("COVER"), "prediction-over");
assert.equal(context.getPredictionCellClass("NOT COVER"), "prediction-under");
assert.equal(context.getPredictionCellClass("OVER†"), "prediction-over");
assert.equal(context.getPredictionCellClass("COVER†"), "prediction-over");
assert.equal(context.getPredictionCellClass("—"), "");
for (const [margin, home, away, spread, expected] of [
  [7, 27, 21, -3, "COVER"],
  [3, 27, 21, -3, "NOT COVER"],
  [7, 24, 21, -3, "NOT COVER"],
  [-2, 20, 22, 3, "COVER"],
  [-3, 20, 22, 3, "NOT COVER"],
  [-2, 19, 22, 3, "NOT COVER"],
  [0, 20, 20, 0, "NOT COVER"],
  [1, 21, 20, 0, "COVER"],
  [null, 27, 21, -3, null],
  [7, null, 21, -3, null],
  [7, 27, null, -3, null],
  [7, 27, 21, null, null],
  [7, 27, 21, "", null],
]) {
  assert.equal(context.predictHomeCover(margin, home, away, spread), expected);
}
for (const league of ["NFL", "CFB", "MBB"]) {
  context.currentLeague = league;
  const game = {event_id: "1", away_team: "Away", home_team: "Home",
    away_team_id: 1, home_team_id: 2, home_spread: -3};
  const stats = [{team: "Away", team_id: 1, avg_points_for: 21},
    {team: "Home", team_id: 2, avg_points_for: 27, point_diff: 7}];
  const row = context.buildFuturesMetrics([game], stats, new Map([["1", {home_spread_close_line: "-3"}]]))[0];
  assert.equal(context.getDisplayValue(row, {type: "cover-prediction"}), "COVER", league);
}
assert.equal(context.getDisplayValue({}, {type: "cover-prediction"}), "—");

const historicalGames = [{
  event_id: "historical",
  away_team: "Away University",
  home_team: "Home University",
}];
const historicalRanks = {
  source: "TeamRankings",
  league: "CFB",
  seasons: {
    "2025": {
      win: [
        {team: "Away University", MOV: 10},
        {team: "Home University", MOV: 5},
      ],
      ats: [
        {team: "Away University", "ATS +/-": 12},
        {team: "Home University", "ATS +/-": 3},
      ],
      over_under: [
        {team: "Away University", "Total +/-": 4},
        {team: "Home University", "Total +/-": -2},
      ],
    },
  },
};
const historicalStats = [
  {team_name: "Away University", avg_points_for: 30, avg_points_against: 20},
  {team_name: "Home University", avg_points_for: 25, avg_points_against: 22},
];
const fallbackLines = context.buildTeamRankingsPredictionFallbacks(
  historicalGames, historicalRanks, historicalStats, "CFB", 2026
);
assert.deepEqual({...fallbackLines.get("historical")}, {total: 47.5, homeSpread: 0});
const historicalPrediction = context.buildFuturesMetrics(
  historicalGames,
  [
    {team: "Away University", avg_points_for: 30, avg_points_against: 20},
    {team: "Home University", avg_points_for: 25, avg_points_against: 22, point_diff: 5},
  ],
  new Map(), new Map(), new Map(), fallbackLines
)[0];
assert.equal(context.getDisplayValue(historicalPrediction, {type: "over-prediction"}), "OVER†");
assert.equal(context.getDisplayValue(historicalPrediction, {type: "cover-prediction"}), "NOT COVER†");
const actualLines = context.buildTeamRankingsPredictionFallbacks(
  historicalGames,
  historicalRanks,
  historicalStats,
  "CFB",
  2026,
  new Map([["historical", {total_line: 50, home_spread_close_line: -4}]])
);
assert.deepEqual({...actualLines.get("historical")}, {total: null, homeSpread: null});
const unsafeAlias = context.buildTeamRankingsPredictionFallbacks(
  [{event_id: "unsafe", away_team: "Tennessee Tech", home_team: "Unknown"}],
  {
    ...historicalRanks,
    seasons: {
      "2025": {
        ...historicalRanks.seasons["2025"],
        win: [{team: "Tennessee", MOV: 10}, ...historicalRanks.seasons["2025"].win],
      },
    },
  },
  historicalStats,
  "CFB",
  2026
);
assert.deepEqual({...unsafeAlias.get("unsafe")}, {total: null, homeSpread: null});

const game = (day, home, away, homeScore, awayScore, total, eligible = true) => ({
  start: `2026-11-${String(day).padStart(2, "0")}T12:00:00Z`,
  home, away, home_score: homeScore, away_score: awayScore, total, stats_eligible: eligible,
});
const games = [
  game(1, "A", "X", 60, 40, 90),
  game(1, "B", "Y", 60, 50, 100),
  game(3, "A", "B", 70, 40, 100),
  game(5, "A", "B", 50, 50, 100),
  game(7, "A", "B", 40, 40, 100),
];
const bets = context.calculatePredictionBets(games, "NFL", null);
assert.deepEqual(Array.from(bets, (bet) => bet.outcome), ["wins", "pushes", "losses"]);
assert.deepEqual({...context.calculatePredictionRecord(games, "NFL", null)}, {wins: 1, losses: 1, pushes: 1});
assert.deepEqual({...context.calculatePredictionRecord([], "NFL", null)}, {wins: 0, losses: 0, pushes: 0});

const tooRecent = [game(1, "A", "X", 60, 40, 90), game(2, "B", "Y", 60, 50, 100),
  {...game(3, "A", "B", 70, 40, 100), start: "2026-11-03T11:00:00Z"}];
assert.equal(context.calculatePredictionBets(tooRecent, "NFL", null).length, 0);
assert.equal(context.calculatePredictionBets(games.map((entry) => ({...entry, total: null})), "NFL", null).length, 0);
assert.equal(context.calculatePredictionBets(games, "NFL", 1).length, 3);
assert.deepEqual({...context.calculatePredictionRecord(games, "MBB", null)}, {wins: 1, losses: 1, pushes: 1});
const withoutPriorTotals = [
  game(1, "A", "X", 60, 40, null),
  game(1, "B", "Y", 60, 50, null),
  game(3, "A", "B", 60, 50, 104),
];
assert.deepEqual(Array.from(context.calculatePredictionBets(withoutPriorTotals, "MBB", null),
  (bet) => `${bet.prediction}:${bet.outcome}`), ["OVER:wins"]);

const allOutcomes = [
  games[0], games[1],
  game(3, "A", "B", 60, 50, 104),
  game(3, "A", "B", 50, 40, 104),
  game(3, "A", "B", 54, 50, 104),
  game(3, "A", "B", 60, 60, 130),
  game(3, "A", "B", 70, 70, 130),
  game(3, "A", "B", 65, 65, 130),
];
for (const league of ["NFL", "CFB", "MBB"]) {
  const outcomes = context.calculatePredictionBets(allOutcomes, league, null);
  assert.deepEqual(Array.from(outcomes, (bet) => `${bet.prediction}:${bet.outcome}`),
    ["OVER:wins", "OVER:losses", "OVER:pushes", "UNDER:wins", "UNDER:losses", "UNDER:pushes"]);
  assert.deepEqual({...context.calculatePredictionRecord(allOutcomes, league, null)},
    {wins: 2, losses: 2, pushes: 2});
}
const coverOutcomes = [
  games[0], games[1],
  {...game(3, "A", "B", 53, 50, null), home_spread: 3},
  {...game(3, "A", "B", 40, 50, null), home_spread: 3},
  {...game(3, "A", "B", 47, 50, null), home_spread: 3},
  {...game(3, "A", "B", 50, 50, null), home_spread: -3},
  {...game(3, "A", "B", 60, 50, null), home_spread: -3},
  {...game(3, "A", "B", 53, 50, null), home_spread: -3},
  {...game(3, "A", "B", 60, 50, null), home_spread: null},
];
for (const league of ["NFL", "CFB", "MBB"]) {
  const results = context.calculatePredictionBets(coverOutcomes, league, null, "cover");
  assert.deepEqual(Array.from(results, (bet) => `${bet.prediction}:${bet.outcome}`),
    ["COVER:wins", "COVER:losses", "COVER:pushes",
      "NOT COVER:wins", "NOT COVER:losses", "NOT COVER:pushes"]);
  assert.deepEqual({...context.calculatePredictionRecord(coverOutcomes, league, null, "cover")},
    {wins: 2, losses: 2, pushes: 2});
}
