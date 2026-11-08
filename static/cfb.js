const POWER_FOUR_CONFERENCES = ["ACC", "BIG TEN", "BIG 12", "SEC"];

function cfbTeamMatchesFilter(row) {
  if (currentLeague !== "CFB" || cfbTeamFilterValue === "all") {
    return currentLeague !== "CFB" ||
      POWER_FOUR_CONFERENCES.includes(String(row.conference ?? "").toUpperCase()) ||
      row.is_ap_top_25 === true ||
      (Number(row.ap_rank) >= 1 && Number(row.ap_rank) <= 25);
  }
  if (cfbTeamFilterValue === "ap_top_25") {
    if (Object.prototype.hasOwnProperty.call(row, "ap_rank")) {
      return Number(row.ap_rank) >= 1 && Number(row.ap_rank) <= 25;
    }
    return row.is_ap_top_25 === true;
  }
  return String(row.conference ?? "").toUpperCase() === cfbTeamFilterValue;
}

function cfbGameMatchesFilter(game) {
  if (currentLeague !== "CFB") {
    return true;
  }
  const teams = [
    { conference: game.away_conference, rank: game.away_ap_rank },
    { conference: game.home_conference, rank: game.home_ap_rank },
  ];
  if (cfbTeamFilterValue === "all") {
    return teams.some(
      (team) =>
        POWER_FOUR_CONFERENCES.includes(
          String(team.conference ?? "").toUpperCase()
        ) ||
        (Number(team.rank) >= 1 && Number(team.rank) <= 25)
    );
  }
  if (cfbTeamFilterValue === "ap_top_25") {
    return teams.some(
      (team) => Number(team.rank) >= 1 && Number(team.rank) <= 25
    );
  }
  return teams.some(
    (team) =>
      String(team.conference ?? "").toUpperCase() === cfbTeamFilterValue
  );
}

function populateCfbTeamFilter() {
  const options = [
    ["all", "All Power 4 + AP Top 25"],
    ["ap_top_25", "AP Top 25"],
    ...POWER_FOUR_CONFERENCES.map((conference) => [
      conference,
      conference === "BIG TEN" ? "Big Ten" : conference === "BIG 12" ? "Big 12" : conference,
    ]),
  ];
  cfbTeamFilter.replaceChildren();
  options.forEach(([value, label]) => {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    cfbTeamFilter.appendChild(option);
  });
  cfbTeamFilter.value = cfbTeamFilterValue;
}
