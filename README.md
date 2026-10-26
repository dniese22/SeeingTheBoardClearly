# SeeingTheBoardClear
This repository is for code for a website to view betting trends.

## The Rundown odds export

GitHub Actions runs `main.py` every six hours to fetch main-line NFL moneyline,
spread, and total odds for each team's next unplayed game. It commits the
resulting `static/pullingFromRundown.csv` to the repository and deploys it to
GitHub Pages at `/pullingFromRundown.csv`. The script also writes
`pulled_data/pullingFromRundown.csv` when run directly, and the FastAPI app
fetches lines at startup.

Before the scheduled workflow can run, add a replacement API key in the
repository's **Settings → Secrets and variables → Actions → New repository
secret** with the name `THERUNDOWN_API_KEY`. Do not add the key to source code
or commit it.

You can also run the workflow immediately from the repository's **Actions**
tab by selecting **Update Rundown Betting Lines → Run workflow**. If the
workflow cannot retrieve any betting prices, it fails rather than publishing
an empty CSV.
