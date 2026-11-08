async function fetchNflTeamTotals() {
  const data = await fetchJSON("./nflTeamTotals.json", {
    cache: "no-store",
  });
  if (
    data.bookmaker !== "DraftKings" ||
    !Array.isArray(data.teamTotals)
  ) {
    throw new Error(
      "SportsGameOdds DraftKings team totals data is invalid."
    );
  }
  return new Map(
    data.teamTotals.map((totals) => [
      `${canonicalTeamCode(totals.awayTeam)}@${canonicalTeamCode(totals.homeTeam)}`,
      totals,
    ])
  );
}
