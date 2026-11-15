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
    assert.equal(context.getDisplayValue(row, {type: "over-prediction"}), expected, league);
  }
}
assert.equal(context.getDisplayValue({_combined_scored_vs_over: 2, over_pct: ""}, {type: "over-prediction"}), "—");
assert.equal(context.getDisplayValue({_combined_scored_vs_over: 2, over_pct: 1.1}, {type: "over-prediction"}), "—");
