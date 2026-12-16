# Job boards from community-portals

Legwork can harvest from the job boards in **[community-portals](https://github.com/ai-job-search-dev/community-portals)**, the community collection built for **[AI Job Search](https://github.com/ai-job-search-dev/ai-job-search)** by its maintainers and contributors (MIT). Each board there is one folder, `portals/<country>/<board>-search/`, maintained by the people who use it. Legwork runs those folders unchanged, so any board added there works here too, and any board we contribute there works for both projects.

Credit where it's due: the board collection, its CLI contract and its safety rules are theirs. Legwork adds the installer, the scheduling, the run log and the scoring.

## Quick start

```bash
# 1. Bun runs the boards' CLIs (one-time): https://bun.sh
bun --version

# 2. Pick a board: https://github.com/ai-job-search-dev/community-portals/tree/main/portals
legwork sources add-portal https://github.com/ai-job-search-dev/community-portals/tree/main/portals/gb/nhsjobs-search

# 3. Read the terms it prints, then switch it on
legwork sources enable nhsjobs --accept-terms

# 4. Try it now (or just wait for your daily run)
legwork sources run nhsjobs
```

A local folder works too, for example a clone of community-portals or a board you're building:

```bash
legwork sources add-portal ~/code/community-portals/portals/gb/nhsjobs-search
```

## Commands

| Command | What it does |
|---|---|
| `legwork sources` / `list` | Installed boards, where each came from (pinned commit), enabled or not, Bun version |
| `legwork sources add-portal <url\|path> [--accept-terms]` | Fetch, safety-check, install, and print the board's terms |
| `legwork sources show <board>` | Description, query syntax, documented flags, quoted terms |
| `legwork sources enable <board> --accept-terms` / `disable <board>` | Switch a board on or off |
| `legwork sources update [<board>]` | Re-fetch the latest version, re-run the safety checks, list changed files |
| `legwork sources run [<board>] [--no-score]` | Harvest enabled boards now, then score |
| `legwork sources remove <board>` | Uninstall |

`<board>` can be written with or without `-search` (`nhsjobs` or `nhsjobs-search`).

## How it works

- **Searches:** your `harvest.searches` in `preferences.json` drive every enabled board, the same as JobSpy.
  - A `"local"` search passes your `search_town`.
  - A `"remote"` search passes `remote_search_location` (and the board's remote filter where it documents one, e.g. NHS Jobs `--pattern remote-working`).
  - A local search also passes `--distance` (your `search_radius_miles`) when the board documents it.
  - Searches run main-track titles first, with at most `harvest.portal_query_cap` (default 6) per board per run.
  - Adzuna/Reed API keys can come from environment variables (`ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, `REED_API_KEY`) instead of `preferences.json`; see `docs/CONFIG.md` (`sources`) for the call budget. Reed's key is free; Adzuna's is a limited free/trial tier and heavier use may need a paid plan (https://developer.adzuna.com/).
  - Legwork only passes flags a board documents in its SKILL.md (`--location`, `--jobage`, `--limit`), because the contract treats an unknown flag as an error.
- **Results** become jobs with source `portal:<board>`, and are scored and stored like any other role.
- **Advert reading:** when you, your AI or the dashboard opens a portal job with no advert text, Legwork runs the board's own `detail` command once and keeps the text, so likelihood scoring can read it.
- **Automations page:** every installed board is its own row, with health, a run log (roles found per harvest), Run now, Pause and cadence. A board that breaks is logged and skipped; the others carry on.
- **`legwork doctor`** shows the Bun version, each board's safety-check result, and its last run.

## Safety model

Boards are TypeScript written by the community, so Legwork is careful about what it installs and runs.

1. **community-portals' own guards run before anything is installed** (ported from their `tools/security_guards.py`). A board is refused if:
   - it has install-time lifecycle scripts (`preinstall`, `install`, `postinstall`, `prepare`, …);
   - it has `trustedDependencies` or `workspaces`;
   - it has a `bunfig.toml` or `.npmrc` that would reconfigure the installer;
   - its SKILL.md has frontmatter `hooks` or `` !`command` `` lines that run on load.
2. **Archive hygiene:** no symlinks, no paths that escape the folder, and a sane size and file count.
3. **Install with `bun install --ignore-scripts`.** Most boards have zero runtime dependencies anyway.
4. **Pinned versions:** GitHub installs record the exact commit. `update` shows which files changed before you rely on them.
5. **Terms first:** many boards ship `enabled: false`, because their site's terms restrict automated access, or they need a key, or they're personal-use only. Legwork keeps every such board **off** until you've read its quoted terms and passed `--accept-terms`. If an update changes the terms, you're asked again.

Legwork never works around a board that blocks automated access. If the boards' maintainers ship a board disabled, that is a deliberate signal; read why before switching it on.

## Contributing a board

Boards are contributed to community-portals, not to Legwork. Follow their [CONTRIBUTING.md](https://github.com/ai-job-search-dev/community-portals/blob/main/CONTRIBUTING.md): one board per PR, their CLI contract, network-free tests, and you become its owner. Once merged, it's installable in Legwork with one `add-portal` command.
