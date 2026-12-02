const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

const context = vm.createContext({ Date, console });
for (const file of ["data.js", "nfl.js"]) {
  vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "static", file), "utf8"), context);
}
vm.runInContext(`
  const game = {event_id: "99", away_team: "BUF", home_team: "LA"};
  const betting = new Map([["99", {away_moneyline_open: "+100", home_moneyline_open: "-120",
                                    away_spread_close_line: "3.5", total_line: "44"}]]);
  const supplement = new Map([["BUF@LAR", {awayMoneyline: "-110", homeMoneyline: null,
                                             awaySpread: -1.5, gameTotal: 45.5}]]);
  mergeNflBettingLines(game, betting, supplement);
  globalThis.result = betting.get("99");
  globalThis.byPair = betting.get("BUF@LAR");
`, context);
assert.equal(context.result.away_moneyline_open, "-110");
assert.equal(context.result.home_moneyline_open, "-120");
assert.equal(context.result.away_spread_close_line, -1.5);
assert.equal(context.result.total_line, 45.5);
assert.equal(context.byPair, context.result);

vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "static", "table.js"), "utf8"), context);
vm.runInContext(`
  globalThis.currentLeague = "NFL";
  globalThis.currentView = "futures";
  globalThis.getTeamName = (row) => row.team;
  globalThis.getMetricKeys = () => [];
  globalThis.makeRow = (line, totals) => buildFuturesMetrics(
    [{away_team: "BUF", home_team: "LA"}],
    [{team: "BUF", avg_points_for: 28}, {team: "LA", avg_points_for: 25}],
    new Map([["BUF@LAR", line]]),
    new Map([["BUF@LAR", totals]])
  )[0];
`, context);

const line = {total_line: 45, away_spread_close_line: -3, home_spread_close_line: 3};
const implied = context.makeRow(line, {});
assert.equal(implied.away_team_total, "24.0*");
assert.equal(implied.home_team_total, "21.0*");
assert.equal(implied.away_implied_vs_average, 4);
assert.equal(implied.home_implied_vs_average, 4);
assert.equal(context.getDisplayValue(implied, {type: "implied-vs-average"}), "BUF (24.0*) [+4.0]\nLA (21.0*) [+4.0]");
const mixed = context.makeRow(line, {awayTotal: 26.5});
assert.equal(mixed.away_team_total, "26.5");
assert.equal(mixed.home_team_total, "21.0*");
assert.equal(context.getDisplayValue(mixed, {type: "implied-vs-average"}), "BUF (26.5) [+1.5]\nLA (21.0*) [+4.0]");
const missing = context.makeRow({total_line: 45, home_spread_close_line: 3}, {});
assert.equal(missing.away_team_total, null);
assert.equal(missing.home_team_total, "21.0*");
assert.equal(context.getDisplayValue(missing, {type: "implied-vs-average"}), "BUF (—) [—]\nLA (21.0*) [+4.0]");
const actual = context.makeRow({}, {awayTotal: 0, homeTotal: 23.5});
assert.equal(actual.away_team_total, "0.0");
assert.equal(actual.home_team_total, "23.5");
assert.equal(actual.away_implied_vs_average, 28);
assert.equal(context.getDisplayValue(actual, {type: "implied-vs-average"}), "BUF (0.0) [+28.0]\nLA (23.5) [+1.5]");
for (const league of ["NFL", "CFB", "MBB"]) {
  context.currentLeague = league;
  assert.equal(context.getDisplayValue({
    away_team: "Away", home_team: "Home", away_team_total: "10.0*",
    home_team_total: "12.0", away_implied_vs_average: null, home_implied_vs_average: -2,
  }, {type: "implied-vs-average"}), "Away (10.0*) [—]\nHome (12.0) [-2.0]", league);
}
context.columnVisibility = new Map();
const columns = [
  {key: "matchup", type: "matchup"},
  {key: "win_pct"},
  {key: "implied_vs_average"},
  {key: "ats_pct"},
];
assert.deepEqual(Array.from(context.getMatchupColumnWidths(columns, [180, 112, 220, 130])),
  [180, 180, 270, 180]);
context.columnVisibility.set("win_pct", false);
assert.deepEqual(Array.from(context.getMatchupColumnWidths(columns, [180, 112, 220, 130])),
  [180, 270, 180]);
context.columnVisibility.set("implied_vs_average", false);
assert.deepEqual(Array.from(context.getMatchupColumnWidths(columns, [180, 112, 220, 130])),
  [180, 130]);

async function checkProviderBoundary() {
  const mockedDate = class extends Date {
    static now() { return this.clock; }
  };
  mockedDate.clock = Date.UTC(2026, 10, 30, 23, 59);
  const scope = vm.createContext({ Date: mockedDate, console });
  vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "static", "data.js"), "utf8"), scope);
  vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "static", "nfl.js"), "utf8"), scope);
  vm.runInContext(`
    fetchJSON = async () => ({source: "The Odds API", bookmaker: "DraftKings",
      teamTotals: [{awayTeam: "BUF", homeTeam: "LA", awayTotal: 24.5, awayMoneyline: "-110"}]});
  `, scope);
  let totals = await vm.runInContext("fetchNflTeamTotals()", scope);
  assert.equal(totals.get("BUF@LAR").awayMoneyline, "-110");
  mockedDate.clock = Date.UTC(2026, 11, 1);
  totals = await vm.runInContext("fetchNflTeamTotals()", scope);
  assert.equal(totals.get("BUF@LAR").awayMoneyline, null);
  assert.equal(totals.get("BUF@LAR").awayTotal, 24.5);
}

checkProviderBoundary().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
