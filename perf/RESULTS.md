# Legwork Dashboard Performance Results

## Latest Benchmark

<!-- BENCH_TABLE_START -->
Dataset: 1024 jobs, 50 applications, 200 advert_reads, 150 synthetic runs (seed 710).

| Route | Kind | Median (ms) | p90 (ms) | Payload (bytes) | SQL queries/req |
| --- | --- | ---: | ---: | ---: | ---: |
| `/` | html | 153.59 | 184.82 | 1,568,273 | 49 |
| `/jobs` | html | 153.05 | 201.19 | 1,568,273 | 49 |
| `/pipeline` | html | 152.87 | 171.64 | 1,568,273 | 49 |
| `/automations` | html | 45.15 | 71.16 | 87,195 | 20 |
| `/insights` | html | 15.67 | 21.46 | 31,250 | 14 |
| `/track-record` | html | 14.42 | 14.53 | 33,479 | 12 |
| `/profile` | html | 39.76 | 42.02 | 62,797 | 65 |
| `/alerts-setup` | html | 18.20 | 30.10 | 50,900 | 10 |
| `/state` | json | 36.35 | 47.92 | 428,986 | 8 |
| `/apply-queue/section` | html | 6.72 | 9.12 | 28 | 4 |
| `/tasks` | json | 8.26 | 24.04 | 2 | 2 |
| `/trust` | json | 7.53 | 9.52 | 18 | 1 |
| `/profile/job/001977b53bcfa368` | json | 5.23 | 6.19 | 54 | 1 |
<!-- BENCH_TABLE_END -->

## Iteration Log

### Baseline (Iteration 0)

- Profile saved to `perf/profile_today_0.txt` (`/` = 1,397.31 ms median, 1,525.79 ms p90, 1,568,273 bytes, 159 SQL queries; `/state` = 1,145.50 ms median, 428,986 bytes, 24 SQL queries).
- Top hotspots from cProfile (`/`):
  1. `app.build_state` -> `app.cv_path` (382x) + `cover_letter.state` (382x): calls `paths._d` -> `mkdir` **1,662 times** (0.525s), `nt.stat` **2,809 times** (0.264s), and reloads+JSON-parses `preferences.json` (391x) and `cv_content.json` (382x) per single request.
  2. `track_record.predict` -> `extract_features` called 382x per request (~0.279s).
  3. `jobs_page.build` (~0.187s), 1.57 MB HTML payload, 159 SQL queries per `/` request.

### Iteration 1 — Eliminate per-job filesystem & JSON churn

- **Profile**: `perf/profile_today_1.txt`
- **Changes**:
  - `paths.py`: skip `mkdir(parents=True)` when directory already exists (`os.path.isdir`), and add thread-safe, racy-safe (50 ms guard) mtime+size+inode caches (`read_json_cached`, `read_text_cached`, `read_bytes_cached`, `invalidate_file_cache`).
  - `score.py`, `cvbuild.py`, `studio.py`, `app.py`: route `load_prefs()`, `load_content()`, and static resources (`studio.css`, `studio.js`, `coast.svg`, `brand/*.svg`) through cached readers; invalidate on writes in `profile.py`, `tools.py`, and `cover_letter.py`.
  - `app.py`, `cover_letter.py`: hoist `cv_dir`, stems, and a single `os.listdir(cv_dir)` outside the 382-job loop in `build_state()`, avoiding 1,662 `mkdir` calls, 2,809 `stat` calls, and 773 `json.load` calls per request.
- **Before -> After (median ms)**:
  - `/`: `1,397.31` -> `367.51` (-73.7%)
  - `/jobs`: `1,193.35` -> `428.10` (-64.1%)
  - `/pipeline`: `1,201.18` -> `366.22` (-69.5%)
  - `/state`: `1,145.50` -> `36.88` (-96.8%)
- **Tests**: full pytest suite `543 passed`.

### Iteration 2 — Optimize track_record predictions/cache & interview_prep scan

- **Profile**: `perf/profile_today_2.txt`
- **Changes**:
  - `track_record.py`: cache optional sibling module probes (`commute`, `holdback`) while still honouring `sys.modules` overrides, eliminating 382 failed `importlib.find_spec` filesystem searches per request; add `predict_many()` sharing calibration setup and skipping unused feature groups (or skipping `extract_features()` entirely when no factors are active).
  - `track_record.py`: scope `_collect_records()` and `_data_signature()` queries on `jobs`/`reviews`/`advert_reads` to `job_id IN (SELECT job_id FROM applications WHERE job_id IS NOT NULL)`; add a racy-safe (50 ms guard) DB-stat+`data_version`+prefs-keyed in-memory cache in `load_model()` (bypassed for `:memory:`, `force=True`, or uncommitted changes on `c`; cleared on `save_model()`).
  - `app.py`: switch `/` to `track_record.predict_many()`.
  - `interview_prep.py`: guard `prep_dir()` with `os.path.isdir`, scan `prep_dir()` once in `status_for_apps()`, and read existing packs via `paths.read_json_cached` (invalidated in `save_pack()`).
- **Before -> After (median ms)**:
  - `/`: `367.51` -> `178.85` (-51.3%; -87.2% vs baseline)
  - `/jobs`: `428.10` -> `162.41` (-62.1%; -86.4% vs baseline)
  - `/pipeline`: `366.22` -> `167.41` (-54.3%; -86.1% vs baseline)
  - `/track-record`: `63.14` -> `24.66` (-60.9%; -61.7% vs baseline)
- **Tests**: full pytest suite `543 passed`.

### Iteration 3 — SQLite indexes, schema-init caching, holdback/digest/scheduler caching & connection reuse

- **Profile**: `perf/profile_today_3.txt`
- **Changes**:
  - `db.py`, `advert_read.py`, `outcomes.py`, `automation.py`, `apply_queue.py`, `track_record.py`: add missing indexes `idx_jobs_board(status, excluded, duplicate_of, score)`, `idx_advert_reads_job_at(job_id, read_at)`, `idx_app_events_app(app_id)`, and `idx_runs_auto_at(automation, started_at)`; guard repeat DDL with `db.schema_ready()` keyed on `(tag, abs_path, st_ino, st_ctime_ns, PRAGMA schema_version)` (always bypassed for `:memory:` DBs); add shared `db.db_stat_sig()` helper.
  - `app.py`, `jobs_page.py`, `studio.py`, `insights_page.py`, `apply_queue_page.py`: reuse and close the per-request SQLite connection cleanly in `finally:`; skip redundant `advert_read.coverage()` in `shell_ctx` via `automation.snapshot(conn, include_coverage=False)`.
  - `advert_read.py`, `digest.py`: filter legacy reviewed rows in SQL (`WHERE reasons_json LIKE '%read full advert%'`); deduplicate `_read_rows()` and share one connection in `digest.summary()`.
  - `holdback.py`: pre-compile theme regexes, compute `cv_lines()` once per `insights()` call, and add racy-safe (50 ms guard) DB-stat + CV-stat + prefs-digest + TTL cache (bypassed for AI wording or custom providers).
  - `automation.py`: group runs in O(N), call `scheduler()` once per snapshot, fix `.seconds` -> `.total_seconds()`, and make `scheduler()` stale-while-revalidate (5 min TTL, async refresh thread) so page loads never stall on `schtasks`/`powershell`.
  - `tests/test_dupes.py`: drop `idx_jobs_board` before simulating a pre-migration DB with `DROP COLUMN duplicate_of`, and assert `idx_jobs_board` is recreated on migration.
- **Before -> After (median ms / SQL queries)**:
  - `/`: `178.85 ms` (146 SQL) -> `153.59 ms` (49 SQL)
  - `/jobs`: `162.41 ms` (146 SQL) -> `153.05 ms` (49 SQL)
  - `/pipeline`: `167.41 ms` (146 SQL) -> `152.87 ms` (49 SQL)
  - `/insights`: `40.56 ms` (50 SQL) -> `15.67 ms` (14 SQL)
  - `/track-record`: `24.66 ms` (39 SQL) -> `14.42 ms` (12 SQL)
  - `/state`: `42.94 ms` (24 SQL) -> `36.35 ms` (8 SQL)
- **Tests**: full pytest suite `543 passed` (after `test_dupes.py` index drop fix).
