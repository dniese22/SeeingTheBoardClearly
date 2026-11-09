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
