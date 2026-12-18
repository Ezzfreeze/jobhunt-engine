// Legwork public demo: Worker in front of one shared, sleeping container.
// The container's guard (container/guard.py) is the real read-only policy; this Worker adds a
// per-IP rate limit, rejects writes early, and shows a friendly page while the container wakes.
import { Container, getContainer } from "@cloudflare/containers";

const INSTANCE_NAME = "public";

export class LegworkDemo extends Container {
  defaultPort = 8080; // the guard; the dashboard itself is only on 127.0.0.1 inside
  sleepAfter = "10m"; // stop after 10 idle minutes: no traffic, no cost
  enableInternet = false; // the demo needs no outbound network at runtime

  // Returns the current status and, if not ready, starts the container in the background so
  // the visitor gets the "waking up" page straight away instead of a hanging request.
  async wake() {
    const state = await this.getState();
    if (state.status === "healthy") return "healthy";
    if (!this.starting) {
      this.starting = this.startAndWaitForPorts()
        .catch((err) => console.error("demo container failed to start:", err && err.message))
        .finally(() => { this.starting = null; });
      this.ctx.waitUntil(this.starting);
    }
    return state.status;
  }

  onError(error) {
    console.error("demo container error:", error && error.message);
  }
}

const COMMON_HEADERS = {
  "Cache-Control": "no-store",
  "X-Robots-Tag": "noindex",
  "X-Content-Type-Options": "nosniff",
  "Referrer-Policy": "no-referrer",
};

const WAKING_HTML = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="refresh" content="5">
<meta name="robots" content="noindex">
<title>Legwork demo</title>
<style>
  :root { color-scheme: light dark; --bg:#f7f8f6; --fg:#1b2a21; --muted:#5b6b61; --accent:#1f6f43; }
  @media (prefers-color-scheme: dark) { :root { --bg:#111613; --fg:#e4ede7; --muted:#9db0a4; --accent:#7fd3a0; } }
  body { margin:0; min-height:100vh; display:grid; place-items:center; background:var(--bg); color:var(--fg);
         font:16px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif; padding:16px; box-sizing:border-box; }
  main { max-width:30rem; text-align:center; }
  h1 { font-size:1.35rem; margin:0 0 .5rem; }
  p { margin:.25rem 0; color:var(--muted); }
  .dot { display:inline-block; width:.6rem; height:.6rem; border-radius:50%; background:var(--accent);
         margin-right:.5rem; animation:pulse 1.2s ease-in-out infinite; }
  @keyframes pulse { 50% { opacity:.25; } }
  @media (prefers-reduced-motion: reduce) { .dot { animation:none; } }
  a { color:var(--accent); }
</style>
</head>
<body>
<main>
  <h1><span class="dot" aria-hidden="true"></span>The demo is waking up</h1>
  <p>This takes a few seconds. The page will refresh by itself.</p>
  <p>Demo with made-up data. Nothing you do is saved. <a href="https://getlegwork.app/install">Install Legwork</a> to use it for real.</p>
</main>
</body>
</html>`;

function wakingResponse(request) {
  const headers = { ...COMMON_HEADERS, "Retry-After": "5" };
  const wantsHtml = (request.headers.get("Accept") || "").includes("text/html");
  if (wantsHtml) {
    return new Response(request.method === "HEAD" ? null : WAKING_HTML, {
      status: 503,
      headers: { ...headers, "Content-Type": "text/html; charset=utf-8" },
    });
  }
  return Response.json({ ok: false, error: "The demo is waking up. Try again in a few seconds." },
    { status: 503, headers });
}

function plainError(status, message, extra = {}) {
  return Response.json({ ok: false, error: message }, { status, headers: { ...COMMON_HEADERS, ...extra } });
}

export default {
  async fetch(request, env, ctx) {
    if (request.method !== "GET" && request.method !== "HEAD") {
      return plainError(405, "Only GET and HEAD are available in this demo. Nothing you do is saved.",
        { Allow: "GET, HEAD" });
    }

    const ip = request.headers.get("CF-Connecting-IP") || "unknown";
    const { success } = await env.DEMO_RATE_LIMIT.limit({ key: ip });
    if (!success) {
      return plainError(429, "Too many requests. Please wait a minute and try again.", { "Retry-After": "60" });
    }

    const container = getContainer(env.DEMO, INSTANCE_NAME);
    let status;
    try {
      status = await container.wake();
    } catch (err) {
      console.error("wake failed:", err && err.message);
      return wakingResponse(request);
    }
    if (status !== "healthy") return wakingResponse(request);

    // Forward only what the guard needs. X-Forwarded-For is overwritten (never trusted from the
    // client) so the guard's own per-IP limit keys on the real visitor address.
    const headers = new Headers();
    for (const name of ["Accept", "Accept-Language", "User-Agent", "If-None-Match", "If-Modified-Since"]) {
      const value = request.headers.get(name);
      if (value) headers.set(name, value);
    }
    headers.set("X-Forwarded-For", ip);
    const upstream = new Request(request.url, { method: request.method, headers, redirect: "manual" });

    try {
      return await container.fetch(upstream);
    } catch (err) {
      console.error("container fetch failed:", err && err.message);
      return wakingResponse(request);
    }
  },
};
