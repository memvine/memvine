# memvine.dev

The homepage. Static files, no build step: `index.html` with its own sheet `new.css` and `memory-flow.js` (the
hero's moving picture of sessions, the few lines kept and the memories recalled; its proportions are illustrative), and `icon.svg`; `styles.css` with `theme.css` laid over it (the same black, blue accent and IBM Plex) for the other three pages; the `home-*.png` console screenshots under "You can read every memory, and
overrule it" (four screens, each at two widths, made by `benchmark/how-it-works/team.py`); `how-it-works.html` (served at `/how-it-works`: one
lesson followed through a real run in four steps, with the two sessions as text and the console
screenshots `how-kept.png` and `how-rechecked.png`, made by `benchmark/how-it-works/run.py`; `how-memvine-works.svg` is the animated picture
the repository's README and docs show, and the site does not serve it); and `terms.html` and
`privacy.html` (served at `/terms` and `/privacy`; drafts until a lawyer has reviewed them). For search engines and link
previews: `robots.txt`, `sitemap.xml` (add each new page to it, and to the Dockerfile's `COPY`),
`og-v2.png` (1200×630, rendered from `og.svg`), and a canonical link on every page that names its `www.memvine.dev` address. Open `index.html` in a browser, or
`python3 -m http.server 8787` here and visit `http://127.0.0.1:8787/`.

The Dockerfile serves the files with nginx on the `PORT` its host sets (8080 by default).

Links on the page point at `app.memvine.dev` (the console) and the GitHub repository.

## Updating the link preview

Install IBM Plex Sans Medium and SemiBold locally and render the SVG at 1200×630.
With the console dependencies installed, run this from the repository root.

```sh
node -e "require('./console/node_modules/sharp')('site/og.svg').png().toFile('site/og-v2.png')"
```

When changing the design, bump the image filename in both HTML pages and the Dockerfile.
Keep the original /og.png alias for crawlers that still have old HTML.
