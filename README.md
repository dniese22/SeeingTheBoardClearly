# SeeingTheBoardClear
This repository is for code for a website to view betting trends.

## The Rundown odds export

GitHub Actions runs `main.py` every six hours to fetch main-line NFL moneyline,
spread, and total odds for each team's next unplayed game. It writes
`pullingFromRundown.csv` in the repository root, commits it, and also publishes
the data to GitHub Pages at `/pullingFromRundown.csv`. The script additionally
writes `pulled_data/pullingFromRundown.csv`; the FastAPI app also fetches lines
at startup. The Rundown API integration and CSV export are implemented in
`rundown_data.py`, which `main.py` calls.

Before the scheduled workflow can run, add a replacement API key in the
repository's **Settings → Secrets and variables → Actions → New repository
secret** with the name `THERUNDOWN_API_KEY`. Do not add the key to source code
or commit it.

You can also run the workflow immediately from the repository's **Actions**
tab by selecting **Update Rundown Betting Lines → Run workflow**. If the
workflow cannot retrieve any betting prices, it fails rather than publishing
an empty CSV.
