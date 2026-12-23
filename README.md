# davidcelekli.github.io

Source of https://davidcelekli.github.io/: the method behind my upstream fixes, RevOps wiki, agent skills and evals.

Plain static HTML and CSS with no build step. Fonts: Bricolage Grotesque and Figtree, SIL Open Font License (licence files in `assets/fonts/`).

## How the record updates

GitHub sends no event when one of my pull requests merges in someone else's project, so `.github/workflows/record.yml` polls GitHub search once a day, and on any push to `data/contributions.json`. `tools/record.py update` writes the PR set to `data/record.json` and fills every figure between `<!--g:name-->` markers in `index.html`, and the figure lines in `llms.txt`. Nothing is committed when the set of PRs is unchanged.

Themes, kinds, judge failure modes and short project names are kept by hand in `data/contributions.json`. When a merged PR has none, the page keeps its last figures and the workflow opens an issue listing what needs classifying. Pushing a change to that file publishes. Tests: `python3 -m unittest discover tests`.
