# Legwork Dashboard Performance Results

## Latest Benchmark

<!-- BENCH_TABLE_START -->
Dataset: 1024 jobs, 50 applications, 200 advert_reads, 150 synthetic runs (seed 710).

| Route | Kind | Median (ms) | p90 (ms) | Payload (bytes) | SQL queries/req |
| --- | --- | ---: | ---: | ---: | ---: |
| `/` | html | 91.12 | 95.20 | 1,357,126 | 50 |
| `/jobs` | html | 68.76 | 89.90 | 1,357,126 | 50 |
| `/pipeline` | html | 71.60 | 81.90 | 1,357,126 | 50 |
| `/automations` | html | 27.37 | 30.32 | 69,647 | 21 |
| `/insights` | html | 14.32 | 16.46 | 13,702 | 14 |
| `/track-record` | html | 14.84 | 20.19 | 15,931 | 12 |
| `/profile` | html | 20.58 | 37.84 | 45,249 | 15 |
| `/alerts-setup` | html | 14.26 | 21.92 | 33,352 | 10 |
| `/state` | json | 18.96 | 21.49 | 370,541 | 8 |
| `/apply-queue/section` | html | 4.44 | 5.24 | 28 | 4 |
| `/tasks` | json | 4.63 | 13.21 | 2 | 2 |
| `/trust` | json | 5.06 | 5.59 | 18 | 1 |
| `/profile/job/001977b53bcfa368` | json | 4.04 | 4.22 | 54 | 1 |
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

### Iteration 4 — Specialize track_record predict, deduplicate SVGs, lazy-load descriptions, slim /state, skip no-op enrich writes

- **Profile**: `perf/profile_today_4.txt`
- **Changes**:
  - `track_record.py`: add `_job_factor_keys()` extracting only factor prefixes active in the model (skipping unused features and eliminating 382 redundant `rescore_db.prior_read()` / `json.loads(reasons_json)` calls per request).
  - `jobs_page.py`, `apply_queue_page.py`: replace repeated inline row SVG paths with a single hidden `<symbol>` sprite + `<use href="#jh-i-..."/>`; pre-compile regexes, hoist loop imports, compute `compact_pay`/`_pay_num` once per job; replace `ui.e` lambda with fast `def e(s)`; fast-path `dupes.also_on()` when `also_json` is empty.
  - `studio.py`, `resources/studio.js`, `app.py`: inline job descriptions only for the top 20 roles in `studio-data` and lazy-load remaining descriptions via `GET /job-desc/<job_id>` on demand; add `load_scored_light()` for `/state` (no descriptions or JSON-parsed breakdowns) and fast-path `hydrate()` for empty/`[]`/`{}` JSON columns.
  - `outcomes.py`, `profile.py`, `app.py`: scope `outcomes.enrich()` to applied jobs and skip no-op `UPDATE`/`commit()` calls on GET `/profile` and `/stats`; close `outcomes` connections cleanly.
- **Before -> After (median ms / bytes / SQL)**:
  - `/`: `153.59 ms` -> `131.22 ms` (-90.6% vs baseline; `1,568 KB` -> `1,400 KB`)
  - `/jobs`: `153.05 ms` -> `90.06 ms` (-92.5% vs baseline)
  - `/pipeline`: `152.87 ms` -> `99.33 ms` (-91.7% vs baseline)
  - `/profile`: `39.76 ms` (65 SQL) -> `23.72 ms` (15 SQL)
  - `/state`: `36.35 ms` (429 KB) -> `17.67 ms` (371 KB, -98.5% vs baseline)
- **Tests**: full pytest suite `543 passed`.

### Iteration 5 — ai_session caching, versioned static CSS/JS assets, front-end feel wins, and cache invalidation tests

- **Profile**: `perf/profile_today_5.txt`
- **Changes**:
  - `ai_session.py`, `app.py`: cache `claude_config()` reads via `paths.read_json_cached()`; short-circuit `needs_trust_step()` when already trusted before querying SQLite, and reuse the request DB connection.
  - `ui.py`, `app.py`, `studio.py`: extract shared `ui.CSS + studio_theme.CSS`, `chat_panel.CSS`/`JS`, and `studio.css`/`studio.js` into content-hashed `/assets/*?v=<sha8>` endpoints (`Cache-Control: public, max-age=31536000, immutable`), removing 17.6–42 KB of repeated inline CSS/JS per page load and deferring non-critical JS (`defer` on `/assets/chat.js` and `/assets/studio.js`); compress CSS safely without altering selectors or `calc()`.
  - `resources/studio.css`, `apply_queue_page.py`, `profile_page.py`: reserve `min-height` on Today's hydrated/async cards (`.coastal`, `#jh-date`, `#jh-summary`, `#top-roles`, `#next-actions`, `#totals`, `#aq-ready`) to prevent CLS; skip redundant immediate `/apply-queue/section` fetch on Today when nothing is busy; add `loading="lazy"` to the below-the-fold template preview `<iframe>`.
  - `tests/test_perf_caches.py`: 12 tests proving cache hits, mutation isolation, and immediate invalidation across all added caches (`paths`, `score`/`profile`/`tools`, `cover_letter`, `db.schema_ready` + 4 indexes, `track_record`, `holdback`, `ai_session`, `interview_prep`, `automation.scheduler`, `outcomes.enrich`, `/assets/*`, `/job-desc/<id>`).
- **Before -> After (median ms / bytes)**:
  - `/`: `131.22 ms` (`1,400 KB`) -> `91.12 ms` (`1,357 KB`)
  - `/jobs`: `90.06 ms` -> `68.76 ms`
  - `/pipeline`: `99.33 ms` -> `71.60 ms`
  - `/automations`: `46.98 ms` (`87.2 KB`) -> `27.37 ms` (`69.6 KB`)
  - `/insights`: `14.94 ms` (`31.3 KB`) -> `14.32 ms` (`13.7 KB`)
  - `/track-record`: `14.89 ms` (`33.5 KB`) -> `14.84 ms` (`15.9 KB`)
  - `/profile`: `23.72 ms` (`62.8 KB`) -> `20.58 ms` (`45.2 KB`)
  - `/alerts-setup`: `14.26 ms` (`50.9 KB`) -> `14.26 ms` (`33.4 KB`)
- **Tests**: full pytest suite `555 passed` (including 12 new cache invalidation tests).

## Overall Before vs After Summary

| Route | Baseline Median (ms) | Final Median (ms) | Final p90 (ms) | Speedup | Baseline Bytes | Final Bytes | Baseline SQL | Final SQL |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `/` | 1,397.31 | 91.12 | 95.20 | 15.3x | 1,568,273 | 1,357,126 | 159 | 50 |
| `/jobs` | 1,193.35 | 68.76 | 89.90 | 17.4x | 1,568,273 | 1,357,126 | 159 | 50 |
| `/pipeline` | 1,201.18 | 71.60 | 81.90 | 16.8x | 1,568,273 | 1,357,126 | 159 | 50 |
| `/automations` | 47.32 | 27.37 | 30.32 | 1.7x | 87,195 | 69,647 | 41 | 21 |
| `/insights` | 41.84 | 14.32 | 16.46 | 2.9x | 31,250 | 13,702 | 50 | 14 |
| `/track-record` | 64.45 | 14.84 | 20.19 | 4.3x | 33,479 | 15,931 | 52 | 12 |
| `/profile` | 59.69 | 20.58 | 37.84 | 2.9x | 62,797 | 45,249 | 93 | 15 |
| `/alerts-setup` | 31.99 | 14.26 | 21.92 | 2.2x | 50,900 | 33,352 | 37 | 10 |
| `/state` | 1,145.50 | 18.96 | 21.49 | 60.4x | 428,986 | 370,541 | 24 | 8 |
| `/apply-queue/section` | 11.27 | 4.44 | 5.24 | 2.5x | 28 | 28 | 20 | 4 |
| `/tasks` | 6.64 | 4.63 | 13.21 | 1.4x | 2 | 2 | 10 | 2 |
| `/trust` | 10.39 | 5.06 | 5.59 | 2.1x | 18 | 18 | 9 | 1 |
| `/profile/job/<id>` | 7.81 | 4.04 | 4.22 | 1.9x | 54 | 54 | 9 | 1 |
