# Legwork Dashboard Performance Results

## Latest Benchmark

<!-- BENCH_TABLE_START -->
Dataset: 1024 jobs, 50 applications, 200 advert_reads, 150 synthetic runs (seed 710).

| Route | Kind | Median (ms) | p90 (ms) | Payload (bytes) | SQL queries/req |
| --- | --- | ---: | ---: | ---: | ---: |
| `/` | html | 367.51 | 392.77 | 1,568,273 | 159 |
| `/jobs` | html | 428.10 | 442.49 | 1,568,273 | 159 |
| `/pipeline` | html | 366.22 | 397.30 | 1,568,273 | 159 |
| `/automations` | html | 51.84 | 61.16 | 87,195 | 41 |
| `/insights` | html | 49.08 | 56.71 | 31,250 | 50 |
| `/track-record` | html | 63.14 | 91.57 | 33,479 | 52 |
| `/profile` | html | 48.23 | 59.42 | 62,797 | 93 |
| `/alerts-setup` | html | 22.19 | 36.33 | 50,900 | 37 |
| `/state` | json | 36.88 | 48.29 | 428,986 | 24 |
| `/apply-queue/section` | html | 9.12 | 10.03 | 28 | 20 |
| `/tasks` | json | 5.64 | 26.28 | 2 | 10 |
| `/trust` | json | 11.42 | 12.58 | 18 | 9 |
| `/profile/job/001977b53bcfa368` | json | 7.22 | 30.21 | 54 | 9 |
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
