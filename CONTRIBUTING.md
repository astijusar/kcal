# Contributing

Bug reports and small changes are welcome. For anything bigger, please open an issue first, so that you don't do work that doesn't fit.

## What fits

- Fixes, clearer texts, and things that make everyday logging faster.
- kcal stays small: one person, one container, one database file. Accounts for several people are outside of it.
- The app has no dependencies, and it should stay that way. The server uses only Python's standard library (3.10 or newer). The page is plain HTML, CSS and JavaScript, with no build step and nothing loaded from other sites. Only the browser tests need a package (Playwright).
- A change to the database needs a step in `MIGRATIONS` in `app/server.py`, so that existing logs keep working. Once a step is on `main`, add another one instead of changing it: the next nightly image runs it on real logs.

## Run it

```bash
BIND=127.0.0.1 DB_PATH=./data/kcal.db python3 app/server.py
```

Then open `http://localhost:8091`. Use a database of its own for this, not your real log.

## Test it

From the main folder:

```bash
python3 -m unittest discover -s tests     # the server; needs only Python
tests/image_test.sh                       # the Docker image; needs Docker
```

In a browser, with [Node.js](https://nodejs.org) 20 or newer:

```bash
cd tests
npm ci && npx playwright install chromium   # once
npm test                                    # or only one part: npm test -- ui_day
```

The tests start their own servers and clean up after themselves. They never use the internet, Open Food Facts or Claude: small stand-ins answer instead. GitHub runs all of them for every pull request.

Please add a test for what you change. If the page looks different after your change, run `npm run screenshots` and `npm run clip` in `tests` to make the README's pictures and its clip again, and look at each one.
