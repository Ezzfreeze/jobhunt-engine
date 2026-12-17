# Browser onboarding TDD evidence

Source brief: `C:\Users\danie\Desktop\JobHunt\BRIEF_onboarding.md` (provided by the project owner; the implementation intentionally follows its Python 3.10 and local-data constraints).

## Journeys

- As a new user, I can complete a resumable, local browser setup and land on Today with a profile created through the same `wizard.build_prefs` builder as CLI setup.
- As a user, I can supply a CV through the existing profile upload / grounded diff path and explicitly approve additions; the wizard itself does not directly write CV facts.
- As a user, I can choose a local AI, API key, or no AI without persisting the key in profile settings, the wizard draft, or the response.
- As a user, I can pair the browser extension with an expiring, one-use code and an explicit extension confirmation instead of copying a bearer token; manual token pairing remains a fallback.
- As an extension publisher, I can create separate Chrome, Edge, Firefox, and Opera packages with store documentation, while Safari remains explicitly out of scope.

## RED / GREEN evidence

| Behavior | RED evidence | GREEN evidence | Guarantees |
| --- | --- | --- | --- |
| Welcome wizard validation, save/draft, no key persistence, and first-run redirect | `dcad27a` test checkpoint; `python -m pytest tests/test_welcome.py -q` initially failed because `welcome_page` and the redirect did not exist (7 failures; missing module was the intended RED). | `python -m pytest tests/test_welcome.py tests/test_native_messaging.py tests/test_browser_bridge.py tests/test_installer.py tests/test_setup_wizard.py tests/test_dispatch.py tests/test_cv_studio.py -q` — 122 passed. | Required fields and custom family titles validate; each validated step stores a sanitized draft for reload-resume; finish uses `wizard.build_prefs`, snapshots, starts a first scan and removes the draft; API key stays outside prefs/page/draft/response; no-pref dashboard routes to `/welcome`. |
| Pairing code and native host constraints | Added tests in `tests/test_welcome.py` and `tests/test_native_messaging.py` after the first RED checkpoint. | Same focused command — 122 passed. | Pairing code is 128-bit random and single-use, expires in 120s, and rejects wrong origins/clients; native host answers only hello and uses a loopback URL. |
| Store archives/manifests | Extension build test added/extended by independent implementation. | `pytest tests/test_browser_bridge.py` passed in the packaging workstream; final combined focused run passed. | Four target archives contain intended files/manifests and store guide covers privacy/listing requirements. |
| Python 3.10 syntax/runtime compatibility | N/A | `C:\Users\danie\dev\legwork-wt\_py310\Scripts\python.exe -m compileall -q src tests` — passed (exit 0). | Production and tests compile under Python 3.10. |

## Coverage and known gaps

- Full suite `python -m pytest -q` completed: **786 passed, 2 failed** in 2195.27s. The failures were `tests/test_cv_studio.py::test_studio_http_flow` and `tests/test_dispatch.py::test_trust_endpoint_and_kick_action`; both were caused by the new no-preferences redirect intercepting their preview/trust routes. The preview and `/trust` exemptions were added. The affected suites now pass together (122 passed); a full-suite rerun after those fixes was stopped before completion, so the final full-suite result is not established.
- No aggregate coverage run was completed. New branch coverage is focused, not 80% globally.
- An isolated Chromium run at `127.0.0.1:8799` with a `%TEMP%` home captured and visually inspected all seven wizard steps plus the paired-state screen at `C:\Users\danie\dev\legwork-wt\_logs\onboarding_step_1.png` through `onboarding_step_7.png` and `onboarding_connected.png` (1280×800). The connection screenshot uses the local pairing confirmation UI with a synthetic connected-state message; it does not exercise a real installed extension.
- Native messaging registration is implemented for the listed browsers, but Windows registry paths and OS/browser activation were not exercised in this environment. macOS/Linux host path registration and native handshake were not runtime-tested. Test registration is redirected under fake `LEGWORK_HOME`; outside pytest registration writes the user browser locations.
- AI CLI choices are detected on PATH and saved as the routing provider; verify the CLI-provider wizard path in an actual browser before release. API-key storage uses the existing Windows HKCU environment behavior; non-Windows persistence follows the existing provider helper's process-only behavior.
- Alert-email input stores the alias as `alerts.plus_address`; it does not create job-board accounts/alerts. Browser CV upload uses the existing Profile proposal workflow, so profile CV changes are not saved without the existing approval click.
- Browser pairing depends on extension messaging / Firefox content-script behavior; it has source tests and package inclusion coverage but no live installed-extension confirmation test.
- The first-run wizard scan is started asynchronously via `tools.run_pipeline(harvest=True)`. Harvest remains subject to the existing JobSpy opt-in and configured source availability.

## Merge evidence

TDD RED checkpoint: `dcad27a` (`test: add failing browser onboarding contract`). GREEN implementation was not committed separately. No push was performed. Full-suite, live-browser, screenshots, and runtime native-messaging verification remain outstanding.
