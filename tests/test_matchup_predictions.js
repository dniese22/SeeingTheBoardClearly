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
  globalThis.makeRow = (league, awayOver, homeOver, awayAvg, homeAvg, total) => {
    currentLeague = league;
    const game = {event_id: "1", away_team: "Away", home_team: "Home",
      away_team_id: 1, home_team_id: 2, total_line: total};
    const stats = [{team: "Away", team_id: 1, over_pct: awayOver, avg_points_for: awayAvg},
      {team: "Home", team_id: 2, over_pct: homeOver, avg_points_for: homeAvg}];
    return buildFuturesMetrics([game], stats, new Map([["1", {total_line: total}]]))[0];
  };
`, context);

for (const league of ["NFL", "CFB", "MBB"]) {
  for (const [awayOver, homeOver, awayAvg, homeAvg, total, expected] of [
    [0.6, 0.6, 28, 25, 45, "YES"],
    [0.8, 0.4, 28, 25, 45, "YES"],
    [0.6, 0.4, 28, 25, 45, "NO"],
    [0.4, 0.4, 28, 25, 45, "NO"],
    [0.6, 0.6, 20, 25, 45, "NO"],
    [0.6, 0.6, 19, 25, 45, "NO"],
    [null, 0.6, 28, 25, 45, "—"],
    [0.6, null, 28, 25, 45, "—"],
    [0.6, 0.6, null, 25, 45, "—"],
    [0.6, 0.6, 28, 25, null, "—"],
  ]) {
    const row = context.makeRow(league, awayOver, homeOver, awayAvg, homeAvg, total);
    assert.equal(context.getDisplayValue(row, {type: "over-prediction"}), `${expected}\nIf Followed: —`, league);
  }
}
assert.equal(context.getDisplayValue({_combined_scored_vs_over: 2, over_pct: ""}, {type: "over-prediction"}), "—\nIf Followed: —");
assert.equal(context.getDisplayValue({_combined_scored_vs_over: 2, over_pct: 1.1}, {type: "over-prediction"}), "—\nIf Followed: —");
assert.equal(context.getPredictionCellClass("YES"), "prediction-yes");
assert.equal(context.getPredictionCellClass("NO"), "prediction-no");
assert.equal(context.getPredictionCellClass("—"), "");
assert.equal(context.getPredictionCellClass("YES\nIf Followed: 1-0-0"), "prediction-yes");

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
const rows = [{home_team: "A", away_team: "B"}, {home_team: "A", away_team: "Z"}];
context.addPredictionRecords(rows, games, "NFL", null);
assert.deepEqual({...rows[0]._prediction_record}, {wins: 1, losses: 1, pushes: 1});
assert.deepEqual({...rows[1]._prediction_record}, {wins: 1, losses: 1, pushes: 1});
assert.equal(context.getDisplayValue({_combined_scored_vs_over: 1, over_pct: 0.6,
  _prediction_record: rows[0]._prediction_record}, {type: "over-prediction"}), "YES\nIf Followed: 1-1-1");

const tooRecent = [game(1, "A", "X", 60, 40, 90), game(2, "B", "Y", 60, 50, 100),
  {...game(3, "A", "B", 70, 40, 100), start: "2026-11-03T11:00:00Z"}];
assert.equal(context.calculatePredictionBets(tooRecent, "NFL", null).length, 0);
assert.equal(context.calculatePredictionBets(games.map((entry) => ({...entry, total: null})), "NFL", null).length, 0);
assert.equal(context.calculatePredictionBets(games, "NFL", 1).length, 2);
const mbbRows = [{_home_team_id: "A", _away_team_id: "B"}];
context.addPredictionRecords(mbbRows, games, "MBB", null);
assert.deepEqual({...mbbRows[0]._prediction_record}, {wins: 1, losses: 1, pushes: 1});
