# Corruption watch map

- site/      the map page (Netlify serves this folder)
- pipeline/  the collector (see pipeline/README.md)
- .github/workflows/collect.yml  runs the collector every 6 hours and saves the result

## Set up
1. Create a GitHub repository and upload everything in this folder.
2. In pipeline/collect.py, put your own contact email in the UA line.
3. In GitHub: Actions tab > Collect corruption news > Run workflow. Check that site/data/live-events.json appears.
4. In Netlify: Add new site > Import from Git > pick the repository. Netlify reads netlify.toml, so no settings are needed.
   Each time the collector saves new results, Netlify redeploys the page by itself.
