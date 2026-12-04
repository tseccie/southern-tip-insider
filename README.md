# Southern Tip Insider-gids – setup for the nightly property refresh

The property tab reads `listings.json`. Every evening at 20:00 (SA time) a GitHub
Action runs `scripts/scrape-listings.mjs`, which collects every *for sale* listing from
the Harcourts Cape Agulhas branch page (https://www.harcourts.co.za/results/branch/1414/)
and saves it to `listings.json`. Netlify sees the change and republishes the site.

One-time setup (about 15 minutes):
1. Create a free account at github.com and make a new repository called `southern-tip-insider`.
2. Upload ALL files from this folder (including the hidden `.github` folder) with "Add file > Upload files".
3. In Netlify: Site configuration > Build & deploy > Link repository > GitHub > choose the repo.
   Build command: (leave empty)  ·  Publish directory: `.`
4. In GitHub: Actions tab > "Refresh Harcourts listings (nightly)" > Run workflow (first fill).

Safety: if the scrape finds fewer than 5 listings (site down / layout change), the previous
list is kept. Check the Actions tab if the "Bygewerk" date on the property tab stops changing.
