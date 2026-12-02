"""Print only the monthly SportsGameOdds usage fields."""

import json
import os
from datetime import datetime
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

USAGE_URL = "https://api.sportsgameodds.com/v2/account/usage"


def monthly_usage(payload):
    if not isinstance(payload, dict) or payload.get("success") is not True:
        raise ValueError("SportsGameOdds returned an unsuccessful usage response.")
    data = payload.get("data")
    limits = data.get("rateLimits") if isinstance(data, dict) else None
    monthly = limits.get("per-month") if isinstance(limits, dict) else None
    if not isinstance(monthly, dict):
        raise ValueError("SportsGameOdds returned no monthly usage information.")
    used = monthly.get("currentIntervalEntities", monthly.get("current-entities"))
    limit = monthly.get("maxEntitiesPerInterval", monthly.get("max-entities"))
    reset = monthly.get("currentIntervalEndTime", monthly.get("current-interval-end-time"))
    if type(used) is not int or used < 0:
        raise ValueError("SportsGameOdds returned an invalid monthly usage count.")
    if not ((type(limit) is int and limit >= 0) or limit == "unlimited"):
        raise ValueError("SportsGameOdds returned an invalid monthly object limit.")
    if reset == "n/a":
        reset = None
    if reset is not None:
        if not isinstance(reset, str):
            raise ValueError("SportsGameOdds returned an invalid reset time.")
        try:
            parsed_reset = datetime.fromisoformat(reset.replace("Z", "+00:00"))
        except ValueError:
            raise ValueError("SportsGameOdds returned an invalid reset time.") from None
        if parsed_reset.tzinfo is None:
            raise ValueError("SportsGameOdds returned a reset time without a time zone.")
    return used, limit, reset


def main():
    key = os.environ.get("SPORTSGAMEODDS_API_KEY", "").strip()
    if not key:
        raise RuntimeError("The SPORTSGAMEODDS_API_KEY secret is not set.")
    request = Request(USAGE_URL, headers={"X-Api-Key": key})
    try:
        with urlopen(request, timeout=30) as response:
            payload = json.load(response)
    except HTTPError as error:
        raise RuntimeError(f"SportsGameOdds usage request failed with HTTP {error.code}.") from None
    except URLError:
        raise RuntimeError("SportsGameOdds usage request failed due to a network error.") from None
    except (ValueError, UnicodeDecodeError):
        raise ValueError("SportsGameOdds returned invalid usage JSON.") from None
    used, limit, reset = monthly_usage(payload)
    print(f"Monthly objects used: {used}")
    print(f"Monthly object limit: {limit}")
    print(f"Reset time: {reset or 'not supplied by the provider'}")


if __name__ == "__main__":
    main()
