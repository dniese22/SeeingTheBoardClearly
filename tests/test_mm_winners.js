const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const context = vm.createContext({console});
for (const file of ["data.js", "mbb.js"]) {
  vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "static", file), "utf8"), context);
}

const teams = Array.from({length: 55}, (_, i) => ({
  season: 2027, team_name: `Team ${i}`, avg_points_for: 100 - i, avg_points_against: i,
}));
teams[50].avg_points_for = teams[49].avg_points_for;
teams[50].avg_points_against = teams[49].avg_points_against;
teams.push({season: 2027, team_name: "No games", avg_points_for: null, avg_points_against: null});
const candidates = context.marchMadnessCandidates(teams);
assert.equal(candidates.length, 51);
assert.equal(candidates.find((row) => row.team_name === "Team 50").scoring_off_rank, 50);
assert.equal(candidates.find((row) => row.team_name === "Team 50").scoring_def_rank, 50);
assert.equal(candidates.some((row) => row.team_name === "Team 51"), false);
assert.equal(candidates.some((row) => row.team_name === "No games"), false);
assert.equal(teams[0].scoring_off_rank, undefined);

const split = [
  {season: 2027, team_name: "Offense only", avg_points_for: 100, avg_points_against: 100},
  {season: 2027, team_name: "Defense only", avg_points_for: 1, avg_points_against: 1},
  ...Array.from({length: 50}, (_, i) => ({
    season: 2027, team_name: `Balanced ${i}`, avg_points_for: 90 - i, avg_points_against: 10 + i,
  })),
];
const names = Array.from(context.marchMadnessCandidates(split), (row) => row.team_name);
assert.equal(names.includes("Offense only"), false);
assert.equal(names.includes("Defense only"), false);
assert.equal(names.includes("Balanced 0"), true);
