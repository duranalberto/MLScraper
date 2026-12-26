# MLScraper Web UI

React + TypeScript single-page app built with Vite. It shows stores, jobs,
articles, and the live per-job feed, using the API described in
[docs/API.md](../docs/API.md).

The `workspace` container has no Node.js, so run these commands from `frontend/`
on a machine that has Node.js and npm.

```bash
npm ci
```

## Build

```bash
npm run build
```

This writes `frontend/dist/`, which FastAPI serves at `http://localhost:8000`.
`dist/` is ignored by Git, so rebuild it after UI changes. FastAPI looks for the
folder once at startup: restart the app if `dist/` did not exist when it started.

## Development Server

```bash
npm run dev
```

Vite serves the UI at `http://localhost:5173`. It has no proxy to the API, and
the API sends no CORS headers, so pages load without live data there. Use the
built bundle served by FastAPI to work against real data.

`VITE_API_BASE_URL` sets the API origin. It is empty by default, which means the
same origin as the page.

## Checks

```bash
npm run typecheck
```

```bash
npm run lint
```

```bash
npm test
```

`npm run test:e2e` runs the Playwright walkthrough in `e2e/` against the Vite
server with all API and WebSocket traffic mocked. It needs a browser once:
`npx playwright install chromium`.

## Layout

- `src/pages/`: Home, Store, Job, Article, and Not Found pages.
- `src/components/`: shell, navigation, feed cards, and settings form.
- `src/api/`: typed API client; `types.ts` mirrors `scraper/api/schemas.py`.
- `src/hooks/`: live feed, preview image, theme, and title hooks.
- `src/routes.tsx`: route tree.
