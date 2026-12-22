# Brussels cinema

Every film screening in Brussels, built around the posters. The page is in `site/`. A GitHub job refreshes it every morning.

- `update.py` collects the screenings from [Cinebel](https://cinebel.dhnet.be).
- `posters.py` finds each film on TMDB and saves the poster addresses, stories and scores.
- `fixes.json` corrects a wrong poster. Use the number in the film's Cinebel link and the number in its TMDB link: `{"1027916": 123456}`. Use `0` to show the title poster instead.

## Setup

1. Settings > Secrets and variables > Actions > New repository secret: name `TMDB_KEY`, value your TMDB key.
2. Settings > Pages > Source: GitHub Actions.
3. Actions > Update and publish > Run workflow.

This product uses the TMDB API but is not endorsed or certified by TMDB. A personal, non-commercial project.
