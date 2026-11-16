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
  globalThis.headerRow = {querySelector: () => ({focus() {}})};
  renderTable = () => {};
  globalThis.resetFuturesSort = () => { futuresSortDirection = null; futuresSortKey = null; };
  globalThis.clickFuturesSort = key => selectFuturesSort(key);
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

for (const league of ["NFL", "CFB", "MBB"]) {
  context.currentLeague = league;
  const rows = [
    {matchup: "D @ H", over_pct: null, away_point_diff: null, home_point_diff: 8,
      _combined_scored_vs_over: null, _scored_average_difference: null},
    {matchup: "C @ H", over_pct: 0.4, away_point_diff: -5, home_point_diff: -2,
      _combined_scored_vs_over: -9, _scored_average_difference: -8},
    {matchup: "A @ H", over_pct: 0.8, away_point_diff: 6, home_point_diff: 3,
      _combined_scored_vs_over: 7, _scored_average_difference: 2},
    {matchup: "B @ H", over_pct: 0.6, away_point_diff: 0, home_point_diff: 0,
      _combined_scored_vs_over: 0, _scored_average_difference: 0},
  ];
  for (const [key, descending, ascending] of [
    ["over_pct", ["A @ H", "B @ H", "C @ H", "D @ H"], ["C @ H", "B @ H", "A @ H", "D @ H"]],
    ["ats_pct", ["A @ H", "B @ H", "C @ H", "D @ H"], ["C @ H", "B @ H", "A @ H", "D @ H"]],
    ["combined_scored_vs_over", ["A @ H", "B @ H", "C @ H", "D @ H"], ["C @ H", "B @ H", "A @ H", "D @ H"]],
    ["scored_average_comparison", ["C @ H", "A @ H", "B @ H", "D @ H"], ["B @ H", "A @ H", "C @ H", "D @ H"]],
  ]) {
    context.clickFuturesSort(key);
    assert.deepEqual(Array.from(context.sortFuturesRows(rows), row => row.matchup), descending, `${league} ${key} descending`);
    context.clickFuturesSort(key);
    assert.deepEqual(Array.from(context.sortFuturesRows(rows), row => row.matchup), ascending, `${league} ${key} ascending`);
  }
  context.selectMatchupSort();
  assert.deepEqual(Array.from(context.sortFuturesRows(rows), row => row.matchup),
    ["A @ H", "B @ H", "C @ H", "D @ H"]);
}

for (const league of ["NFL", "CFB", "MBB"]) {
  for (const [away, home, difference, display] of [
    [28, 25, 3, "Away [+3.0]"],
    [20, 25, -5, "Home [+5.0]"],
    [22, 22, 0, "TIE [0.0]"],
    [0, 0, 0, "TIE [0.0]"],
    [null, 25, null, "—"],
    [20, "", null, "—"],
    [20, "bad", null, "—"],
  ]) {
    const row = context.makeRow(league, away, home, null);
    assert.equal(row._scored_average_difference, difference, `${league} comparison`);
    assert.equal(context.getDisplayValue(row, {type: "scored-average-comparison"}), display);
  }
  const rows = [
    context.makeRow(league, null, 2, null),
    context.makeRow(league, 20, 22, null),
    context.makeRow(league, 40, 20, null),
    context.makeRow(league, 5, 5, null),
    context.makeRow(league, 22, 20, null),
  ];
  context.resetFuturesSort();
  assert.notEqual(context.sortFuturesRows(rows), rows);
  context.clickFuturesSort();
  assert.deepEqual(Array.from(context.sortFuturesRows(rows), row => row._scored_average_difference),
    [20, -2, 2, 0, null]);
  context.clickFuturesSort();
  assert.deepEqual(Array.from(context.sortFuturesRows(rows), row => row._scored_average_difference),
    [0, -2, 2, 20, null]);
  assert.deepEqual(rows.map(row => row._scored_average_difference), [null, -2, 20, 0, 2]);
}

const ties = [
  {matchup: "Z @ H", _scored_average_difference: 2},
  {matchup: "A @ H", _scored_average_difference: -2},
  {matchup: "Y @ H", _scored_average_difference: ""},
  {matchup: "B @ H", _scored_average_difference: null},
];
context.resetFuturesSort();
context.clickFuturesSort();
assert.deepEqual(Array.from(context.sortFuturesRows(ties), row => row.matchup),
  ["Z @ H", "A @ H", "Y @ H", "B @ H"]);
