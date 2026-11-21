const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const context = vm.createContext({console, Date, Intl});
vm.runInContext(
  fs.readFileSync(path.join(__dirname, "..", "static", "data.js"), "utf8"),
  context
);

const data = {
  source: "TeamRankings",
  seasons: {
    2019: {
      win: [{
        team: "Duke",
        "Win-Loss Record": "25-6-0",
        "Win %": 0.8065,
        MOV: 14.5,
      }],
      ats: [{
        team: "Duke",
        "ATS Record": "18-12-1",
        "Cover %": 0.6,
        "ATS +/-": 1.2,
      }],
      over_under: [{
        team: "Duke",
        "Over Record": "16-14-1",
        "Over %": 0.5333,
        "Under %": 0.4667,
        "Total +/-": 2.4,
      }],
    },
  },
};

const rows = context.buildTeamRankingsMbbRows(data, 2020);
assert.deepEqual({...rows[0]}, {
  season: 2020,
  team_name: "Duke",
  source: "TeamRankings",
  games: 31,
  win_wins: 25,
  win_losses: 6,
  win_pushes: 0,
  win_pct: 0.8065,
  ats_wins: 18,
  ats_losses: 12,
  ats_pushes: 1,
  ats_pct: 0.6,
  ats_line_diff: 1.2,
  over_wins: 16,
  over_losses: 14,
  over_pushes: 1,
  over_pct: 0.5333,
  over_line_diff: 2.4,
  under_wins: 14,
  under_losses: 16,
  under_pushes: 1,
  under_pct: 0.4667,
  point_diff: 14.5,
});
assert.match(context.predictionCoverageNote([
  {_total_prediction: "OVER", _home_cover_prediction: null},
  {_total_prediction: null, _home_cover_prediction: "COVER"},
]), /Over\/Under 1\/2; Home Cover 1\/2/);
assert.throws(
  () => context.buildTeamRankingsMbbRows(data, 2021),
  /unavailable for 2021/
);
