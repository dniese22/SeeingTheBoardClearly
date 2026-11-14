const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const context = vm.createContext({ console });
for (const file of ["data.js", "table.js"]) {
  vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "static", file), "utf8"), context);
}
vm.runInContext(`
  globalThis.currentView = "futures";
  globalThis.getTeamName = row => row.team;
  globalThis.getMetricKeys = () => [];
  globalThis.canonicalTeamCode = team => team;
  globalThis.makeRow = (league, awayAverage, homeAverage, totalLine) => {
    currentLeague = league;
    const game = {event_id: "1", game_id: "1", away_team: "Away", home_team: "Home",
      away_team_id: 1, home_team_id: 2, total_line: totalLine};
    const stats = [{team: "Away", team_id: 1, avg_points_for: awayAverage},
      {team: "Home", team_id: 2, avg_points_for: homeAverage}];
    return buildFuturesMetrics([game], stats, new Map([["1", {total_line: totalLine}]]))[0];
  };
`, context);

for (const league of ["NFL", "CFB", "MBB"]) {
  for (const [away, home, total, expected, display] of [
    [28, 25, 45, 8, "[+8.0]"],
    ["20.5", "22", "45", -2.5, "[-2.5]"],
    [20, 25, 45, 0, "[0.0]"],
    [0, 0, 0, 0, "[0.0]"],
    [null, 25, 45, null, "[—]"],
    [20, undefined, 45, null, "[—]"],
    [20, 25, null, null, "[—]"],
    [20, 25, "", null, "[—]"],
    [" ", 25, 45, null, "[—]"],
    [20, "bad", 45, null, "[—]"],
    [20, 25, Infinity, null, "[—]"],
  ]) {
    const row = context.makeRow(league, away, home, total);
    assert.equal(row._combined_scored_vs_over, expected, `${league} calculation`);
    assert.equal(context.getDisplayValue(row, {type: "combined-scored-vs-over"}), display,
      `${league} display`);
  }
}
