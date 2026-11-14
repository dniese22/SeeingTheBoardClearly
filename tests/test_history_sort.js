const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const context = vm.createContext({ console });
vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "static", "table.js"), "utf8"), context);
vm.runInContext(`
  globalThis.currentView = "percentages";
  globalThis.currentLeague = "NFL";
  globalThis.teamLocation = "overall";
  globalThis.getTeamName = row => row.team;
  globalThis.runSort = (key, rank, rows, direction = key === "team_name" || key === "scoring_rank_off_def" ? "ascending" : "descending") => {
    historySort = { key, rank, direction };
    return sortHistoryRows(rows).map(row => row.team);
  };
  globalThis.headerRow = { querySelector: () => ({ focus() {} }) };
  renderTable = () => {};
  globalThis.resetSort = () => { historySort = { key: "team_name", rank: "offense", direction: "ascending" }; };
  globalThis.clickSort = key => {
    selectHistorySort(key);
    return { ...historySort };
  };
`, context);

const rows = [
  {team: "Zulu", win_pct: 0.9, over_pct: 0.2, ats_pct: 0.3, avg_points_for: 30,
   avg_points_against: 20, scoring_off_rank: 1, scoring_def_rank: 3, opponent_wins: 7, opponent_losses: 0,
   home_win_pct: 0.1, away_win_pct: 0.6, home_scoring_off_rank: 3, home_scoring_def_rank: 1},
  {team: "Alpha", win_pct: 0.5, over_pct: 0.8, ats_pct: 0.9, avg_points_for: 20,
   avg_points_against: 10, scoring_off_rank: 3, scoring_def_rank: 1, opponent_wins: 4, opponent_losses: 2,
   home_win_pct: 0.9, away_win_pct: 0.3, home_scoring_off_rank: 1, home_scoring_def_rank: 3},
  {team: "Missing", win_pct: null, over_pct: "", ats_pct: null, avg_points_for: 0,
   avg_points_against: 0, scoring_off_rank: null, scoring_def_rank: null, opponent_wins: 0, opponent_losses: 0},
];
const check = (key, rank, expected) =>
  assert.deepEqual(Array.from(context.runSort(key, rank, rows)), expected);
for (const league of ["NFL", "CFB", "MBB"]) {
  context.currentLeague = league;
  context.teamLocation = "overall";
  for (const mode of ["record", "percentage"]) {
    context.metricDisplayMode = mode;
    check("team_name", "offense", ["Alpha", "Missing", "Zulu"]);
    check("win_pct", "offense", ["Zulu", "Alpha", "Missing"]);
    check("over_pct", "offense", ["Alpha", "Zulu", "Missing"]);
    check("ats_pct", "offense", ["Alpha", "Zulu", "Missing"]);
    check("avg_points_for_against", "offense", ["Alpha", "Zulu", "Missing"]);
    check("scoring_rank_off_def", "offense", ["Zulu", "Alpha", "Missing"]);
    check("scoring_rank_off_def", "defense", ["Alpha", "Zulu", "Missing"]);
    check("opponents_record", "offense", ["Zulu", "Alpha", "Missing"]);
  }
  context.teamLocation = "home";
  check("win_pct", "offense", ["Alpha", "Zulu", "Missing"]);
  check("scoring_rank_off_def", "offense", ["Alpha", "Zulu", "Missing"]);
  check("scoring_rank_off_def", "defense", ["Zulu", "Alpha", "Missing"]);
  context.teamLocation = "away";
  check("win_pct", "offense", ["Zulu", "Alpha", "Missing"]);
}
assert.deepEqual(rows.map(row => row.team), ["Zulu", "Alpha", "Missing"]);

context.teamLocation = "overall";
const edgeCases = [
  {team: "Zulu", avg_points_for: 1, avg_points_against: 0},
  {team: "Alpha", avg_points_for: 2, avg_points_against: 0},
  {team: "Equal B", avg_points_for: 4, avg_points_against: 2},
  {team: "Equal A", avg_points_for: 2, avg_points_against: 1},
  {team: "No Data", avg_points_for: "", avg_points_against: 1},
  {team: "Undefined", avg_points_for: 0, avg_points_against: 0},
];
assert.deepEqual(
  Array.from(context.runSort("avg_points_for_against", "offense", edgeCases)),
  ["Alpha", "Zulu", "Equal A", "Equal B", "No Data", "Undefined"]
);
assert.deepEqual(
  Array.from(context.runSort("avg_points_for_against", "offense", edgeCases, "ascending")),
  ["Equal A", "Equal B", "Alpha", "Zulu", "No Data", "Undefined"]
);

for (const league of ["NFL", "CFB", "MBB"]) {
  context.currentLeague = league;
  for (const [key, descending, ascending] of [
    ["team_name", ["Zulu", "Missing", "Alpha"], ["Alpha", "Missing", "Zulu"]],
    ["win_pct", ["Zulu", "Alpha", "Missing"], ["Alpha", "Zulu", "Missing"]],
    ["over_pct", ["Alpha", "Zulu", "Missing"], ["Zulu", "Alpha", "Missing"]],
    ["ats_pct", ["Alpha", "Zulu", "Missing"], ["Zulu", "Alpha", "Missing"]],
    ["avg_points_for_against", ["Alpha", "Zulu", "Missing"], ["Zulu", "Alpha", "Missing"]],
    ["opponents_record", ["Zulu", "Alpha", "Missing"], ["Alpha", "Zulu", "Missing"]],
  ]) {
    context.resetSort();
    const first = context.clickSort(key);
    assert.equal(first.direction, "descending", `${league} ${key} first click`);
    assert.deepEqual(Array.from(context.sortHistoryRows(rows).map(row => row.team)), descending);
    const second = context.clickSort(key);
    assert.equal(second.direction, "ascending", `${league} ${key} second click`);
    assert.deepEqual(Array.from(context.sortHistoryRows(rows).map(row => row.team)), ascending);
    assert.equal(context.clickSort(key).direction, "descending", `${league} ${key} third click`);
  }
  context.resetSort();
  let state = context.clickSort("scoring_rank_off_def");
  assert.equal(state.rank, "offense");
  assert.equal(state.direction, "ascending");
  state = context.clickSort("scoring_rank_off_def");
  assert.equal(state.rank, "defense");
  assert.equal(state.direction, "ascending");
  state = context.clickSort("scoring_rank_off_def");
  assert.equal(state.rank, "offense");
  context.clickSort("win_pct");
  state = context.clickSort("scoring_rank_off_def");
  assert.equal(state.rank, "offense");
  assert.equal(state.direction, "ascending");
}

const apRows = [
  {team: "Zulu", ap_rank: 25},
  {team: "Alpha", ap_rank: 1},
  {team: "Beta", ap_rank: "2"},
  {team: "Unranked", ap_rank: null},
  {team: "Invalid", ap_rank: 0},
  {team: "Outside Poll", ap_rank: 26},
  {team: "Fractional", ap_rank: 1.5},
];
for (const league of ["CFB", "MBB"]) {
  context.currentLeague = league;
  for (const location of ["overall", "home", "away"]) {
    context.teamLocation = location;
    context.resetSort();
    assert.equal(context.clickSort("ap_rank").direction, "ascending");
    assert.deepEqual(Array.from(context.sortHistoryRows(apRows).map(row => row.team)),
      ["Alpha", "Beta", "Zulu", "Fractional", "Invalid", "Outside Poll", "Unranked"]);
    assert.equal(context.clickSort("ap_rank").direction, "descending");
    assert.deepEqual(Array.from(context.sortHistoryRows(apRows).map(row => row.team)),
      ["Zulu", "Beta", "Alpha", "Fractional", "Invalid", "Outside Poll", "Unranked"]);
    assert.equal(context.clickSort("ap_rank").direction, "ascending");
  }
}
