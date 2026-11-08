function getMbbHistoryColumns() {
  return [
    { key: "team_name", label: "Team", type: "team" },
    {
      key: "win_pct",
      label: metricDisplayMode === "record" ? "Win" : "Win%",
      type: "percentage",
    },
    {
      key: "over_pct",
      label: metricDisplayMode === "record" ? "Over" : "Over%",
      type: "percentage",
    },
    {
      key: "ats_pct",
      label: metricDisplayMode === "record" ? "Cover ATS" : "Cover ATS%",
      type: "percentage",
    },
    { key: "avg_points_for_against", label: "Avg Points For/Against", type: "metric" },
    { key: "scoring_rank_off_def", label: "Scoring Rank Off/Def", type: "metric" },
    { key: "ap_rank", label: "Current AP Rank", type: "metric" },
  ];
}

function mbbTeamMatchesFilter(row) {
  if (mbbTeamFilterValue === "all") {
    return true;
  }
  if (mbbTeamFilterValue === "ap_top_25") {
    return Number(row.ap_rank) >= 1 && Number(row.ap_rank) <= 25;
  }
  return row.conference === mbbTeamFilterValue;
}

async function loadMbbFutures(futures, version, view, league) {
  if (
    !["SportsGameOdds", "The Odds API"].includes(futures.source) ||
    futures.bookmaker !== "DraftKings" ||
    !Array.isArray(futures.games)
  ) {
    throw new Error("DraftKings men's basketball futures data is invalid.");
  }
  const latestSeason = seasons[seasons.length - 1];
  const full = await fetchMetrics(latestSeason, null, league);
  if (version !== requestVersion || currentView !== view || currentLeague !== league) {
    return;
  }
  setGamesBounds(full.maxGames);
  const lastN = effectiveLastN();
  const seasonMetrics = lastN === null
    ? full
    : await fetchMetrics(latestSeason, lastN, league);
  if (version !== requestVersion || currentView !== view || currentLeague !== league) {
    return;
  }
  metrics = buildFuturesMetrics(
    futures.games.filter(mbbGameMatchesFilter),
    seasonMetrics.rows
  );
  renderTable();
  const impliedNote = mbbHasActualTeamTotals()
    ? " * indicates an implied total and its corresponding average difference."
    : "";
  statusEl.textContent = metrics.length
    ? `Loaded ${metrics.length} upcoming men's college basketball games with DraftKings lines${describeWindow(lastN)}.${impliedNote}`
    : "No upcoming men's college basketball games with DraftKings odds match the selected filter.";
}

function mbbHasActualTeamTotals() {
  return currentLeague === "MBB" && metrics.some(
    (row) => row.away_actual_team_total || row.home_actual_team_total
  );
}

function mbbGameMatchesFilter(game) {
  if (mbbTeamFilterValue === "all") {
    return true;
  }
  return ["away", "home"].some((side) => {
    const id = game[`${side}_team_id`];
    const row = latestTeamRows.find((team) =>
      id != null ? String(team.team_id) === String(id) : getTeamName(team) === game[`${side}_team`]
    );
    return row && teamMatchesFilter(row);
  });
}

function populateMbbTeamFilter(teamRows) {
  const conferences = [...new Set(teamRows.map((row) => row.conference).filter(Boolean))]
    .sort((a, b) => a.localeCompare(b));
  const options = [["all", "All Teams"], ["ap_top_25", "AP Top 25"],
    ...conferences.map((conference) => [conference, conference])];
  mbbTeamFilter.replaceChildren();
  options.forEach(([value, label]) => {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    mbbTeamFilter.appendChild(option);
  });
  mbbTeamFilter.value = mbbTeamFilterValue;
}

function wrapTeamWords(teamName) {
  return String(teamName).trim().split(/\s+/).join("\n");
}

function formatMbbRecord(row, metric, prefix = "") {
  const wins = row?.[`${prefix}${metric}_wins`];
  const losses = row?.[`${prefix}${metric}_losses`];
  const pushes = row?.[`${prefix}${metric}_pushes`] ?? 0;
  if (wins == null || losses == null || wins + losses + pushes === 0) {
    return "—";
  }
  return `${wins}-${losses}${pushes ? `-${pushes}` : ""}`;
}

function addMbbScoringRanks(rows) {
  const rankedRows = rows.map((row) => ({ ...row }));
  const seasons = new Map();
  rankedRows.forEach((row) => {
    if (!seasons.has(row.season)) {
      seasons.set(row.season, []);
    }
    seasons.get(row.season).push(row);
  });
  seasons.forEach((seasonRows) => {
    for (const prefix of ["", "home_", "away_"]) {
      for (const [metric, rankKey, direction] of [
        ["avg_points_for", "scoring_off_rank", -1],
        ["avg_points_against", "scoring_def_rank", 1],
      ]) {
        const key = `${prefix}${metric}`;
        const rankField = `${prefix}${rankKey}`;
        const eligible = seasonRows.filter((row) =>
          row[key] !== null && row[key] !== undefined && row[key] !== "" &&
          Number.isFinite(Number(row[key]))
        );
        eligible.sort((a, b) => direction * (Number(a[key]) - Number(b[key])));
        eligible.forEach((row, index) => {
          row[rankField] = index > 0 && Number(row[key]) === Number(eligible[index - 1][key])
            ? eligible[index - 1][rankField]
            : index + 1;
        });
      }
    }
  });
  return rankedRows;
}
