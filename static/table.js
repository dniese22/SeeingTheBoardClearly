// ------------------------------
// Column visibility controls
// ------------------------------

function styleColumnControls() {
  if (!columnToggles) {
    return;
  }
  Object.assign(columnToggles.style, {
    display: "flex",
    flexWrap: "wrap",
    alignItems: "center",
    gap: "8px",
    marginTop: "10px",
  });
  if (showAllColumnsButton) {
    Object.assign(showAllColumnsButton.style, {
      cursor: "pointer",
      padding: "6px 10px",
      borderRadius: "8px",
      border: "1px solid rgba(255,255,255,0.2)",
      background: "rgba(255,255,255,0.08)",
      color: "inherit",
      fontSize: "12px",
      fontWeight: "600",
    });
  }
}

function renderColumnToggles(columns) {
  if (!columnToggles) {
    return;
  }
  columnToggles.replaceChildren();
  columns.forEach((column) => {
    // Keep the identifying column visible and non-toggleable.
    if (
      column.type === "team" ||
      column.type === "matchup" ||
      column.key === "team_name"
    ) {
      return;
    }

    // Excluded fields are never offered as toggles.
    const derivedDisplayColumn = column.type === "implied-vs-average";
    if (isExcludedMetricKey(column.key) && !derivedDisplayColumn) {
      return;
    }

    // New columns default to visible.
    if (!columnVisibility.has(column.key)) {
      columnVisibility.set(column.key, true);
    }
    const label = document.createElement("label");
    const checkbox = document.createElement("input");
    const text = document.createElement("span");
    checkbox.type = "checkbox";
    checkbox.checked = columnVisibility.get(column.key);
    checkbox.dataset.columnKey = column.key;
    text.textContent = getColumnToggleLabel(column);
    Object.assign(label.style, {
      display: "inline-flex",
      alignItems: "center",
      gap: "6px",
      padding: "6px 9px",
      borderRadius: "8px",
      border: "1px solid rgba(255,255,255,0.16)",
      background: "rgba(255,255,255,0.04)",
      cursor: "pointer",
      fontSize: "12px",
      userSelect: "none",
    });
    checkbox.style.cursor = "pointer";
    checkbox.addEventListener("change", () => {
      columnVisibility.set(column.key, checkbox.checked);
      applyColumnVisibility();
    });
    label.appendChild(checkbox);
    label.appendChild(text);
    columnToggles.appendChild(label);
  });
  styleColumnControls();
}

function getColumnToggleLabel(column) {
  if (column.key === "implied_vs_average") {
    return "Avg vs. Team Total (*)";
  }
  const compactLabels = {
    avg_points_for_against: "Avg Points F/A",
  };
  return compactLabels[column.key] ?? column.label;
}

function applyColumnVisibility() {
  const columns = getTableColumns();
  columns.forEach((column, index) => {

    // Team always remains visible.
    const visible =
      column.type === "team" ||
      column.type === "matchup" ||
      columnVisibility.get(column.key) !== false;
    const header = headerRow.children[index];
    if (header) {
      header.hidden = !visible;
    }
    const footer = footerRow.children[index];
    if (footer) {
      footer.hidden = !visible;
    }
    Array.from(tbody.querySelectorAll("tr")).forEach((row) => {
      const cell = row.children[index];
      if (cell) {
        cell.hidden = !visible;
      }
    });
  });
  updateColumnLogic(columns);
}

function showAllColumns() {
  getTableColumns().forEach((column) => {
    columnVisibility.set(column.key, true);
  });
  renderTable();
}

function handleMetricDisplayModeChange(mode) {
  if (metricDisplayMode === mode) {
    return;
  }
  metricDisplayMode = mode;
  updateViewUI();
  renderTable();
}

// ------------------------------
// Table rendering
// ------------------------------

function setCellContent(cell, text) {
  let content = cell.querySelector(".cell-content");
  if (!content) {
    content = document.createElement("span");
    content.className = "cell-content";
    cell.replaceChildren(content);
  }
  content.textContent = text;
}

function createCell(text, className = "") {
  const cell = document.createElement("td");
  if (className) {
    cell.className = className;
  }
  setCellContent(cell, text);
  return cell;
}

function getPredictionCellClass(value) {
  if (value?.startsWith("OVER") || value?.startsWith("COVER")) return "prediction-over";
  if (value?.startsWith("UNDER") || value?.startsWith("NOT COVER")) return "prediction-under";
  return "";
}

function formatPredictionRecord(record) {
  return `If Followed: ${record ? `${record.wins}-${record.losses}-${record.pushes}` : "—"}`;
}

function predictionRecordForColumn(key) {
  if (key === "will_go_over") return predictionRecord;
  if (key === "home_away_over") return venueTotalPredictionRecord;
  return coverPredictionRecord;
}

let selectedLogicKey = null;

function clearColumnLogic() {
  selectedLogicKey = null;
  columnLogic.hidden = true;
  columnLogic.replaceChildren();
  footerRow.querySelectorAll("button").forEach((button) => {
    button.setAttribute("aria-pressed", "false");
  });
}

function updateColumnLogic(columns) {
  const selected = columns.find((column) =>
    column.key === selectedLogicKey &&
    (column.type === "team" || column.type === "matchup" ||
      columnVisibility.get(column.key) !== false)
  );
  if (!selected) {
    clearColumnLogic();
    return;
  }
  footerRow.querySelectorAll("button").forEach((button) => {
    button.setAttribute("aria-pressed", String(button.dataset.columnKey === selected.key));
  });
  columnLogic.textContent = `${selected.label}: ${getColumnExplanation(selected)}`;
  columnLogic.hidden = false;
}

function getColumnExplanation(column) {
  const history = currentView === "percentages";
  const record = metricDisplayMode === "record";
  switch (column.key) {
    case "season": return "Season year";
    case "team_name": return currentView === "mm-winners"
      ? "Teams ranked in the top 50 in both offensive and defensive scoring among available Division I teams. Rankings use full-season overall averages: points scored highest first and points allowed lowest first. Tied teams share a rank."
      : "Team name";
    case "matchup": return "Away @ home; local start time";
    case "result": return "Final score; ✓ marks the team with the higher score";
    case "over_result": return "OVER, UNDER or PUSH versus the betting total (in parentheses); the combined score and its difference from the total are below";
    case "cover_result": return "Team that covered the spread, with its spread in parentheses and the points it covered by below; PUSH if the spread landed exactly";
    case "will_go_over": return "Projected total = expected home points + expected away points; each expected score averages that team's points scored and its opponent's points allowed. OVER if above the game total, otherwise UNDER. The betting total appears in parentheses; the projected total appears below the pick. † marks an estimated line. If Followed: league-wide picks, W-L-P; missing inputs excluded. Prior games must start at least 24h earlier.";
    case "home_away_over": return "OVER when both the home team's home Over percentage and the away team's away Over percentage exceed 50%; otherwise UNDER. Missing venue records show a dash. If Followed: league-wide picks, W-L-P; prior games must start at least 24h earlier.";
    case "will_home_cover": return "Expected home and away points each average that team's points scored and its opponent's points allowed. Cover edge = projected home margin + home spread. It is measured in points: a positive edge favors the home team covering; a negative edge favors them not covering. For example, a projected home win by 6 with a home spread of -4 gives an edge of +2.0, a projected cover by 2 points. COVER if positive; otherwise NOT COVER. The home spread appears in parentheses; the edge appears below the pick. † marks an estimated spread. If Followed: league-wide picks, W-L-P; missing inputs excluded. Prior games must start at least 24h earlier.";
    case "win_pct":
      return history
        ? (record ? "Wins - losses" : "Wins / games")
        : "Best win %; line; W - L";
    case "over_pct":
      if (!history) {
        return record
          ? "Each over record; line; [avg margin]"
          : "Avg over %; line; [avg margin]";
      }
      return `${record ? (currentLeague === "MBB" ? "Over - under - push" : "Over - under")
        : (currentLeague === "MBB" ? "Overs / non-push games" : "Overs / games")}; [avg points - line]`;
    case "ats_pct":
      if (!history) return "Best avg score margin; spread";
      return `${record ? (currentLeague === "MBB" ? "Cover - miss - push" : "Covers - misses")
        : "Covers / non-push games"}; ${currentLeague === "MBB"
        ? "[avg ATS margin]" : "[avg score margin]"}`;
    case "avg_points_for_against": return "Avg scored; avg allowed";
    case "scoring_rank_off_def": return "Rank: scored high; allowed low";
    case "ap_rank": return "AP poll rank";
    case "conference": return "Team conference";
    case "opponents_record": return record ? "Sum of opp W - L" : "Opp wins / opp games";
    case "group_record": return `${currentLeague === "NFL"
      ? "Team's record against teams in its division"
      : "Team's record against teams in its conference"}; ${record ? "W - L" : "wins / games"}`;
    case "implied_vs_average": return "Team total in parentheses; * marks an implied total, calculated as (game total - team spread) / 2. Brackets show average points scored - team total.";
    case "combined_scored_vs_over": return "Away avg + home avg - total";
    case "scored_average_comparison": return "Higher avg scored; difference";
    default: return "Source value";
  }
}

function formatFuturesTeamName(team) {
  if (currentLeague !== "MBB" || currentView === "percentages") {
    return team;
  }
  const words = String(team ?? "—").trim().split(/\s+/);
  return words[words.length - 1] || "—";
}

function formatFuturesWinRecord(row, side) {
  return `[${formatRecord(row[`win_${side}_wins`], row[`win_${side}_losses`])}]`;
}

function futuresStartTimestamp(row) {
  const value = row._commence_time;
  if (typeof value !== "string" ||
      !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})$/i.test(value)) {
    return null;
  }
  const time = Date.parse(value);
  return Number.isFinite(time) ? time : null;
}

function formatFuturesStart(row) {
  const timestamp = futuresStartTimestamp(row);
  if (timestamp === null) return "Time TBD";
  const date = new Date(timestamp);
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  const hour = date.getHours() % 12 || 12;
  const minute = String(date.getMinutes()).padStart(2, "0");
  return `${month}/${day} @ ${hour}:${minute}`;
}

function getDisplayValue(row, column) {
  if (column.type === "season") {
    return row.season === null || row.season === undefined
      ? "—"
      : formatSeasonLabel(row.season);
  }
  if (column.type === "matchup") {
    let matchup;
    if (currentLeague === "MBB") {
      const away = String(row.away_team ?? "—");
      const home = String(row.home_team ?? "—");
      matchup = narrowTableViewport.matches
        ? `${wrapTeamWords(away)}\n@\n${wrapTeamWords(home)}`
        : `${away}\n@\n${home}`;
    } else {
      matchup = String(row.matchup ?? "—");
      if (narrowTableViewport.matches) {
        matchup = matchup.replace(" @ ", "\n@\n");
      }
    }
    return `${matchup}\n${formatFuturesStart(row)}`;
  }
  if (column.type === "game-result") return formatResultsScore(row);
  if (column.type === "over-result") return formatResultsOver(row);
  if (column.type === "cover-result") return formatResultsCover(row);
  if (column.type === "over-prediction") {
    const pick = row._total_prediction == null ? "—" :
      `${row._total_prediction}${row._total_line_source === "TeamRankings" ? "†" : ""}`;
    const line = Number.isFinite(row._prediction_total_line)
      ? ` (${Number(row._prediction_total_line)})` : "";
    const prediction = `${pick}${line}`;
    const projectedTotal = Number.isFinite(row._projected_total)
      ? row._projected_total.toFixed(1) : null;
    return projectedTotal === null ? prediction : `${prediction}\nTotal: ${projectedTotal}`;
  }
  if (column.type === "venue-over-prediction") return row._venue_total_prediction ?? "—";
  if (column.type === "cover-prediction") {
    const pick = row._home_cover_prediction == null ? "—" :
      `${row._home_cover_prediction}${row._home_spread_source === "TeamRankings" ? "†" : ""}`;
    const line = Number.isFinite(row._prediction_home_spread)
      ? ` (${Number(row._prediction_home_spread)})` : "";
    const prediction = `${pick}${line}`;
    const edge = row._home_cover_edge;
    const coverEdge = Number.isFinite(edge)
      ? `${edge > 0 ? "+" : ""}${edge.toFixed(1)}` : null;
    return coverEdge === null ? prediction : `${prediction}\nEdge: ${coverEdge}`;
  }
  if (column.type === "combined-scored-vs-over") {
    return formatAverageDifference(row._combined_scored_vs_over);
  }
  if (column.type === "scored-average-comparison") {
    const difference = row._scored_average_difference;
    if (difference === null || difference === undefined || !Number.isFinite(difference)) {
      return "—";
    }
    const team = difference === 0 ? "TIE" : formatFuturesTeamName(
      difference > 0 ? row.away_team : row.home_team
    );
    return `${team} ${formatAverageDifference(Math.abs(difference))}`;
  }
  if (column.type === "implied-vs-average") {
    return `${formatFuturesTeamName(row.away_team)} (${row.away_team_total ?? "—"}) ${formatAverageDifference(
      row.away_implied_vs_average
    )}\n${formatFuturesTeamName(row.home_team)} (${row.home_team_total ?? "—"}) ${formatAverageDifference(
      row.home_implied_vs_average
    )}`;
  }
  if (column.type === "team-pick") {
    const team = row[column.teamKey];
    if (
      currentView === "futures" &&
      column.teamKey === "winning_team" &&
      row.winning_team_tie
    ) {
      return `${formatFuturesTeamName(row.away_team)} (${row.away_moneyline ?? "—"}) ${formatFuturesWinRecord(row, "away")} | ${formatFuturesTeamName(row.home_team)} (${row.home_moneyline ?? "—"}) ${formatFuturesWinRecord(row, "home")}`;
    }
    if (
      currentView === "futures" &&
      column.teamKey === "covering_team" &&
      row.covering_team_tie
    ) {
      const spreadValue =
        row.away_spread !== null &&
        row.away_spread !== undefined &&
        row.away_spread !== "" &&
        Number.isFinite(Number(row.away_spread))
          ? row.away_spread
          : row.home_spread;
      const spread = Number(spreadValue);
      const absoluteSpread =
        spreadValue !== null &&
        spreadValue !== undefined &&
        spreadValue !== "" &&
        Number.isFinite(spread)
          ? String(Math.abs(spread))
          : "—";
      return `TIE (${absoluteSpread}) ${formatAverageDifference(
        row.away_point_diff
      )}`;
    }
    if (!team) {
      return "—";
    }
    if (currentView !== "futures") {
      return String(team);
    }
    const isAwayTeam = team === row.matchup.split(" @ ")[0];
    let line =
      column.teamKey === "winning_team"
        ? isAwayTeam
          ? row.away_moneyline
          : row.home_moneyline
        : isAwayTeam
          ? row.away_spread
          : row.home_spread;
    if (currentLeague === "MBB" && column.teamKey === "covering_team" &&
        line !== null && line !== undefined && line !== "" && Number(line) > 0) {
      line = `+${Number(line)}`;
    }
    const pointDiff =
      isAwayTeam ? row.away_point_diff : row.home_point_diff;
    const pointDiffDisplay =
      column.key === "ats_pct"
        ? ` ${formatAverageDifference(pointDiff)}`
        : "";
    const recordDisplay = column.teamKey === "winning_team"
      ? ` ${formatFuturesWinRecord(row, isAwayTeam ? "away" : "home")}`
      : "";
    return `${formatFuturesTeamName(team)} (${line ?? "—"})${pointDiffDisplay}${recordDisplay}`;
  }
  if (column.type === "team") {
    const teamName = getTeamName(row);
    if (currentLeague === "MBB" && currentView !== "futures") {
      return wrapTeamWords(teamName);
    }
    if (currentLeague === "CFB" && currentView !== "futures") {
      const words = teamName.trim().split(/\s+/);
      if (words.length === 2) {
        return words.join("\n");
      }
    }
    return teamName;
  }
  if (column.type === "conference" && currentLeague === "MBB") {
    return formatMbbConference(row.conference);
  }
  if (column.key === "avg_points_for_against") {
    const pointsFor = getMetricValue(row, "avg_points_for");
    const pointsAgainst = getMetricValue(row, "avg_points_against");
    if (
      pointsFor === null ||
      pointsFor === undefined ||
      pointsAgainst === null ||
      pointsAgainst === undefined ||
      !Number.isFinite(Number(pointsFor)) ||
      !Number.isFinite(Number(pointsAgainst))
    ) {
      return "—";
    }
    return `For: ${Number(pointsFor).toFixed(1)}\nAgainst: ${Number(pointsAgainst).toFixed(1)}`;
  }
  if (column.key === "scoring_rank_off_def") {
    const offense = getMetricValue(row, "scoring_off_rank");
    const defense = getMetricValue(row, "scoring_def_rank");
    return `Off: ${offense ?? "—"}\nDef: ${defense ?? "—"}`;
  }
  if (column.key === "opponents_record") {
    return formatRecordOrPct(row.opponent_wins, row.opponent_losses);
  }
  if (column.key === "group_record") {
    return formatRecordOrPct(row.group_wins, row.group_losses);
  }
  const value = getMetricValue(row, column.key);
  if (
    currentLeague === "MBB" &&
    ["avg_points_for", "avg_points_against"].includes(column.key)
  ) {
    return value === null || value === undefined || !Number.isFinite(Number(value))
      ? "—"
      : Number(value).toFixed(1);
  }
  if (column.type === "percentage") {
    const displayValue = metricDisplayMode === "record"
      ? formatMetricRecord(row, column.key)
      : formatPct(value);
    if (currentView === "futures" && column.key === "over_pct") {
      if (metricDisplayMode === "record") {
        return `${displayValue}\n(${row.total_line ?? "—"})\u00a0${formatAverageDifference(row.over_line_diff)}`;
      }
      return `${displayValue} (${row.total_line ?? "—"}) ${formatAverageDifference(row.over_line_diff)}`;
    }
    if (column.key === "over_pct") {
      return `${displayValue} ${formatAverageDifference(
        getMetricValue(row, "over_line_diff")
      )}`;
    }
    if (column.key === "ats_pct") {
      return `${displayValue} ${formatAverageDifference(
        getMetricValue(row, currentLeague === "MBB" ? "ats_line_diff" : "point_diff")
      )}`;
    }
    return displayValue;
  }
  if (value === null || value === undefined || value === "") {
    return "—";
  }
  return String(value);
}

function formatMetricRecord(row, key) {
  const metric = key.replace(/_pct$/, "");
  if (currentView === "futures" && metric === "over") {
    const awayRecord = currentLeague === "MBB"
      ? formatMbbRecord({over_wins: row.over_away_wins, over_losses: row.over_away_losses,
          over_pushes: row.over_away_pushes}, "over")
      : formatRecord(row.over_away_wins, row.over_away_losses);
    const homeRecord = currentLeague === "MBB"
      ? formatMbbRecord({over_wins: row.over_home_wins, over_losses: row.over_home_losses,
          over_pushes: row.over_home_pushes}, "over")
      : formatRecord(row.over_home_wins, row.over_home_losses);
    return `${formatFuturesTeamName(row.away_team)} ${awayRecord} | ${formatFuturesTeamName(row.home_team)} ${homeRecord}`;
  }
  const prefix = teamLocation === "overall" ? "" : `${teamLocation}_`;
  if (currentLeague === "MBB") {
    return formatMbbRecord(row, metric, prefix);
  }
  return formatRecord(
    row[`${prefix}${metric}_wins`],
    row[`${prefix}${metric}_losses`]
  );
}

function formatRecordOrPct(wins, losses) {
  if (metricDisplayMode === "record") return formatRecord(wins, losses);
  const w = historySortNumber(wins);
  const l = historySortNumber(losses);
  return w === null || l === null || w + l === 0 ? "—" : formatPct(w / (w + l));
}

function formatRecord(wins, losses) {
  if (
    wins === null ||
    wins === undefined ||
    losses === null ||
    losses === undefined
  ) {
    return "—";
  }
  return `${wins}-${losses}`;
}

function getMetricValue(row, key) {
  if (
    currentView === "percentages" &&
    teamLocation !== "overall" &&
    [
      "win_pct",
      "over_pct",
      "ats_pct",
      "over_line_diff",
      "point_diff",
      "avg_points_for",
      "avg_points_against",
      "scoring_off_rank",
      "scoring_def_rank",
    ].concat(currentLeague === "MBB"
      ? ["ats_line_diff"]
      : []).includes(key)
  ) {
    return row[`${teamLocation}_${key}`];
  }
  return row[key];
}

function formatAverageDifference(value) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) {
    return "[—]";
  }
  const difference = Number(Number(value).toFixed(1));
  const formatted = Math.abs(difference).toFixed(1);
  return `[${difference > 0 ? "+" : difference < 0 ? "-" : ""}${formatted}]`;
}

function getWrappedLineCount(text, maxWidth, context) {
  let lineCount = 0;
  for (const explicitLine of String(text).split(/\r?\n/)) {
    lineCount += 1;
    let lineWidth = 0;
    for (const word of explicitLine.split(/\s+/).filter(Boolean)) {
      const spaceWidth = lineWidth > 0 ? context.measureText(" ").width : 0;
      const wordWidth = context.measureText(word).width;
      if (wordWidth > maxWidth) {
        return Infinity;
      }
      if (lineWidth + spaceWidth + wordWidth <= maxWidth) {
        lineWidth += spaceWidth + wordWidth;
        continue;
      }
      if (lineWidth > 0) {
        lineCount += 1;
        lineWidth = 0;
      }
      lineWidth = wordWidth;
    }
  }
  return lineCount;
}

let historySort = { key: "team_name", rank: "offense", direction: "ascending" };
let futuresSortDirection = null;
let futuresSortKey = null;
let predictionSortDirection = null;
let predictionSortKey = null;
const futuresSortKeys = new Set([
  "over_pct", "ats_pct", "combined_scored_vs_over", "scored_average_comparison",
]);
const historySortKeys = new Set([
  "team_name", "win_pct", "over_pct", "ats_pct",
  "avg_points_for_against", "scoring_rank_off_def", "ap_rank", "opponents_record", "group_record",
  "under_pct", "point_diff", "ats_line_diff", "over_line_diff",
]);

function defaultHistorySortDirection(key) {
  return ["team_name", "scoring_rank_off_def", "ap_rank"].includes(key)
    ? "ascending" : "descending";
}

function historySortNumber(value) {
  if (value === null || value === undefined || value === "" ||
      (typeof value !== "string" && typeof value !== "number") ||
      (typeof value === "string" && !value.trim())) {
    return null;
  }
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

function historySortRatio(numerator, denominator) {
  const first = historySortNumber(numerator);
  const second = historySortNumber(denominator);
  if (first === null || second === null || first < 0 || second < 0) return null;
  if (second === 0) return first > 0 ? Infinity : null;
  return first / second;
}

function historySortValue(row) {
  switch (historySort.key) {
    case "win_pct":
    case "over_pct":
    case "ats_pct":
      return historySortNumber(getMetricValue(row, historySort.key));
    case "ap_rank": {
      const rank = historySortNumber(row.ap_rank);
      return rank !== null && Number.isInteger(rank) && rank >= 1 && rank <= 25
        ? rank : null;
    }
    case "avg_points_for_against":
      return historySortRatio(getMetricValue(row, "avg_points_for"),
                              getMetricValue(row, "avg_points_against"));
    case "scoring_rank_off_def":
      return historySortNumber(getMetricValue(row,
        historySort.rank === "offense" ? "scoring_off_rank" : "scoring_def_rank"));
    case "opponents_record":
      return historySortRatio(row.opponent_wins, row.opponent_losses);
    case "group_record": {
      const wins = historySortNumber(row.group_wins);
      const losses = historySortNumber(row.group_losses);
      return wins === null || losses === null || wins + losses === 0
        ? null : wins / (wins + losses);
    }
    default:
      return null;
  }
}

function sortHistoryRows(rows) {
  return [...rows].sort((a, b) => {
    if (historySort.key !== "team_name") {
      const first = historySortValue(a);
      const second = historySortValue(b);
      if (first === null && second !== null) return 1;
      if (second === null && first !== null) return -1;
      if (first !== null && second !== null && first !== second) {
        const order = first > second ? 1 : -1;
        return historySort.direction === "ascending" ? order : -order;
      }
    }
    const nameOrder = getTeamName(a).localeCompare(getTeamName(b), undefined, { sensitivity: "base" });
    return historySort.key === "team_name" && historySort.direction === "descending"
      ? -nameOrder : nameOrder;
  });
}

function selectHistorySort(key) {
  const rank = key === "scoring_rank_off_def" &&
    historySort.key === key && historySort.rank === "offense" ? "defense" : "offense";
  const defaultDirection = defaultHistorySortDirection(key);
  const direction = key !== "scoring_rank_off_def" && historySort.key === key
    ? (historySort.direction === "ascending" ? "descending" : "ascending")
    : defaultDirection;
  historySort = { key, rank, direction };
  renderTable();
  headerRow.querySelector(`th[data-column-key="${key}"] button`)?.focus();
}

function compareFuturesSchedule(a, b) {
  const first = futuresStartTimestamp(a);
  const second = futuresStartTimestamp(b);
  if (first === null && second !== null) return 1;
  if (second === null && first !== null) return -1;
  if (first !== second) return first - second;
  return String(a.matchup ?? "").localeCompare(String(b.matchup ?? ""), undefined, { sensitivity: "base" });
}

function futuresSortValue(row, key) {
  if (key === "over_pct") return historySortNumber(row.over_pct);
  if (key === "combined_scored_vs_over") return historySortNumber(row._combined_scored_vs_over);
  if (key === "scored_average_comparison") {
    const difference = historySortNumber(row._scored_average_difference);
    return difference === null ? null : Math.abs(difference);
  }
  if (key === "ats_pct") {
    const away = historySortNumber(row.away_point_diff);
    const home = historySortNumber(row.home_point_diff);
    return away === null || home === null ? null : Math.max(away, home);
  }
  return null;
}

function sortFuturesRows(rows) {
  return [...rows].sort((a, b) => {
    if (predictionSortDirection !== null) {
      const totalSort = predictionSortDirection === "over" || predictionSortDirection === "under";
      const priority = predictionSortDirection === "over" ? "OVER"
        : predictionSortDirection === "under" ? "UNDER"
        : predictionSortDirection === "cover" ? "COVER" : "NOT COVER";
      const predictionKey = predictionSortKey === "home_away_over" ? "_venue_total_prediction"
        : totalSort ? "_total_prediction" : "_home_cover_prediction";
      const valueKey = predictionSortKey === "home_away_over" ? null
        : totalSort ? "_projected_total" : "_home_cover_edge";
      const firstPrediction = a[predictionKey];
      const secondPrediction = b[predictionKey];
      const rank = (value) => value === priority ? 0
        : value === (priority === "OVER" ? "UNDER"
          : priority === "UNDER" ? "OVER"
          : priority === "COVER" ? "NOT COVER" : "COVER") ? 1 : 2;
      const rankDifference = rank(firstPrediction) - rank(secondPrediction);
      if (rankDifference !== 0) return rankDifference;
      const first = valueKey === null ? null : historySortNumber(a[valueKey]);
      const second = valueKey === null ? null : historySortNumber(b[valueKey]);
      if (first === null && second !== null) return 1;
      if (second === null && first !== null) return -1;
      if (first !== null && second !== null && first !== second) {
        const descending = firstPrediction === "OVER" || firstPrediction === "COVER";
        return descending ? second - first : first - second;
      }
      return compareFuturesSchedule(a, b);
    }
    if (futuresSortDirection === null) return compareFuturesSchedule(a, b);
    const first = futuresSortValue(a, futuresSortKey);
    const second = futuresSortValue(b, futuresSortKey);
    if (first === null && second !== null) return 1;
    if (second === null && first !== null) return -1;
    if (first === null || second === null) {
      return futuresSortKey === "scored_average_comparison" ? 0 : compareFuturesSchedule(a, b);
    }
    const order = first - second;
    if (order === 0) {
      return futuresSortKey === "scored_average_comparison" ? 0 : compareFuturesSchedule(a, b);
    }
    return futuresSortDirection === "ascending" ? order : -order;
  });
}

function selectFuturesSort(key = "scored_average_comparison") {
  predictionSortDirection = null;
  predictionSortKey = null;
  futuresSortDirection = futuresSortKey === key && futuresSortDirection === "descending"
    ? "ascending" : "descending";
  futuresSortKey = key;
  renderTable();
  headerRow.querySelector(`th[data-column-key="${key}"] button`)?.focus();
}

function selectPredictionSort() {
  selectPredictionColumnSort("will_go_over");
}

function selectPredictionColumnSort(key) {
  if (key === "will_home_cover") {
    predictionSortDirection = predictionSortKey === key && predictionSortDirection === "cover" ? "not-cover" : "cover";
  } else {
    predictionSortDirection = predictionSortKey === key && predictionSortDirection === "over" ? "under" : "over";
  }
  predictionSortKey = key;
  futuresSortDirection = null;
  futuresSortKey = null;
  renderTable();
  headerRow.querySelector(`th[data-column-key="${key}"] button`)?.focus();
}

function selectMatchupSort() {
  futuresSortDirection = null;
  futuresSortKey = null;
  predictionSortDirection = null;
  predictionSortKey = null;
  renderTable();
  headerRow.querySelector('th[data-column-key="matchup"] button')?.focus();
}

function getColumnWidth(texts, context, minimumWidth) {
  const content = texts.map(String);
  const widestText = Math.max(
    1,
    ...content.map((text) => context.measureText(text.replace(/\r?\n/g, " ")).width)
  );
  let low = 1;
  let high = widestText;
  while (high - low > 1) {
    const middle = (low + high) / 2;
    if (content.every((text) => getWrappedLineCount(text, middle, context) <= 3)) {
      high = middle;
    } else {
      low = middle;
    }
  }
  return Math.max(minimumWidth, Math.ceil(high) + 24);
}

function renderTable() {
  tbody.replaceChildren();
  headerRow.replaceChildren();
  footerRow.replaceChildren();
  const columns = getTableColumns();
  const table = document.getElementById("metricsTable");
  table.classList.toggle(
    "cfb-history",
    currentLeague === "CFB" && currentView === "percentages"
  );
  table.classList.toggle(
    "cfb-futures",
    currentLeague === "CFB" && currentView !== "percentages"
  );
  table.classList.toggle(
    "mbb-history",
    currentLeague === "MBB" && currentView === "percentages"
  );
  table.classList.toggle(
    "mbb-futures",
    currentLeague === "MBB" && (currentView === "futures" || currentView === "predictions" || currentView === "results")
  );
  columns.forEach((column) => {
    const th = document.createElement("th");
    const content = document.createElement("span");
    content.className = "cell-content";
    th.scope = "col";
    if (["will_go_over", "home_away_over", "will_home_cover"].includes(column.key)) {
      const record = predictionRecordForColumn(column.key);
      const line = document.createElement("span");
      line.className = "prediction-record-heading";
      line.textContent = formatPredictionRecord(record);
      content.append(column.label, line);
    } else {
      content.textContent = column.label;
    }
    const historyView = currentView === "percentages";
    const futuresSortable = currentView === "futures" && futuresSortKeys.has(column.key);
    const matchupSortable = currentView !== "percentages" && currentView !== "results" && column.key === "matchup";
    const predictionSortable = currentView === "predictions" &&
      ["will_go_over", "home_away_over", "will_home_cover"].includes(column.key);
    if ((historyView && historySortKeys.has(column.key)) ||
        futuresSortable || matchupSortable || predictionSortable) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "history-sort-button";
      button.appendChild(content);
      const active = matchupSortable ? futuresSortDirection === null && predictionSortDirection === null
        : predictionSortable ? predictionSortKey === column.key && predictionSortDirection !== null
        : futuresSortable ? futuresSortKey === column.key && futuresSortDirection !== null : historySort.key === column.key;
      const direction = matchupSortable ? "ascending" : predictionSortable ? null
        : futuresSortable ? futuresSortDirection : historySort.direction;
      const predictionSortDetail = column.key === "home_away_over"
        ? `Home and Away Are Overs, ${predictionSortDirection === "over" && active ? "UNDER" : "OVER"} first`
        : column.key === "will_go_over"
        ? `Will It Go Over, ${predictionSortDirection === "over" && active ? "UNDER: low to high" : "OVER: high to low"}`
        : `Will Home Team Cover, ${predictionSortDirection === "cover" && active ? "NOT COVER: low to high" : "COVER: high to low"}`;
      const detail = matchupSortable ? "Matchup, earliest first, then alphabetical"
        : predictionSortable ? predictionSortDetail
        : futuresSortable
        ? `${column.label}, ${active && direction === "descending" ? "ascending" : "descending"}`
        : column.key === "scoring_rank_off_def"
        ? (active && historySort.rank === "offense" ? "defensive" : "offensive") + " rank"
        : `${column.label}, ${active
          ? (historySort.direction === "ascending" ? "descending" : "ascending")
          : defaultHistorySortDirection(column.key)}`;
      button.setAttribute("aria-label", `Sort by ${detail}`);
      button.title = `Sort by ${detail}`;
      button.addEventListener("click", () => {
        if (matchupSortable) selectMatchupSort();
        else if (predictionSortable) selectPredictionColumnSort(column.key);
        else if (futuresSortable) selectFuturesSort(column.key);
        else selectHistorySort(column.key);
      });
      th.appendChild(button);
      if (active) {
        th.setAttribute("aria-sort", predictionSortable ? "other" : direction);
        const indicator = document.createElement("span");
        indicator.className = "history-sort-indicator";
        indicator.setAttribute("aria-hidden", "true");
        indicator.textContent = predictionSortable && column.key === "home_away_over"
          ? ` ${predictionSortDirection === "over" ? "OVER" : "UNDER"} first`
          : predictionSortable
          ? (predictionSortDirection === "over" ? " OVER: high to low"
            : predictionSortDirection === "under" ? " UNDER: low to high"
            : predictionSortDirection === "cover" ? " COVER: high to low"
            : " NOT COVER: low to high")
          : column.key === "scoring_rank_off_def"
          ? (historySort.rank === "offense" ? " Off" : " Def")
          : direction === "ascending" ? " ↑" : " ↓";
        button.appendChild(indicator);
        if (column.key === "scoring_rank_off_def") {
          th.setAttribute("aria-label", `Scoring Rank Off/Def, sorted by ${historySort.rank} rank`);
        }
      }
    } else {
      th.appendChild(content);
    }
    th.dataset.columnKey = column.key;
    headerRow.appendChild(th);
    const footer = document.createElement("td");
    footer.dataset.columnKey = column.key;
    const logicButton = document.createElement("button");
    logicButton.type = "button";
    logicButton.className = "column-logic-button";
    logicButton.dataset.columnKey = column.key;
    logicButton.textContent = "Show Logic";
    logicButton.setAttribute("aria-label", `Show logic for ${column.label}`);
    logicButton.setAttribute("aria-controls", "columnLogic");
    logicButton.setAttribute("aria-pressed", "false");
    logicButton.addEventListener("click", () => {
      selectedLogicKey = column.key;
      updateColumnLogic(getTableColumns());
    });
    footer.appendChild(logicButton);
    footerRow.appendChild(footer);
  });
  const renderedMetrics = currentView === "mm-winners"
    ? [...metrics].sort((a, b) => getTeamName(a).localeCompare(getTeamName(b)))
    : currentView === "results" ? sortResultsRows(metrics)
    : currentView === "futures" || currentView === "predictions"
    ? sortFuturesRows(metrics) : sortHistoryRows(metrics);
  const displayRows = renderedMetrics.map((row) =>
    columns.map((column) => getDisplayValue(row, column))
  );
  const historicalView = selectedTeam !== "";
  const measuringCanvas = document.createElement("canvas");
  const measuringContext = measuringCanvas.getContext("2d");
  const headingContext = document.createElement("canvas").getContext("2d");
  if (!measuringContext) {
    throw new Error("Unable to measure table column widths.");
  }
  measuringContext.font = getComputedStyle(table).font;
  if (!headingContext) {
    throw new Error("Unable to measure table heading widths.");
  }
  headingContext.font = getComputedStyle(
    table.querySelector("th") ?? table
  ).font;
  const columnWidths = columns.map((column, index) => {
    const values = displayRows.map((row) => row[index]);
    const headingWidth = Math.max(
      getColumnWidth([column.label], headingContext, 0),
      ["will_go_over", "home_away_over", "will_home_cover"].includes(column.key)
        ? Math.ceil(headingContext.measureText(formatPredictionRecord(
            predictionRecordForColumn(column.key)
          )).width) + 24
        : 0
    );
    if (
      (currentLeague === "CFB" || currentLeague === "MBB") &&
      currentView === "percentages" &&
      (column.type === "team" ||
        (currentLeague === "MBB" && column.type === "conference"))
    ) {
      const widestTeamWord = Math.max(
        0,
        ...values.flatMap((value) =>
          String(value)
            .split(/\r?\n/)
            .map((line) => measuringContext.measureText(line).width)
        )
      );
      return Math.max(
        column.type === "conference" ? 112 : 0,
        headingWidth,
        Math.ceil(widestTeamWord + 24)
      );
    }
    if (index === 0 && (column.type === "team" || column.type === "matchup")) {
      if (column.type === "matchup" && (narrowTableViewport.matches || currentLeague === "MBB")) {
        const widestLine = Math.max(
          headingWidth - 24,
          measuringContext.measureText("@").width,
          ...values.flatMap((value) =>
            String(value)
              .split(/\r?\n/)
              .map((line) => measuringContext.measureText(line).width)
          )
        );
        return Math.max(64, Math.ceil(widestLine + 24));
      }
      const maxCharacters = Math.max(
        column.label.length,
        ...values.map((value) => String(value).length)
      );
      const characterWidth = measuringContext.measureText("0").width;
      return Math.max(
        Math.ceil((maxCharacters + 4) * characterWidth + 24),
        headingWidth
      );
    }
    const minWidth =
      column.key === "avg_points_for_against" ? 200 : 112;
    return Math.max(
      minWidth,
      getColumnWidth(values, measuringContext, 0),
      headingWidth
    );
  });
  table.style.setProperty(
    "--table-min-width",
    `${columnWidths.reduce((total, width) => total + width, 0)}px`
  );
  table.querySelector("colgroup")?.remove();
  const colgroup = document.createElement("colgroup");
  columnWidths.forEach((width) => {
    const col = document.createElement("col");
    col.style.width = `${width}px`;
    colgroup.appendChild(col);
  });
  table.prepend(colgroup);
  if (metrics.length === 0) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = columns.length;
    cell.textContent = currentView === "mm-winners"
      ? "No teams meet both top-50 scoring rank criteria."
      : currentView === "results"
      ? "No completed matchups found."
      : currentView === "futures" || currentView === "predictions"
        ? "No upcoming matchups found."
        : historicalView
          ? `No historical statistics found for ${selectedTeam}.`
          : "No statistics available for this season.";
    row.appendChild(cell);
    tbody.appendChild(row);
    renderColumnToggles(columns);
    applyColumnVisibility();
    return;
  }
  displayRows.forEach((values, rowIndex) => {
    const data = renderedMetrics[rowIndex];
    const row = document.createElement("tr");
    if (currentView === "predictions") {
      row.dataset.predictionRisk = "true";
      for (const key of ["win_pct", "over_pct", "ats_pct"]) {
        const percentage = getPercentageValue(data[key]);
        row.dataset[key] = percentage === null ? "" : String(percentage);
      }
    }
    columns.forEach((column, columnIndex) => {
      const value = values[columnIndex];
      const percentageColumn =
        column.type === "percentage" ||
        (column.type === "team-pick" && currentView === "futures");
      const cell = createCell(
        value,
        percentageColumn ? "metric-cell" :
          (column.type === "over-prediction" || column.type === "venue-over-prediction" || column.type === "cover-prediction")
            ? getPredictionCellClass(value) : ""
      );
      cell.dataset.columnKey = column.key;
      if (percentageColumn) {
        const percentage = getPercentageValue(
          getMetricValue(data, column.key)
        );
        cell.dataset.metric = column.key;
        cell.dataset.colorable = String(
          column.type === "percentage"
        );
        cell.dataset.percentage =
          percentage === null ? "" : String(percentage);
        cell.dataset.originalText = value;
      }
      row.appendChild(cell);
    });
    tbody.appendChild(row);
  });
  renderColumnToggles(columns);
  applyPercentageFilter();
  applyColumnVisibility();
}

// ------------------------------
// Percentage filtering and coloring
// ------------------------------

function applyPercentageFilter() {
  const lower = Number(lowerMarker.value);
  const higher = Number(higherMarker.value);
  const rows = tbody.querySelectorAll("tr");
  rows.forEach((row) => {
    const cells = row.querySelectorAll("td.metric-cell");
    const riskItems = Array.from(cells);
    const hasQualifyingPercentage = riskItems.some(
      (item) => {
        if (item.dataset.percentage === "") {
          return false;
        }
        const value = Number(item.dataset.percentage);
        return Number.isFinite(value) && value >= higher;
      }
    ) || (row.dataset.predictionRisk === "true" &&
      ["win_pct", "over_pct", "ats_pct"].some((key) =>
        row.dataset[key] !== "" && row.dataset[key] !== undefined &&
        Number.isFinite(Number(row.dataset[key])) && Number(row.dataset[key]) >= higher
      ));

    // If filtering is enabled, hide rows where no percentage
    // reaches the selected Higher Than threshold.
    row.hidden =
      highPercentageFilterEnabled && currentView !== "predictions" &&
      (cells.length > 0 || row.dataset.predictionRisk === "true") &&
      !hasQualifyingPercentage;
    riskItems.forEach((item) => {
      item.classList.remove(
        "val-red",
        "val-yellow",
        "val-green"
      );
      const setContent = (text) => setCellContent(item, text);
      setContent(item.dataset.originalText);
      if (item.dataset.percentage === "" && currentLeague !== "MBB") {
        setContent("—");
        return;
      }
      if (item.dataset.percentage === "") {
        return;
      }
      const value = Number(item.dataset.percentage);
      if (!Number.isFinite(value)) {
        setContent("—");
        return;
      }

      // Hide individual percentages below the threshold.
      if (highPercentageFilterEnabled && currentView !== "predictions" && value < higher) {
        setContent("");
        return;
      }

      if (item.dataset.colorable !== "true") {
        return;
      }

      // Apply risk-scale coloring.
      if (value < lower) {
        item.classList.add("val-red");
      } else if (value > higher) {
        item.classList.add("val-green");
      } else {
        item.classList.add("val-yellow");
      }
    });
  });
  applyColumnVisibility();
}
