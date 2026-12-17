# Installing Legwork

Legwork's installer is a small script you can read before running. The one-line commands fetch that script from this project's GitHub repository and execute it; the script itself only contacts GitHub and PyPI for the package and its dependencies. It does not use `sudo`, request administrator access, change system Python packages, collect telemetry, or ask for API keys.

## One-line install

**Windows (PowerShell):**

```powershell
irm https://raw.githubusercontent.com/Ezzfreeze/legwork-app/main/install.ps1 | iex
```

**macOS / Linux (Terminal):**

```sh
curl -fsSL https://raw.githubusercontent.com/Ezzfreeze/legwork-app/main/install.sh | sh
```

## What the installer does

1. Checks for Python 3.10 or newer. If it is missing, it prints an installation option and stops. On Windows it asks before using `winget`; unattended mode never installs Python.
2. Creates a private install directory and virtual environment. Windows defaults to `%LOCALAPPDATA%\Legwork`; macOS/Linux default to `~/.local/share/legwork` (or `$XDG_DATA_HOME/legwork`).
3. Installs Legwork plus the MCP and CV-import extras into that virtual environment. It uses Git when available and otherwise falls back to a GitHub source archive. Re-running upgrades the install in place.
4. Adds a per-user `legwork` launcher. Windows uses a command shim and offers a Start-menu shortcut. Unix systems use `~/.local/bin/legwork` and print the PATH line to add to `~/.profile` if needed.
5. Runs `legwork doctor --offline` so the install check does not probe external job boards.
6. Asks whether to open the fictional demo. The demo uses its own `~/.legwork-demo` data home and does not change a person's real Legwork home. Then it prints the next commands.

## Options

- Windows: `-Branch NAME`, `-NoDemo`, `-Yes`, `-Uninstall`, `-NoShortcut`, `-InstallDir PATH`, and `-NoPath`.
- macOS/Linux: `--branch NAME`, `--no-demo`, `--yes`, `--uninstall`, `--install-dir PATH`, and `--no-path`.
- `-Yes` / `--yes` skips prompts and accepts opening the demo, but does not permit a Python installation. Python installation always requires an explicit interactive Windows confirmation.
- `LEGWORK_INSTALL_SOURCE` is a local source directory override, intended for testing or development workflows.

## Uninstall

Run `install.ps1 -Uninstall` on Windows, or `sh install.sh --uninstall` on macOS/Linux. Uninstall removes the private package environment and launcher, the Windows shortcut, and the installer-managed per-user PATH entry/line. It intentionally leaves your data home untouched. By default your profile, CV and database live in `~/.legwork`; if you set `LEGWORK_HOME`, they live there instead. Existing data in the previous default home is reused for this release; `legwork migrate-home --dry-run` previews moving it. Demo data is separate at `~/.legwork-demo`.

## Updating

Run `legwork update` from the installed environment to reinstall the configured GitHub branch and see the previous and new versions. The command politely refuses editable/development checkouts. To choose a different branch, rerun the installer with `-Branch NAME` / `--branch NAME`.

## Corporate proxies

The installer relies on the Python/pip networking configuration and environment variables supported by your organization, including `HTTPS_PROXY`, `HTTP_PROXY`, and `PIP_INDEX_URL` where appropriate. Ask your IT team for approved proxy and package-index settings. Do not put proxy credentials into shared shell history or support tickets. If the network blocks Git transport, the installer falls back to the GitHub archive only when Git is unavailable; configure your approved proxy or ask IT to allow GitHub and PyPI.

## Windows SmartScreen and execution policy

PowerShell may warn when running a downloaded script. If you downloaded `install.ps1` and reviewed it, you can launch that local copy with:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

This applies the policy choice to that process; the installer does not change your execution policy. SmartScreen warnings are controlled by Windows. Only proceed if the file is from the expected Legwork repository and its contents match what you reviewed.

## Read before running

Open the script at the URL in a browser or download it and inspect it in a text editor. For a downloaded copy, read `install.ps1` or `install.sh` before starting it. The PowerShell one-liner uses `irm` to fetch the text and `iex` to run it immediately; the Unix one-liner pipes the script to `sh`. If you do not want to execute a remote script directly, download and inspect it first, then run the local file using the instructions above.
