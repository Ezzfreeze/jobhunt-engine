# Legwork Dashboard Performance Results

## Latest Benchmark

<!-- BENCH_TABLE_START -->
Dataset: 1024 jobs, 50 applications, 200 advert_reads, 150 synthetic runs (seed 710).

| Route | Kind | Median (ms) | p90 (ms) | Payload (bytes) | SQL queries/req |
| --- | --- | ---: | ---: | ---: | ---: |
| `/` | html | 178.85 | 217.26 | 1,568,273 | 146 |
| `/jobs` | html | 162.41 | 177.24 | 1,568,273 | 146 |
| `/pipeline` | html | 167.41 | 170.52 | 1,568,273 | 146 |
| `/automations` | html | 40.72 | 45.16 | 87,195 | 41 |
| `/insights` | html | 40.56 | 48.42 | 31,250 | 50 |
| `/track-record` | html | 24.66 | 33.68 | 33,479 | 39 |
| `/profile` | html | 47.97 | 52.57 | 62,797 | 93 |
| `/alerts-setup` | html | 26.57 | 48.56 | 50,900 | 37 |
| `/state` | json | 42.94 | 47.20 | 428,986 | 24 |
| `/apply-queue/section` | html | 7.72 | 9.27 | 28 | 20 |
| `/tasks` | json | 5.29 | 5.66 | 2 | 10 |
| `/trust` | json | 9.45 | 26.61 | 18 | 9 |
| `/profile/job/001977b53bcfa368` | json | 5.52 | 5.70 | 54 | 9 |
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
