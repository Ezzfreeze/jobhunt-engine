# Owner migration runbook (not committed)

The manager performs these steps on the owner's machine after this rename lands. Do not run them from this worktree. Every step has an immediate rollback.

1. **Install the renamed editable package.** In a terminal, activate `C:\Users\danie\JobHuntHome\.venv`, then from the repository checkout run `python -m pip install -e ".[dev,mcp,import]"`.
   - **Check:** `python -m pip show legwork-app` reports the editable project, and `legwork --version` prints `Legwork 0.5.0`.
   - **Rollback:** Reactivate the same environment and reinstall the prior checked-out revision / old project metadata with `python -m pip install -e .`; keep the checkout and environment unchanged until the new command is confirmed.

2. **Set the new data-home variable.** Set the Windows user environment variable `LEGWORK_HOME` to the existing data directory `C:\Users\danie\JobHuntHome` (preserve existing data; do not copy or delete it during this change).
   - **Check:** open a new terminal and run `legwork where`; confirm `home` is exactly `C:\Users\danie\JobHuntHome`.
   - **Rollback:** remove the user `LEGWORK_HOME` variable and reopen the terminal. The previous `JOBHUNT_HOME` fallback remains available for this release.

3. **Update the Startup `.vbs`.** Edit the existing Legwork startup script to launch `legwork serve` (or the new venv's `Scripts\legwork.exe serve`) instead of the old executable/module path. Keep the script path and other arguments unchanged.
   - **Check:** run the `.vbs` manually once and verify it opens the local dashboard.
   - **Rollback:** restore the saved copy of the original `.vbs` and run that once to verify it launches the previous install.

4. **Re-register the scheduled task.** Run `legwork schedule --install` from the activated new environment. This creates `Legwork Daily` and removes the previous `JobHunt Engine Daily` task created by the app.
   - **Check:** Task Scheduler lists `Legwork Daily`; `legwork schedule` and the Automations page show the expected daily time.
   - **Rollback:** remove the new task with `legwork schedule --remove`, reinstall the previous version, then restore the original task through the previous version's schedule command. If that command is unavailable, recreate the old task using its saved action and schedule details.

5. **Restart the dashboard.** Stop the old dashboard process, open a fresh terminal so the updated user environment is loaded, then run `legwork serve`.
   - **Check:** visit `http://127.0.0.1:8765/`, `/pipeline`, `/automations`, and `/profile`; confirm they load, and submit one harmless profile preview action.
   - **Rollback:** stop the new dashboard, restore the prior editable install and `.vbs`, then restart the previous dashboard entry point.

6. **Final checks.** Run `legwork doctor --offline`, `legwork where`, `legwork schedule`, and verify the scheduled task action invokes `legwork run` with the expected home. Do not delete any old data or backups until the dashboard and scheduled run have been checked.
   - **Rollback:** stop the dashboard, remove only the new scheduled task using `legwork schedule --remove`, restore the prior environment variable / `.vbs` / package as needed, then restart the old dashboard. Existing data is left untouched throughout.

## Website work after rename lands (manager applies separately)

Outside the repository, update these files after the GitHub repository rename: `C:\Users\danie\dev\legwork-site\space\start.sh`, `C:\Users\danie\dev\legwork-site\space\Dockerfile`, and `C:\Users\danie\dev\legwork-site\design\index.html`. Replace package installs with `legwork-app`, commands with `legwork`, and `JOBHUNT_HOME` with `LEGWORK_HOME`. Keep rollback copies and verify the website install instructions and container startup before publishing.
