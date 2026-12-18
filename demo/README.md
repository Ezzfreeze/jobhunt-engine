# Legwork public demo (demo.getlegwork.app)

A read-only public demo of the real Legwork dashboard, filled with made-up data. It runs on
Cloudflare Containers behind a small Worker and is served at `https://demo.getlegwork.app`.
Nothing a visitor does is saved, and no AI, email, browser companion or job-site read can run.

```
demo/
  wrangler.jsonc          Worker + Container + rate limit + custom domain
  package.json            pinned wrangler and @cloudflare/containers
  worker/index.js         Worker: rate limit, early 405, "waking up" page, forwards to the container
  container/Dockerfile    image, built with the REPO ROOT as context (installs Legwork from ../src)
  container/start.sh      fresh demo data, dashboard on 127.0.0.1, guard on :8080
  container/guard.py      read-only reverse proxy: the only public surface
  container/test_guard.py tests for the guard (no Docker needed)
../.dockerignore          at the repo root (allowlist: pyproject, README, LICENSE, src/, the two demo files)
```

## How it is kept safe

- **One way in.** The dashboard listens on 127.0.0.1 inside the container. The only port the
  outside world reaches is the guard on 8080.
- **Read only.** The guard (and the Worker in front of it) refuses every method except GET and
  HEAD with 405. Pages are on an allowlist; anything new in Legwork stays closed (404) until it is
  reviewed and added to `guard.py`.
- **Dangerous reads closed too.** Routes that could change data, call an AI, run a task, reach the
  network, pair the browser companion, read files, or hand out generated documents and exports
  (CVs, cover letters, prep packs, CV Studio exports, Gmail filter file) get a 403. The full
  route-by-route list with reasons is in `guard.py` (`DENIED_EXACT`, `DENIED_PREFIXES`).
- **No path tricks.** Percent-encoded paths, backslashes, `.`/`..` and empty segments are refused
  rather than normalised, so the guard matches exactly the path the app sees. Only a handful of
  harmless request headers are passed on (no cookies, auth, Origin or Legwork tokens).
- **No secrets inside.** `start.sh` runs the app with `env -i` and a short allowlist of variables,
  so no API key or platform secret can reach it, and `legwork serve --no-dispatch --no-chat`
  keeps the dashboard read-only with no Ask AI panel. The container has outbound internet turned
  off (`enableInternet = false`) and runs as an unprivileged user.
- **Fresh every time.** The demo home is wiped and rebuilt with `legwork demo` on every start.
- **Banner.** Every page shows "Demo with made-up data. Nothing you do is saved. Install Legwork
  to use it for real." linking to https://getlegwork.app/install. It is static text with a
  same-origin stylesheet (no inline script or style), so it works with any page CSP.
- **Rate limits.** 120 requests per minute per IP in the Worker (Workers rate-limit binding), plus
  a per-IP limit in the guard.

## Deploy with Cloudflare Workers Builds

No local Docker is needed: Cloudflare builds the image from GitHub.

1. Cloudflare dashboard -> **Workers & Pages** -> **Create** -> **Import a repository** -> **GitHub**
   -> `Ezzfreeze/legwork-app`.
2. Settings:
   - Root directory: `demo`
   - Build command: leave empty (or `npm ci`)
   - Deploy command: `npx wrangler deploy`
   - Production branch: `main`
   - Build watch paths: `demo/*`, `src/*`, `pyproject.toml`
3. Save and deploy. The custom domain `demo.getlegwork.app` is created from `wrangler.jsonc`
   (the `getlegwork.app` zone must be on the same Cloudflare account). `workers_dev` and preview
   URLs are off, so the demo is reachable only on that domain.

Every push to `main` that touches those paths rebuilds the image from that commit and redeploys
the demo, so it always matches the code on `main`. Pushes that only change other files
(docs, tests, the extension) do not trigger a build.

Before merging a change to the dashboard, run the guard tests from `demo/`:

```
python -m pytest container/test_guard.py -q
```

If the change adds a page that should be in the demo, add it to `ALLOWED_EXACT` in `guard.py`
(with a test); if it adds a route that writes, runs something or serves a file, add it to the
denied lists.

## Cost

The container is a `basic` instance (1/4 vCPU, 1 GiB RAM), one shared instance named `public`
(`max_instances` 2 allows a rollout to overlap). It sleeps after 10 minutes with no requests, so an
idle demo costs nothing beyond the Workers Paid plan; the first visitor after a sleep sees a
"The demo is waking up" page that refreshes itself every 5 seconds until the dashboard is ready.
