# Shashank's animated GitHub profile

The files are prepared for the public repository **kshashank889-source/kshashank889-source**. The README must be at the repository root, beside `profile/` and `.github/`. GitHub documents this naming convention in [Managing your profile README](https://docs.github.com/en/account-and-profile/how-tos/profile-customization/managing-your-profile-readme).

Open `preview.html` to preview the animated stack locally. The ZIP includes the hidden `.github/` directory.

## Publish

After signing in to your GitHub account, create a public repository named `kshashank889-source`, and push the contents of this folder. If a profile repository already exists, bring these files into its checkout and review the changes before committing.

For a new repository, with GitHub CLI installed and authenticated:

```sh
git init -b main
git add README.md SETUP.md THIRD-PARTY-NOTICES.md preview.html profile .github .gitignore
git commit -m "Build animated GitHub profile"
gh repo create kshashank889-source/kshashank889-source --public --source=. --remote=origin --push
```

On the first browser-based publish, the workflow restores the prepared source bundle and pinned fonts if the renderer is missing, then commits those initial files. Subsequent updates commit only generated cards.

The workflow runs when `profile/**` changes, on manual dispatch, and daily at 00:17 UTC (05:47 IST). It installs Python 3.12, fontTools and Pillow, renders the cards with the automatically supplied `GITHUB_TOKEN`, and commits only changed files under `profile/cards/`.

## Edit your information

Update `profile/config.json`. Your name, roles, education, location, email, LinkedIn, skills and three project descriptions are already filled in. Coding-platform URLs and counts, two project links, and a fourth project remain intentionally unset. The fourth card currently links to your repositories.

To link a project, set its `url`; set `repo` to its actual repository name and `visibility` to `Public` only if the repository is public. To configure a coding platform, set its `url`, `count`, and `goal`. Counts are manual; this renderer does not scrape coding platforms.

Install dependencies in a virtual environment and regenerate after changing links or details:

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install fonttools==4.69.1 pillow==12.0.0
python profile/render.py --offline
```

Commit both the updated configuration and generated README when links change. The daily workflow intentionally commits only `profile/cards/`, as requested.

## Data and animation modes

- The initial cards contain a public GitHub snapshot from 2 December 2026: contribution dates/counts, public repository language bytes, stars, followers, repositories, PRs and issues. Unavailable yearly commit and contributed-to counts remain `n/a` until an authenticated GraphQL refresh succeeds.
- Normal runs use `GITHUB_TOKEN` for GraphQL. Public repository data is paginated; language percentages use source bytes. Contribution queries use short windows to limit query cost. API failures preserve the last coherent verified snapshot. No access token is embedded in an SVG or JSON output.
- Public achievements are parsed from GitHub's achievements page. If that page is unavailable or exposes no badges, the card says so. Custom trophy milestones and the profile rank are renderer calculations, not official GitHub awards.
- `python profile/render.py --offline` uses the checked-in snapshot.
- `STATIC=1 python profile/render.py --offline` renders the settled state with no active animations.
- `python profile/render.py --sample` is an explicit demonstration mode. It labels sample metrics. Run again with real data before publishing.
- Reduced-motion users see settled CSS and SMIL content. External links live in the README; SVG cards contain no JavaScript. Fonts, avatars and logos are embedded, so the cards also work as SVG images.

All-time stars are stars received on owned, non-fork, public repositories. Commits and contribution calendars cover the displayed year; PRs and issues are all time. Streaks are calculated within the displayed year and allow yesterday's run to remain current before today's first contribution.

## Validation

All 26 SVGs were opened in a headless Chrome browser, with font loading, XML parsing, text bounds and SVG-as-image rendering checked. Local rendering cannot prove GitHub's live proxy behavior; the published profile and the first Actions run should be checked after push.

The renderer includes the supplied professional email and LinkedIn. The résumé's phone number and the PDF itself are not included.
