#!/usr/bin/env python3
"""Reproducible local dashboard benchmark using a disposable fictional home.

Run from the repository root with ``python tools/bench.py``. The script never
uses the caller's normal JobHunt home; it creates and deletes its own scratch
home under the platform temporary directory.
"""
from __future__ import annotations

import argparse
import cProfile
import gc
import importlib.util
import io
import json
import math
import os
from pathlib import Path
import pstats
import random
import socket
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import weakref

ROOT = Path(__file__).resolve().parents[1]


class CountingCursor(sqlite3.Cursor):
    """Cursor subclass counting execute calls made inside a request thread."""

    def execute(self, sql, parameters=()):
        if getattr(QueryCounter.local, "enabled", False):
            QueryCounter.local.count += 1
        return super().execute(sql, parameters)

    def executemany(self, sql, seq_of_parameters):
        if getattr(QueryCounter.local, "enabled", False):
            QueryCounter.local.count += 1
        return super().executemany(sql, seq_of_parameters)

    def executescript(self, sql_script):
        if getattr(QueryCounter.local, "enabled", False):
            QueryCounter.local.count += max(1, sum(1 for part in sql_script.split(";") if part.strip()))
        return super().executescript(sql_script)


class QueryCounter(sqlite3.Connection):
    """Connection subclass counting execute calls made inside a request thread."""
    local = threading.local()
    request_counts = {}
    counts_lock = threading.Lock()
    open_conns = weakref.WeakSet()

    def cursor(self, factory=CountingCursor):
        return super().cursor(factory)

    def execute(self, sql, parameters=()):
        if getattr(self.local, "enabled", False):
            self.local.count += 1
        return super().execute(sql, parameters)

    def executemany(self, sql, seq_of_parameters):
        if getattr(self.local, "enabled", False):
            self.local.count += 1
        return super().executemany(sql, seq_of_parameters)

    def executescript(self, sql_script):
        if getattr(self.local, "enabled", False):
            self.local.count += max(1, sum(1 for part in sql_script.split(";") if part.strip()))
        return super().executescript(sql_script)


_SQLITE_CONNECT_ORIG = sqlite3.connect


def install_query_counter():
    def connect(*args, **kwargs):
        kwargs.setdefault("factory", QueryCounter)
        kwargs.setdefault("check_same_thread", False)
        conn = _SQLITE_CONNECT_ORIG(*args, **kwargs)
        QueryCounter.open_conns.add(conn)
        return conn

    sqlite3.connect = connect


def synthesize(home: Path, seed: int = 710):
    """Extend demo data via the application's DB helpers, with deterministic synthetic rows."""
    os.environ["JOBHUNT_HOME"] = str(home)
    if str(ROOT / "src") not in sys.path:
        sys.path.insert(0, str(ROOT / "src"))
    from jobhunt import advert_read, automation, db, outcomes, score

    prefs = score.load_prefs()
    c = db.init_db()
    current = c.execute("SELECT count(*) FROM jobs").fetchone()[0]
    needed = max(0, 1000 - current)
    rng = random.Random(seed)
    sources = ("indeed", "linkedin", "reed", "adzuna", "totaljobs", "cvlibrary",
               "charityjob", "email-alert", "websearch", "jobspy")
    titles = ("Business Analyst", "Process Improvement Analyst", "Project Coordinator",
              "Operations Analyst", "Data Quality Analyst", "PMO Analyst", "Systems Analyst",
              "Service Delivery Manager", "Reporting Analyst", "Change Analyst")
    companies = ("Amber Finch Ltd", "Blue Lantern Group", "Cedar Fox Works", "Dawn Harbour Co",
                 "Elm Meadow Services", "Fable Bridge UK", "Granite Orchard", "Harbour Kite PLC",
                 "Indigo Vale Partners", "Juniper Stone Ltd", "Kestrel Meadow", "Lime Orchard UK")
    towns = ("Bristol", "Bath", "Cardiff", "Exeter", "Gloucester", "Swindon", "Remote")
    # Anchor synthetic timestamps to a fixed deterministic reference near current wall clock
    # (rounded to UTC midnight) so age calculations are reproducible within a day.
    base_ts = int(time.time() // 86400) * 86400
    duplicate_pairs = []
    for n in range(needed):
        source = sources[n % len(sources)]
        title = titles[(n // len(sources)) % len(titles)]
        company = companies[(n * 7 + n // 13) % len(companies)]
        location = towns[(n * 3) % len(towns)]
        url = "https://bench.invalid/{}/{:04d}".format(source, n)
        posted_days = (n * 11 + rng.randrange(31)) % 120
        raw = {
            "source": source,
            "title": title,
            "company": company,
            "location": location,
            "workstyle": "remote" if location == "Remote" else rng.choice(("hybrid", "onsite")),
            "salary_min": rng.choice((32000, 36000, 40000, 44000, 48000)),
            "salary_max": rng.choice((42000, 46000, 50000, 54000, 58000)),
            "salary_text": "£36,000 - £48,000 a year",
            "url": url,
            "description": ("Fictional benchmark role. Requires process mapping, stakeholder engagement, "
                            "reporting and continuous improvement. " * (1 + n % 3)),
            "posted": time.strftime("%Y-%m-%d", time.gmtime(base_ts - posted_days * 86400)),
            "track": "dream" if n % 4 else "stopgap",
        }
        scored = score.score_job(raw, prefs)
        scored["job_id"] = score.job_id(scored)
        scored["excluded"] = bool(n % 23 == 0) or bool(scored.get("excluded"))
        db.upsert_job(c, scored)
        if n % 40 == 0:
            duplicate_pairs.append((scored["job_id"], "bench-duplicate-{:04d}".format(n)))

    for canonical, duplicate in duplicate_pairs:
        db.upsert_job(c, {
            "job_id": duplicate,
            "source": "linkedin",
            "title": "Copy of benchmark role",
            "company": "Duplicate Listings",
            "location": "Bristol",
            "workstyle": "hybrid",
            "salary_min": 36000,
            "salary_max": 48000,
            "salary_text": "£36,000 - £48,000",
            "url": "https://bench.invalid/duplicate/" + duplicate,
            "description": "Fictional duplicate row",
            "posted": "2025-01-01",
            "track": "dream",
            "score": 50,
        })
        c.execute("UPDATE jobs SET duplicate_of=? WHERE job_id=?", (canonical, duplicate))
    c.commit()

    # Make total applications 50, retaining demo history and outcome mix.
    oc = outcomes.conn()
    app_count = oc.execute("SELECT count(*) FROM applications").fetchone()[0]
    extra_apps = max(0, 50 - app_count)
    open_ids = [r[0] for r in oc.execute(
        "SELECT job_id FROM jobs WHERE duplicate_of IS NULL AND excluded=0 AND coalesce(status,'new')!='applied' "
        "ORDER BY job_id LIMIT ?",
        (extra_apps,))]
    for i, jid in enumerate(open_ids):
        job = oc.execute("SELECT * FROM jobs WHERE job_id=?", (jid,)).fetchone()
        aid = db.log_application(oc, dict(job), method="company site", notes="demo benchmark", stage="applied")
        at = "{}T10:00:00".format(time.strftime("%Y-%m-%d", time.gmtime(base_ts - (i + 1) * 86400)))
        oc.execute("UPDATE applications SET applied_at=?, updated_at=? WHERE app_id=?", (at, at, aid))
        outcomes.log(oc, aid, "applied", at[:10], "benchmark", "bench-apply-{:03d}".format(i))
        if i % 7 == 0:
            outcomes.log(oc, aid, "interview", at[:10], "benchmark", "bench-int-{:03d}".format(i),
                         "Fictional benchmark interview")
        elif i % 3 == 0:
            outcomes.log(oc, aid, "screening", at[:10], "benchmark", "bench-screen-{:03d}".format(i),
                         "Fictional benchmark outcome")
        elif i % 5 == 0:
            outcomes.log(oc, aid, "rejected", at[:10], "benchmark", "bench-rej-{:03d}".format(i),
                         "Fictional benchmark decline")
    outcomes.enrich(oc)
    oc.commit()

    # 200 recent, realistic full-advert read records for the read chips, digest and insights.
    arc = advert_read.conn()
    read_ids = [r[0] for r in arc.execute(
        "SELECT job_id FROM jobs WHERE duplicate_of IS NULL ORDER BY job_id LIMIT 200")]
    gap_pool = (
        ["SQL", "Power BI", "PMO experience"],
        ["Prince2 certification", "SQL", "Stakeholder management"],
        ["Power BI", "Lean Six Sigma", "Agile delivery"],
        ["Python", "SQL", "Data modelling"],
    )
    for i, jid in enumerate(read_ids):
        read_at = "{}T12:00:00".format(time.strftime("%Y-%m-%d", time.gmtime(base_ts - (i % 30) * 86400)))
        gaps = gap_pool[i % len(gap_pool)]
        arc.execute(
            "INSERT OR REPLACE INTO advert_reads VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (jid, "ai", "benchmark", 35 + (i * 17) % 61,
             "Benchmark advert read; process mapping and stakeholder delivery",
             json.dumps(gaps), json.dumps([]), json.dumps([]),
             "£36,000 - £48,000", "hybrid", None, 50, 60, read_at),
        )
        if i < 50:
            arc.execute(
                "INSERT OR REPLACE INTO reviews VALUES (?,?,?,?,?,?)",
                (jid, 35 + (i * 17) % 61, "Benchmark advert read",
                 json.dumps(gaps), json.dumps(gaps[:2]), read_at),
            )
    arc.commit()

    # Add a daily 30-day run history, mixing source scans and other automations.
    ac = automation.conn()
    run_sources = ("daily_scan", "gmail", "reed", "indeed", "alerts")
    for day in range(30):
        for index, key in enumerate(run_sources):
            started = "{}T07:{:02d}:00".format(
                time.strftime("%Y-%m-%d", time.gmtime(base_ts - day * 86400)), index * 7)
            automation.log_run(
                ac, key, 10 + (day * 7 + index) % 51, (day + index) % 10,
                "Fictional deterministic benchmark history", "ok", "schedule", started, started,
            )

    total_jobs = c.execute("SELECT count(*) FROM jobs").fetchone()[0]
    total_apps = oc.execute("SELECT count(*) FROM applications").fetchone()[0]
    total_reads = arc.execute("SELECT count(*) FROM advert_reads").fetchone()[0]
    c.close()
    oc.close()
    arc.close()
    ac.close()
    return {
        "jobs": total_jobs,
        "applications": total_apps,
        "advert_reads": total_reads,
        "runs_added": 30 * len(run_sources),
    }


def percentile90(values):
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.9 * len(ordered)) - 1)]


def make_handler(app, profile_state):
    class BenchHandler(app.Handler):
        def do_GET(self):
            QueryCounter.local.count = 0
            QueryCounter.local.enabled = True
            route = self.path.split("?", 1)[0]
            profiler = None
            if profile_state["active"] and route == profile_state["route"]:
                profiler = cProfile.Profile()
                profiler.enable()
            try:
                super().do_GET()
            finally:
                if profiler is not None:
                    profiler.disable()
                    profile_state["profiler"] = profiler
                    profile_state["done"].set()
                QueryCounter.local.enabled = False
                if not profile_state["active"]:
                    with QueryCounter.counts_lock:
                        QueryCounter.request_counts.setdefault(self.path, []).append(QueryCounter.local.count)

    return BenchHandler


def fetch(port, route):
    url = "http://127.0.0.1:{}{}".format(port, route)
    request = urllib.request.Request(url, headers={"Host": "127.0.0.1:{}".format(port)})
    start = time.perf_counter()
    with urllib.request.urlopen(request, timeout=90) as response:
        body = response.read()
        status = response.status
    elapsed = (time.perf_counter() - start) * 1000
    return elapsed, len(body), status


def run_benchmark(home: Path, profile_page=None, profile_out=None):
    os.environ["JOBHUNT_HOME"] = str(home)
    if str(ROOT / "src") not in sys.path:
        sys.path.insert(0, str(ROOT / "src"))
    install_query_counter()
    QueryCounter.request_counts.clear()
    from jobhunt import app
    from http.server import ThreadingHTTPServer

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    app.PORT = port
    profile_state = {"active": False, "route": profile_page, "profiler": None, "done": threading.Event()}
    handler = make_handler(app, profile_state)
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    routes = [
        "/", "/jobs", "/pipeline", "/automations", "/insights", "/track-record",
        "/profile", "/alerts-setup",
    ]
    if importlib.util.find_spec("jobhunt.commute") is not None:
        routes.append("/commute")
    endpoints = routes + ["/state", "/apply-queue/section", "/tasks", "/trust"]

    conn = _SQLITE_CONNECT_ORIG(str(home / "data" / "jobs.db"))
    row = conn.execute("SELECT job_id FROM jobs LIMIT 1").fetchone()
    conn.close()
    if row:
        endpoints.append("/profile/job/" + str(row[0]))

    # Include template preview if templates are installed in this environment.
    try:
        _, _, st = fetch(port, "/profile/template-preview?t=clean&p=slate")
        if st == 200:
            endpoints.append("/profile/template-preview?t=clean&p=slate")
    except Exception:
        pass

    results = {}
    try:
        fetch(port, "/")  # one warm-up request, excluded from measurements
        QueryCounter.request_counts.clear()
        for route in endpoints:
            samples, sizes = [], []
            for _ in range(5):
                elapsed, size, status = fetch(port, route)
                if status != 200:
                    raise RuntimeError("{} returned HTTP {}".format(route, status))
                samples.append(elapsed)
                sizes.append(size)
            sql_counts = QueryCounter.request_counts.get(route, [])[-5:]
            results[route] = {
                "median_ms": round(statistics.median(samples), 2),
                "p90_ms": round(percentile90(samples), 2),
                "median_bytes": int(statistics.median(sizes)),
                "median_sql": int(statistics.median(sql_counts)) if sql_counts else 0,
                "samples_ms": [round(value, 2) for value in samples],
                "samples_bytes": sizes,
                "sql_queries_per_request": sql_counts,
                "kind": ("json" if route in ("/state", "/tasks", "/trust") or route.startswith("/profile/job/")
                         else "html"),
            }
        if profile_page and profile_out:
            profile_state["done"].clear()
            profile_state["active"] = True
            fetch(port, profile_page)
            profile_state["done"].wait(timeout=10)
            profile_state["active"] = False
            profiler = profile_state["profiler"]
            if profiler is not None:
                stats_io = io.StringIO()
                pstats.Stats(profiler, stream=stats_io).sort_stats("cumulative").print_stats(25)
                Path(profile_out).parent.mkdir(parents=True, exist_ok=True)
                Path(profile_out).write_text(stats_io.getvalue(), encoding="utf-8")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        for conn in list(QueryCounter.open_conns):
            try:
                conn.close()
            except Exception:
                pass
        gc.collect()
    return results


def render_table(fixture, results):
    lines = [
        "Dataset: {} jobs, {} applications, {} advert_reads, {} synthetic runs (seed 710).".format(
            fixture["jobs"], fixture["applications"], fixture["advert_reads"], fixture["runs_added"]),
        "",
        "| Route | Kind | Median (ms) | p90 (ms) | Payload (bytes) | SQL queries/req |",
        "| --- | --- | ---: | ---: | ---: | ---: |",
    ]
    for route, entry in results.items():
        lines.append("| `{}` | {} | {:.2f} | {:.2f} | {:,} | {} |".format(
            route, entry["kind"], entry["median_ms"], entry["p90_ms"],
            entry["median_bytes"], entry["median_sql"]))
    return "\n".join(lines)


def update_results_md(md_path: Path, fixture, results):
    start_mark = "<!-- BENCH_TABLE_START -->"
    end_mark = "<!-- BENCH_TABLE_END -->"
    table_block = "{}\n{}\n{}".format(start_mark, render_table(fixture, results), end_mark)
    if md_path.exists():
        text = md_path.read_text(encoding="utf-8")
        if start_mark in text and end_mark in text:
            pre = text.split(start_mark, 1)[0]
            post = text.split(end_mark, 1)[1]
            md_path.write_text(pre + table_block + post, encoding="utf-8")
            return
    content = "# Legwork Dashboard Performance Results\n\n## Latest Benchmark\n\n{}\n".format(table_block)
    md_path.write_text(content, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile-page", help="profile one page route, e.g. /")
    parser.add_argument("--profile-out", help="profile report output file")
    parser.add_argument("--results-dir", default=str(ROOT / "perf"), help="directory for benchmark results")
    parser.add_argument("--no-md", action="store_true", help="do not update perf/RESULTS.md")
    args = parser.parse_args()
    results_dir = Path(args.results_dir)
    results_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="jobhunt-perf-") as temp_dir:
        home = Path(temp_dir) / "scratch-home"
        env = os.environ.copy()
        env["JOBHUNT_HOME"] = str(home)
        env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
        subprocess.run(
            [sys.executable, "-m", "jobhunt", "demo", "--no-serve", "--home", str(home)],
            cwd=str(ROOT), env=env, check=True, stdout=subprocess.DEVNULL,
        )
        fixture = synthesize(home)
        profile_out = Path(args.profile_out) if args.profile_out else None
        results = run_benchmark(home, args.profile_page, str(profile_out) if profile_out else None)
        payload = {"fixture": fixture, "routes": results, "seed": 710}
        (results_dir / "results.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
        if not args.no_md:
            update_results_md(results_dir / "RESULTS.md", fixture, results)
        print("Scratch dataset: {} jobs, {} applications, {} reads; added {} runs".format(
            fixture["jobs"], fixture["applications"], fixture["advert_reads"], fixture["runs_added"]))
        for route, entry in results.items():
            print("{:<42} median {:>8.2f} ms  p90 {:>8.2f} ms  bytes {:>9d}  sql {:>4d}".format(
                route, entry["median_ms"], entry["p90_ms"], entry["median_bytes"], entry["median_sql"]))
        print("Results: {}".format(results_dir / "results.json"))


if __name__ == "__main__":
    main()
