"""How long a matchup stays listed after its start time."""
from datetime import timedelta

# Average game length plus a half hour buffer.
NFL_VISIBLE_DURATION = timedelta(hours=3.25) + timedelta(minutes=30)
CFB_VISIBLE_DURATION = timedelta(hours=3.5) + timedelta(minutes=30)
CBB_VISIBLE_DURATION = timedelta(hours=2) + timedelta(minutes=30)
