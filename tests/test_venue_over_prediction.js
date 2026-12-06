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
  globalThis.getMetricKeys = () => [];
  globalThis.canonicalTeamCode = team => team;
`, context);

for (const league of ["NFL", "CFB", "MBB"]) {
  context.currentLeague = league;
  for (const [homeOver, awayOver, expected] of [
    [0.6, 0.8, "OVER"], [0.5, 0.8, "UNDER"], [0.8, 0.5, "UNDER"],
    [0, 1, "UNDER"], [null, 0.8, null], [0.8, null, null], ["", 0.8, null],
  ]) {
    const row = context.buildFuturesMetrics(
      [{away_team: "Away", home_team: "Home", away_team_id: 1, home_team_id: 2}],
      [{team: "Away", team_id: 1, away_over_pct: awayOver},
       {team: "Home", team_id: 2, home_over_pct: homeOver}]
    )[0];
    assert.equal(row._venue_total_prediction, expected, league);
    assert.equal(context.getDisplayValue(row, {type: "venue-over-prediction"}), expected ?? "—");
  }
}

const game = (day, home, away, homeScore, awayScore, total, eligible = true) => ({
  start: `2026-11-${String(day).padStart(2, "0")}T12:00:00Z`,
  home, away, home_score: homeScore, away_score: awayScore, total, stats_eligible: eligible,
});
const venueGames = [
  game(1, "H", "X", 60, 40, 90),
  game(1, "Y", "A", 60, 40, 90),
  game(3, "H", "X", 60, 40, 100),
  game(3, "Y", "A", 60, 40, 100),
  game(5, "H", "A", 60, 60, 110),
  game(5, "H", "A", 50, 50, 110),
  game(5, "H", "A", 55, 55, 110),
];
for (const league of ["NFL", "CFB", "MBB"]) {
  const expected = league === "MBB"
    ? ["OVER:wins", "OVER:losses", "OVER:pushes"]
    : ["UNDER:losses", "UNDER:wins", "UNDER:pushes"];
  const targetBets = context.calculatePredictionBets(venueGames, league, null, "venue-total")
    .filter((bet) => bet.home === "H" && bet.away === "A");
  assert.deepEqual(Array.from(targetBets,
    (bet) => `${bet.prediction}:${bet.outcome}`), expected);
  assert.deepEqual({...context.calculatePredictionRecord(venueGames, league, null, "venue-total")},
    {wins: 1, losses: 1, pushes: 3});
  const lastOne = context.calculatePredictionBets(venueGames, league, 1, "venue-total")
    .filter((bet) => bet.home === "H" && bet.away === "A");
  assert.deepEqual(Array.from(lastOne, (bet) => bet.prediction),
    league === "MBB" ? [] : ["UNDER", "UNDER", "UNDER"]);
  const noVenue = [game(1, "X", "H", 60, 40, 90), game(1, "A", "Y", 60, 40, 90),
    game(3, "H", "A", 60, 50, 100)];
  assert.equal(context.calculatePredictionBets(noVenue, league, null, "venue-total").length, 0);
  const missingTotals = [game(1, "H", "X", 60, 40, null),
    game(1, "Y", "A", 60, 40, 90), game(3, "H", "A", 60, 50, 100)];
  assert.equal(context.calculatePredictionBets(missingTotals, league, null, "venue-total").length, 0);
  const tooRecent = [game(1, "H", "X", 60, 40, 90),
    game(2, "Y", "A", 60, 40, 90),
    {...game(3, "H", "A", 60, 50, 100), start: "2026-11-03T11:00:00Z"}];
  assert.equal(context.calculatePredictionBets(tooRecent, league, null, "venue-total").length, 0);
}

vm.runInContext(`
  globalThis.headerRow = {querySelector: () => ({focus() {}})};
  renderTable = () => {};
`, context);
const sortRows = [
  {matchup: "B", _commence_time: "2026-11-02T18:00:00Z", _venue_total_prediction: "UNDER"},
  {matchup: "A", _commence_time: "2026-11-01T18:00:00Z", _venue_total_prediction: "OVER"},
  {matchup: "C", _commence_time: "2026-11-01T19:00:00Z", _venue_total_prediction: null},
  {matchup: "D", _commence_time: "2026-11-01T20:00:00Z", _venue_total_prediction: "UNDER"},
];
context.selectPredictionColumnSort("home_away_over");
assert.deepEqual(Array.from(context.sortFuturesRows(sortRows), (row) => row.matchup), ["A", "D", "B", "C"]);
context.selectPredictionColumnSort("home_away_over");
assert.deepEqual(Array.from(context.sortFuturesRows(sortRows), (row) => row.matchup), ["D", "B", "A", "C"]);
