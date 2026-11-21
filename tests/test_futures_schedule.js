const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

process.env.TZ = "America/New_York";
const context = vm.createContext({console, Intl, Date});
for (const file of ["data.js", "table.js"]) {
  vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "static", file), "utf8"), context);
}
vm.runInContext(`
  globalThis.currentView = "futures";
  globalThis.narrowTableViewport = {matches: false};
  globalThis.getTeamName = row => row.team;
  globalThis.getMetricKeys = () => [];
  globalThis.canonicalTeamCode = team => team;
  globalThis.wrapTeamWords = team => team.replace(/\s+/g, "\\n");
  globalThis.headerRow = {querySelector: () => ({focus() {}})};
  renderTable = () => {};
  globalThis.makeRow = (league, away, home, start) => {
    currentLeague = league;
    return buildFuturesMetrics([{away_team: away, home_team: home,
      away_team_id: 1, home_team_id: 2, commence_time: start}], [])[0];
  };
`, context);

for (const league of ["NFL", "CFB", "MBB"]) {
  const rows = [
    context.makeRow(league, "Zulu", "Home", "2026-11-15T20:00:00Z"),
    context.makeRow(league, "Charlie", "Home", null),
    context.makeRow(league, "Beta", "Home", "2026-11-15T18:00:00Z"),
    context.makeRow(league, "Alpha", "Home", "2026-11-15T13:00:00-05:00"),
    context.makeRow(league, "Delta", "Home", "2026-11-15"),
  ];
  assert.deepEqual(Array.from(context.sortFuturesRows(rows), row => row.away_team),
    ["Alpha", "Beta", "Zulu", "Charlie", "Delta"]);
  assert.deepEqual(rows.map(row => row.away_team), ["Zulu", "Charlie", "Beta", "Alpha", "Delta"]);
  assert.match(context.getDisplayValue(rows[0], {type: "matchup"}), /11\/15 @ 3:00$/);
  assert.match(context.getDisplayValue(rows[1], {type: "matchup"}), /Time TBD/);
  assert.match(context.getDisplayValue(rows[4], {type: "matchup"}), /Time TBD/);
  const unknown = context.buildFuturesMetrics(
    [{away_team: "Away", home_team: "Home", commence_time: "2026-11-15T20:00:00Z", start_time_tbd: true}],
    []
  )[0];
  assert.match(context.getDisplayValue(unknown, {type: "matchup"}), /Time TBD/);
  context.narrowTableViewport.matches = true;
  assert.match(context.getDisplayValue(rows[0], {type: "matchup"}), /\n@\n/);
  context.narrowTableViewport.matches = false;
}
assert.equal(context.formatFuturesStart({_commence_time: "2026-01-02T05:05:00Z"}), "01/02 @ 12:05");
assert.equal(context.formatFuturesStart({_commence_time: "2026-01-02T17:25:00Z"}), "01/02 @ 12:25");
assert.equal(context.formatFuturesStart({_commence_time: "2026-01-01T04:30:00Z"}), "12/31 @ 11:30");

for (const league of ["NFL", "CFB", "MBB"]) {
  const rows = [
    {...context.makeRow(league, "Zulu", "Home", "2026-11-15T20:00:00Z"),
      _total_prediction: "OVER", _projected_total: 160},
    {...context.makeRow(league, "Charlie", "Home", null),
      _total_prediction: "UNDER", _projected_total: 130},
    {...context.makeRow(league, "Beta", "Home", "2026-11-15T18:00:00Z"),
      _total_prediction: "UNDER", _projected_total: 140},
    {...context.makeRow(league, "Alpha", "Home", "2026-11-15T18:00:00Z"),
      _total_prediction: "OVER", _projected_total: 150},
    {...context.makeRow(league, "Delta", "Home", "2026-11-15T17:00:00Z"),
      _total_prediction: null, _projected_total: null},
  ];
  context.selectMatchupSort();
  context.selectPredictionSort();
  assert.deepEqual(Array.from(context.sortFuturesRows(rows), row => row.away_team),
    ["Zulu", "Alpha", "Beta", "Charlie", "Delta"]);
  context.selectPredictionSort();
  assert.deepEqual(Array.from(context.sortFuturesRows(rows), row => row.away_team),
    ["Charlie", "Beta", "Alpha", "Zulu", "Delta"]);
  const coverRows = [
    {...rows[0], _home_cover_prediction: "COVER", _home_cover_edge: 5},
    {...rows[1], _home_cover_prediction: "NOT COVER", _home_cover_edge: -4},
    {...rows[2], _home_cover_prediction: "NOT COVER", _home_cover_edge: -2},
    {...rows[3], _home_cover_prediction: "COVER", _home_cover_edge: 2},
    {...rows[4], _home_cover_prediction: null, _home_cover_edge: null},
  ];
  context.selectPredictionColumnSort("will_home_cover");
  assert.deepEqual(Array.from(context.sortFuturesRows(coverRows), row => row.away_team),
    ["Zulu", "Alpha", "Charlie", "Beta", "Delta"]);
  context.selectPredictionColumnSort("will_home_cover");
  assert.deepEqual(Array.from(context.sortFuturesRows(coverRows), row => row.away_team),
    ["Charlie", "Beta", "Alpha", "Zulu", "Delta"]);
  context.selectMatchupSort();
  assert.deepEqual(Array.from(context.sortFuturesRows(rows), row => row.away_team),
    ["Delta", "Alpha", "Beta", "Zulu", "Charlie"]);
  context.selectFuturesSort();
  context.selectMatchupSort();
  assert.deepEqual(Array.from(context.sortFuturesRows(rows), row => row.away_team),
    ["Delta", "Alpha", "Beta", "Zulu", "Charlie"]);
}
