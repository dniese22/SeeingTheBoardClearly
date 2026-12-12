const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const context = vm.createContext({ console });
vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "static", "table.js"), "utf8"), context);
for (const league of ["NFL", "CFB", "MBB"]) {
  context.currentLeague = league;
  for (const mode of ["record", "percentage"]) {
    context.metricDisplayMode = mode;
    for (const view of ["percentages", "futures"]) {
      context.currentView = view;
      const keys = view === "futures"
        ? ["matchup", "win_pct", "over_pct", "ats_pct", "implied_vs_average",
          "combined_scored_vs_over", "scored_average_comparison"]
        : ["season", "team_name", "win_pct", "over_pct", "ats_pct",
          "avg_points_for_against", "scoring_rank_off_def", "opponents_record",
          ...(league === "NFL" ? [] : ["ap_rank", "conference"])];
      for (const key of keys) {
        const explanation = context.getColumnExplanation({key});
        assert.ok(explanation && explanation !== "Source value", `${league} ${view} ${key}`);
      }
    }
  }
}
context.currentLeague = "MBB";
context.currentView = "percentages";
context.metricDisplayMode = "record";
assert.match(context.getColumnExplanation({key: "ats_pct"}), /push/);
context.metricDisplayMode = "percentage";
assert.match(context.getColumnExplanation({key: "over_pct"}), /non-push/);
context.currentView = "futures";
assert.equal(context.getColumnExplanation({key: "combined_scored_vs_over"}), "Away avg + home avg - total");
context.currentView = "mm-winners";
assert.match(context.getColumnExplanation({key: "team_name"}), /top 50 in both offensive and defensive scoring/);
context.currentView = "percentages";
assert.equal(context.getColumnExplanation({key: "team_name"}), "Team name");

vm.runInContext(`
  globalThis.columnVisibility = new Map();
  globalThis.columnLogic = {
    hidden: true, textContent: "",
    replaceChildren() { this.textContent = ""; }
  };
  globalThis.buttons = ["win_pct", "over_pct"].map(key => ({
    dataset: {columnKey: key}, pressed: "false",
    setAttribute(name, value) { if (name === "aria-pressed") this.pressed = value; }
  }));
  globalThis.footerRow = {querySelectorAll: () => buttons};
  globalThis.columns = [
    {key: "win_pct", label: "Win", type: "percentage"},
    {key: "over_pct", label: "Over", type: "percentage"}
  ];
  globalThis.selectLogic = key => { selectedLogicKey = key; updateColumnLogic(columns); };
`, context);
context.currentView = "percentages";
context.metricDisplayMode = "record";
context.selectLogic("win_pct");
assert.equal(context.columnLogic.hidden, false);
assert.equal(context.columnLogic.textContent, "Win: Wins - losses");
assert.deepEqual(Array.from(context.buttons, button => button.pressed), ["true", "false"]);
context.selectLogic("over_pct");
assert.match(context.columnLogic.textContent, /^Over: /);
assert.deepEqual(Array.from(context.buttons, button => button.pressed), ["false", "true"]);
context.metricDisplayMode = "percentage";
context.updateColumnLogic(context.columns);
assert.match(context.columnLogic.textContent, /non-push/);
context.columnVisibility.set("over_pct", false);
context.updateColumnLogic(context.columns);
assert.equal(context.columnLogic.hidden, true);
assert.deepEqual(Array.from(context.buttons, button => button.pressed), ["false", "false"]);
