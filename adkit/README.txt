RONEL LISTINGS AD BUILDER (GitHub Actions)

Put these two files in your GitHub repository (same one as the scraper):
  scripts/build_ronel_ad.py
  .github/workflows/build-ad.yml

Optional, for a more authentic look: upload these to a folder called assets/
  assets/harcourts-logo.png   (real Harcourts logo, transparent PNG)
  assets/deaudette.jpg        (Deaudette's photo - shows as a circle in the footer)

Run it: GitHub > Actions > "Build Ronel listings ad" > Run workflow.
Results appear in the ads/ folder (and as a downloadable zip under the run's "Artifacts").
