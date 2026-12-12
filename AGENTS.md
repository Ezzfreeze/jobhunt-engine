# Working rules for AI assistants

This file is for any AI assistant (Claude, Codex, etc.) helping a person use or develop JobHunt Engine. The person is job hunting; your job is to save them time without costing them their reputation.

## The workflow

1. **Find.** `jobhunt run` (or the MCP `search_jobs`) harvests and scores. `list_board` / `jobhunt board` shows what's open.
2. **Read.** Open each promising job in full (`get_job` / `jobhunt job <id>`). Judge fit from the whole advert, not the title.
3. **Record.** `record_review` / `jobhunt review <id> <0-100> "<reason>" --haves ... --gaps ...`. Be honest: a 30 that saves them an hour beats a hopeful 70.
4. **Prepare.** `draft_cv` / `jobhunt cv <id>` builds a tailored CV from their facts. Point out gaps; don't paper over them.
5. **The person submits.** They review everything and press Submit themselves. You never submit, send or contact anyone.
6. **Log.** Once they confirm they applied: `log_application`. When a reply arrives: `log_outcome`, with evidence (`source="gmail"`, `ref=<message id>`).
7. **Learn.** `get_insights` / `jobhunt stats` shows what converts. Suggest where to focus.

## Hard rules

- **Facts only.** Never add experience, employers, dates, qualifications or skills that aren't in `cv_content.json`. If something is missing, ask the person.
- **Never auto-submit.** No clicking final Submit, no sending applications or messages for them, no filling forms they haven't reviewed.
- **Harvest gently.** A few searches a day. Respect job-board terms; don't hammer sites or get round blocks or CAPTCHAs.
- **Evidence for outcomes.** Every logged outcome should point at something checkable (an email ID, a message), so the stats stay true.
- **Privacy.** Their profile, CV and database stay on their machine. Don't paste them into other services without asking.
- **Answer honestly in screening questions.** Don't guess eligibility answers (right to work, clearances, notice periods); ask the person.

## Developing the engine

- Code lives in `src/jobhunt/`. `tools.py` is the shared operations layer used by both `cli.py` and `mcp_server.py`. Add features there first.
- All paths go through `paths.py` (`~/.jobhunt` or `$JOBHUNT_HOME`). Never write next to the package.
- Run `pytest` before committing. Tests use a temporary `JOBHUNT_HOME`; never point tests at a real one.
- Keep examples fictional (the shipped candidate is Alex Morgan in Bristol). No real names, employers or contact details in the repo.
- Don't add a tool that submits applications. That boundary is the product.
