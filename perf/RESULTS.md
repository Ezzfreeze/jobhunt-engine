# Legwork Dashboard Performance Results

## Latest Benchmark

<!-- BENCH_TABLE_START -->
Dataset: 1024 jobs, 50 applications, 200 advert_reads, 150 synthetic runs (seed 710).

| Route | Kind | Median (ms) | p90 (ms) | Payload (bytes) | SQL queries/req |
| --- | --- | ---: | ---: | ---: | ---: |
| `/` | html | 1397.31 | 1525.79 | 1,568,273 | 159 |
| `/jobs` | html | 1193.35 | 1235.84 | 1,568,273 | 159 |
| `/pipeline` | html | 1201.18 | 1466.70 | 1,568,273 | 159 |
| `/automations` | html | 47.32 | 50.27 | 87,195 | 41 |
| `/insights` | html | 41.84 | 47.98 | 31,250 | 50 |
| `/track-record` | html | 64.45 | 74.25 | 33,479 | 52 |
| `/profile` | html | 59.69 | 72.49 | 62,797 | 93 |
| `/alerts-setup` | html | 31.99 | 53.59 | 50,900 | 37 |
| `/state` | json | 1145.50 | 1187.89 | 428,986 | 24 |
| `/apply-queue/section` | html | 11.27 | 13.42 | 28 | 20 |
| `/tasks` | json | 6.64 | 7.41 | 2 | 10 |
| `/trust` | json | 10.39 | 27.80 | 18 | 9 |
| `/profile/job/001977b53bcfa368` | json | 7.81 | 8.52 | 54 | 9 |
<!-- BENCH_TABLE_END -->

## Iteration Log

### Baseline (Iteration 0)

- Profile saved to `perf/profile_today_0.txt` (`/` = 1,397.31 ms median, 1,525.79 ms p90, 1,568,273 bytes, 159 SQL queries; `/state` = 1,145.50 ms median, 428,986 bytes, 24 SQL queries).
- Top hotspots from cProfile (`/`):
  1. `app.build_state` -> `app.cv_path` (382x) + `cover_letter.state` (382x): calls `paths._d` -> `mkdir` **1,662 times** (0.525s), `nt.stat` **2,809 times** (0.264s), and reloads+JSON-parses `preferences.json` (391x) and `cv_content.json` (382x) per single request.
  2. `track_record.predict` -> `extract_features` called 382x per request (~0.279s).
  3. `jobs_page.build` (~0.187s), 1.57 MB HTML payload, 159 SQL queries per `/` request.
