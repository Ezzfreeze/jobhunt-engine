# Upgrading to Legwork

The package distribution is now `legwork-app`; the Python import package and executable are `legwork`.

## Install or upgrade

```sh
python -m pip install --upgrade "legwork-app[mcp,import]"
```

If installing from the source repository, continue using its current GitHub URL until the repository owner renames it. See the repository URL notes in `README.md` and `pyproject.toml`.

## Existing data and settings

- Set `LEGWORK_HOME` to choose the data directory. Environment variables using the previous prefix remain read-only fallbacks for this release; `legwork doctor` reports when they are in use.
- If the default `~/.legwork` does not exist but the previous default data directory does, Legwork keeps using that directory. It does not move or rewrite your data automatically.
- Preview a migration with `legwork migrate-home --dry-run`. To move the default directory, run `legwork migrate-home`; Legwork copies and verifies every file before renaming the source directory with a `.migrated` suffix. Keep the renamed folder until you have verified your data.
- The dashboard accepts both the current mutation/token headers and their previous names during this compatibility release.

The old executable and import package are not provided. Update scripts and MCP launches to `legwork` / `python -m legwork`; existing scheduled runs should be re-created with `legwork schedule --install`.
