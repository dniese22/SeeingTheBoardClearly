"""Conservative account-wide guards for scheduled betting data requests."""

import calendar
from datetime import timezone

import requests

from sports_game_odds_usage import USAGE_URL, monthly_usage

ODDS_API_MONTHLY_LIMIT = 400
SPORTS_GAME_ODDS_MONTHLY_LIMIT = 2000
ODDS_API_RESERVE = 100
SPORTS_GAME_ODDS_RESERVE = 500
ODDS_API_SPORTS_URL = "https://api.the-odds-api.com/v4/sports"


class BudgetExceeded(RuntimeError):
    """A provider's available budget cannot cover the request."""


def _paced_limit(limit, now):
    now = now.astimezone(timezone.utc)
    days = calendar.monthrange(now.year, now.month)[1]
    return limit * now.day // days


def check_odds_budget(session, api_key, now, cost):
    try:
        response = session.get(ODDS_API_SPORTS_URL, params={"apiKey": api_key}, timeout=30)
    except requests.RequestException:
        raise RuntimeError("The Odds API usage check failed due to a network error.") from None
    if response.status_code != 200:
        raise RuntimeError(f"The Odds API usage check failed with HTTP {response.status_code}.")
    try:
        used = int(response.headers["x-requests-used"])
        remaining = int(response.headers["x-requests-remaining"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("The Odds API did not report valid usage headers.") from None
    if used < 0 or remaining < 0:
        raise ValueError("The Odds API reported negative usage.")
    if used + cost > _paced_limit(ODDS_API_MONTHLY_LIMIT, now) or remaining - cost < ODDS_API_RESERVE:
        raise BudgetExceeded("The Odds API budget or pacing limit prevents this request.")


def sports_game_odds_allowance(session, api_key, now):
    try:
        response = session.get(USAGE_URL, headers={"x-api-key": api_key}, timeout=30)
    except requests.RequestException:
        raise RuntimeError("SportsGameOdds usage check failed due to a network error.") from None
    if response.status_code != 200:
        raise RuntimeError(f"SportsGameOdds usage check failed with HTTP {response.status_code}.")
    try:
        payload = response.json()
    except ValueError:
        raise ValueError("SportsGameOdds returned invalid usage JSON.") from None
    used, limit, _ = monthly_usage(payload)
    ceiling = _paced_limit(SPORTS_GAME_ODDS_MONTHLY_LIMIT, now)
    if isinstance(limit, int):
        ceiling = min(ceiling, limit - SPORTS_GAME_ODDS_RESERVE)
    # Account for the usage check itself if the response was measured before it.
    remaining = ceiling - used - 1
    if remaining <= 0:
        raise BudgetExceeded("SportsGameOdds budget or pacing limit prevents this request.")
    return remaining
