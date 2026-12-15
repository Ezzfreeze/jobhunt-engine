# Public Hosted Demo Plan (Hugging Face Spaces · Docker)

> **Status:** Planned — deliberately deferred until the UI polish and **one-touch installer** are ready, so the live demo honestly matches the exact experience a new user gets when they install Legwork locally.

## Goal
Let prospective users click through a live, zero-install preview of Legwork (seeded with the fictional **Alex Morgan** workspace from `jobhunt demo`) in under 30 seconds, with a clear path to download/run the one-touch installer locally.

---

## Launch-Readiness Gate (Prerequisites before going live)
1. **UI parity:** Core tabs (Today, Discover, Pipeline, CV Studio, Cover Letter, Prep, Automations, Profile) have passed visual/mobile audit so the live demo represents the real shipping build.
2. **One-touch installer ready:** Download / install link in the demo banner points to a genuinely frictionless local install (e.g. Windows `.exe` / `.msi` or single-line installer script), not a multi-step developer setup.
3. **Zero real data verified:** Automated check confirms only `jobhunt demo` (Alex Morgan, Bristol, fictional employers/emails) is baked into the container image.

---

## Target Architecture: Hugging Face Spaces (Free Docker Space)
- **Why HF Spaces:** Free always-on public HTTPS URL, no credit card required, native `Dockerfile` support, listens on port `7860` (`EXPOSE 7860`).
- **Build-time seeding:** The `Dockerfile` runs `jobhunt demo` during `docker build` so the container starts up instantaneously with a read-only SQLite DB and pre-built CV / cover-letter / prep assets.
- **Runtime command:**
  ```bash
  jobhunt serve --host 0.0.0.0 --port 7860 --no-dispatch --no-browser --demo
  ```

---

## Security & Hardening Checklist (Non-Negotiable for Public Hosting)
Before enabling `--demo` / public exposure, enforce all of the following in `app.py` and `profile_page.py` with automated HTTP tests:

1. **Strict `DEMO_MODE` write lock (`403` on all mutating `POST` routes):**
   - Block `/action`, `/profile/action`, `/profile/upload`, `/apply-queue`, `/chat/send`, `/chat/proposal`, `/cv-studio/save`, and any file/DB write endpoint.
2. **SSRF prevention (`403` on network-probing routes):**
   - Explicitly disable `ai_test`, `ai_models`, `imap_test`, `imap_scan_confirmations`, and any URL/host-fetching helper in `DEMO_MODE` so public visitors cannot probe internal container/cloud metadata hosts.
3. **Zero API spend / zero secrets:**
   - Container runs with **no API keys or IMAP passwords** in env.
   - Ask AI side panel either shows a static interactive demo notice (*"In your local install, Ask AI connects to Claude, Gemini, Ollama, or any OpenAI-compatible API"*) or scripted read-only Q&A previews — never live external LLM calls.
4. **Demo banner & CTA:**
   - Quiet Studio top ribbon when `DEMO_MODE=True`:
     `Interactive Demo · Fictional profile (Alex Morgan) · Read-only` + `Install locally →` link.
5. **No host/filesystem leaks:**
   - Confirm `doctor_report`, error pages, and connections rows hide container paths and host environment variables.

---

## Implementation Workflow (When Ready to Build)
- Create isolated worktree `C:\Users\danie\dev\legwork-wt\public-demo` off `main` / `integ`.
- Delegate boilerplate (`Dockerfile`, HF Space `README.md` metadata, demo banner CSS/HTML, unit tests) to a bounded worker model (e.g. DeepSeek / Luna via Experiential gateway) under senior-model spec + line-by-line security diff review.
- Verify with automated `DEMO_MODE` security pytest suite (`403` on every mutating + SSRF endpoint) and Playwright smoke pass across all pages before pushing to the Hugging Face Space repo.
