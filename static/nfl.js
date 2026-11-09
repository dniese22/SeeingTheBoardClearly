async function fetchNflTeamTotals() {
  const data = await fetchJSON("./nflTeamTotals.json", {
    cache: "no-store",
  });
  if (
    data.bookmaker !== "DraftKings" ||
    !Array.isArray(data.teamTotals)
  ) {
    throw new Error(
      "NFL DraftKings team totals data is invalid."
    );
  }

  const useFeaturedOdds = data.source === "The Odds API" &&
    Date.now() >= Date.UTC(2026, 10, 1) && Date.now() < Date.UTC(2026, 11, 1);
  return new Map(
    data.teamTotals.map((totals) => [
      `${canonicalTeamCode(totals.awayTeam)}@${canonicalTeamCode(totals.homeTeam)}`,
      useFeaturedOdds ? totals : {
        ...totals, awayMoneyline: null, homeMoneyline: null,
        awaySpread: null, homeSpread: null, gameTotal: null,
      },
    ])
  );
}

function mergeNflBettingLines(game, bettingLines, teamTotals) {
  const key = `${canonicalTeamCode(game.away_team)}@${canonicalTeamCode(game.home_team)}`;
  const supplemental = teamTotals.get(key);
  if (!supplemental) return;
  const base = (game.event_id && bettingLines.get(String(game.event_id))) ?? bettingLines.get(key);
  const merged = mergeAvailableOdds(base, {
    away_moneyline_open: supplemental.awayMoneyline,
    home_moneyline_open: supplemental.homeMoneyline,
    away_spread_close_line: supplemental.awaySpread,
    home_spread_close_line: supplemental.homeSpread,
    total_line: supplemental.gameTotal,
  });
  bettingLines.set(key, merged);
  if (game.event_id) bettingLines.set(String(game.event_id), merged);
}
