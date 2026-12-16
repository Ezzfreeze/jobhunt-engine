# Fast advert reading — TDD evidence

Source: `C:\Users\danie\Desktop\Legwork\BRIEF_fast_reads.md`, implemented against section 4 of `POLISH_AUDIT_2026-12-15.md` with the brief's newer caps, existing dashboard host, and reports.

## Journeys and test guarantees

| Journey / guarantee | Test target | Result |
|---|---|---|
| Adzuna redirect/meta-refresh destinations are resolved without JavaScript execution; embedded descriptions work | `tests/test_advert_read.py` Adzuna cases | PASS |
| LinkedIn numeric IDs, guest HTML, apply URL extraction, 429/login-wall stop and cap/disable behavior | `tests/test_advert_read.py` LinkedIn cases | PASS |
| A paired extension opens background tabs, waits for load, reads visible text, closes only its own tabs, respects caps/failures and sends full text through normal grounded AI | `tests/test_advert_read.py` companion cases; `tests/test_browser_bridge.py` close protection | PASS |
| Dashboard-hosted extension routes reject missing/bad bearer tokens, non-loopback clients and non-extension origins | `tests/test_browser_bridge.py::test_dashboard_handler_serves_ext_routes_with_token_loopback_and_origin_checks` | PASS |
| Automations displays a companion card while leaving the pairing token out of HTML until click-time action | `tests/test_browser_bridge.py::test_dashboard_only_exposes_companion_token_after_click_action`; `tests/test_ai_providers.py::test_automations_four_tabs_and_email_provider_cards` | PASS |
| Coverage classifies unread Adzuna work to companion only when paired and active | `tests/test_morning_coverage.py::test_coverage_labels_adzuna_companion_route_only_when_connected` | PASS |

The focused test suite was run first with six RED failures after adding cases for missing redirect result fields/parsers, LinkedIn guest handling, companion handling, and route integration; after implementation it was green.

## Validation

- Focused relevant tests on Python 3.12: **87 passed** (`python -m pytest tests/test_advert_read.py tests/test_browser_bridge.py tests/test_morning_coverage.py tests/test_ai_providers.py -q`).
- Focused relevant tests on Python 3.10: **87 passed** (same command using `_py310` interpreter).
- Python 3.10 compile check: `python.exe -m compileall -q src tests` — passed.
- `git diff --check` — passed.
- One independent full Python 3.12 run on this machine reported **726 passed in 452.34s**; it ran concurrently with this work and predates the last tiny follow-up adjustments.
- The full-suite attempts launched for this work exceeded the background task time limit during collection/progress at 29%; final full Python 3.10 verification remains pending. The independent 3.12 run is noted above but predates final follow-up changes.
- Dashboard demo smoke test on 127.0.0.1:8794 with a fresh temp home: `/ext/status` without token returned **401**, with that demo home's token returned **200**; Automations returned **200**, HTML did not contain the token. Screenshot `C:\Users\danie\dev\legwork-wt\_logs\fastreads_companion.png` was captured and inspected; Browser companion card renders (unpaired status, token-copy button, pause switch).
- Manual polite LinkedIn guest check: public job `4015281508`, HTTP **200**, parser extracted **5,903** description characters, no login wall; no apply link was detected in this response.
- Manual polite Adzuna check: public job details URL `https://www.adzuna.co.uk/jobs/details/5688946602`; blocked at robots.txt (`status=blocked`), so no live redirect or employer page was confirmed.

## Known limits / implementation notes

- Browser companion closes tabs opened through its tracked open-tab action; unknown/unowned IDs are refused by both extension and Python bridge.
- `/ext/*` is served on the existing dashboard server and checked for loopback client, bearer token using constant-time comparison, extension-origin CORS, and body size cap. Password/submit protections remain in place.
- No commits or pushes were made in this evidence run.
