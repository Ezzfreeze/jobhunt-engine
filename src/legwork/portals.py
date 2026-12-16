"""Job boards from ai-job-search's community-portals, as Legwork sources.

community-portals (https://github.com/ai-job-search-dev/community-portals, MIT) is a community collection of
job-board CLIs, one folder per board (`portals/<country>/<board>-search/`), written for AI Job Search
(https://github.com/ai-job-search-dev/ai-job-search). Each folder has a SKILL.md (what the board is, its terms,
its flags) and a Bun/TypeScript CLI with a fixed contract:

    bun run cli/src/cli.ts search --query ... [--location ...] [--jobage N] [--limit N] --format json
        -> {"meta": {"count": .., "page": ..}, "results": [{"id","title","company","location","date","url", ...}]}
    bun run cli/src/cli.ts detail <id|url> --format json|plain

This module installs those folders into ``<home>/portals/``, applies community-portals' own supply-chain
guards before anything runs, records where each came from (pinned commit), keeps every portal disabled until
the person has read its terms, and runs enabled portals during harvest.

    legwork sources add-portal https://github.com/ai-job-search-dev/community-portals/tree/main/portals/gb/nhsjobs-search
    legwork sources add-portal C:/path/to/community-portals/portals/gb/nhsjobs-search --accept-terms
    legwork sources list | enable <board> --accept-terms | disable <board> | remove <board> | update [<board>]
"""
from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request
from dataclasses import dataclass, field, asdict
from pathlib import Path

from . import paths

COMMUNITY_URL = "https://github.com/ai-job-search-dev/community-portals"
UA = "legwork-app (+https://github.com/Ezzfreeze/jobhunt-engine)"  # REPO-RENAME: update after repository rename

# --- community-portals' own guards (tools/security_guards.py, MIT), ported ---------------------
FORBIDDEN_SCRIPTS = {"preinstall", "install", "postinstall", "preprepare", "prepare", "postprepare", "prepack"}
INSTALL_CONFIG_FILES = ("bunfig.toml", ".npmrc")
DYNAMIC_CONTEXT = re.compile(r"```!|!`[^`]+`")
BOARD_RE = re.compile(r"^[a-z0-9-]+-search$")
MAX_FILES, MAX_BYTES = 400, 5_000_000          # a portal is ~20 small files; refuse anything huge


class PortalError(Exception):
    pass


@dataclass
class Portal:
    board: str                      # e.g. "nhsjobs-search" (unique, the folder name)
    country: str = ""               # ISO code folder it came from, or "global"
    source: str = ""                # GitHub tree URL or local path it was installed from
    sha: str = ""                   # pinned commit for GitHub installs; content hash for local ones
    installed_at: str = ""
    enabled: bool = False
    terms_accepted: bool = False
    ships_enabled: bool = False     # the portal's own `enabled:` flag
    needs_bun: bool = False
    name: str = ""
    description: str = ""
    terms: str = ""                 # quoted terms / personal-use section from SKILL.md
    query_syntax: str = ""
    flags: list = field(default_factory=list)   # flags its SKILL.md documents (e.g. "location", "jobage")
    files: dict = field(default_factory=dict)   # relpath -> sha256 (for `update` diffs)

    @property
    def key(self) -> str:
        return f"portal:{self.board}"

    @property
    def label(self) -> str:
        return self.board[:-len("-search")] if self.board.endswith("-search") else self.board

    def dir(self) -> Path:
        return portals_dir() / self.board

    def cli(self) -> Path:
        return self.dir() / "cli" / "src" / "cli.ts"


# --------------------------------------------------------------------------- registry
def portals_dir() -> Path:
    d = paths.home() / "portals"
    d.mkdir(parents=True, exist_ok=True)
    return d


def registry_path() -> Path:
    return portals_dir() / "portals.json"


def load() -> dict[str, Portal]:
    p = registry_path()
    if not p.exists():
        return {}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for d in raw.get("portals", []):
        known = {k: v for k, v in d.items() if k in Portal.__dataclass_fields__}
        try:
            out[known["board"]] = Portal(**known)
        except (KeyError, TypeError):
            continue
    return out


def save(reg: dict[str, Portal]) -> None:
    tmp = registry_path().with_suffix(".tmp")
    tmp.write_text(json.dumps({"portals": [asdict(p) for p in sorted(reg.values(), key=lambda x: x.board)]},
                              indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, registry_path())


def get(board: str) -> Portal:
    reg = load()
    board = board if board.endswith("-search") else board + "-search"
    if board not in reg:
        raise PortalError(f"no installed job board {board!r} - see `legwork sources list`")
    return reg[board]


def enabled() -> list[Portal]:
    return [p for p in load().values() if p.enabled]


# --------------------------------------------------------------------------- SKILL.md
_FM_KEY = re.compile(r"^([A-Za-z0-9_-]+):\s*(.*)$")


def parse_skill(text: str) -> dict:
    """Frontmatter (stdlib, same shape community-portals' guard accepts) + the parts Legwork shows."""
    text = text.lstrip("\ufeff")
    lines = text.splitlines()
    fm: dict = {}
    body = text
    if lines and lines[0].rstrip() == "---":
        end = next((i for i in range(1, len(lines)) if lines[i].rstrip() == "---"), None)
        if end is not None:
            key = None
            for raw in lines[1:end]:
                if not raw.strip() or raw.startswith("#"):
                    continue
                if raw[:1] in (" ", "\t") and key:
                    fm[key] = (fm[key] + " " + raw.strip()).strip()
                    continue
                m = _FM_KEY.match(raw)
                if m:
                    key, val = m.group(1), m.group(2).strip()
                    fm[key] = "" if val in (">", "|", ">-", "|-") else val
            body = "\n".join(lines[end + 1:])
    enabled_raw = fm.get("enabled", "true").split("#", 1)[0].strip().lower()
    # Terms: any section whose heading mentions personal use / terms / licence, quoted as written.
    terms = []
    for m in re.finditer(r"^(#{2,4})\s+(.*)$", body, re.M):
        if re.search(r"personal use|terms|licen[cs]e|robots", m.group(2), re.I):
            start = m.end()
            nxt = re.search(r"^#{1,%d}\s" % len(m.group(1)), body[start:], re.M)
            terms.append((m.group(2).strip() + "\n" + body[start:start + (nxt.start() if nxt else len(body))]).strip())
    qs = re.search(r"^Query syntax:\s*(.+)$", body, re.M)
    flags = sorted(set(re.findall(r"`--([a-z][a-z0-9-]*)", body)))
    return {"name": fm.get("name", ""), "description": fm.get("description", ""),
            "enabled": enabled_raw in ("true", "yes", "1"), "terms": "\n\n".join(terms)[:4000],
            "query_syntax": qs.group(1).strip() if qs else "", "flags": flags,
            "frontmatter": fm, "body": body}


# --------------------------------------------------------------------------- guards
def guard(folder: Path) -> list[str]:
    """community-portals' supply-chain checks + archive hygiene. Returns problems ([] = safe to install)."""
    problems: list[str] = []
    folder = Path(folder)
    files = [p for p in folder.rglob("*") if "node_modules" not in p.parts]
    if len(files) > MAX_FILES:
        problems.append(f"too many files ({len(files)}) for a job-board portal")
    total = 0
    for p in files:
        if p.is_symlink():
            problems.append(f"{p.relative_to(folder).as_posix()}: symlinks are not allowed")
            continue
        try:
            p.resolve().relative_to(folder.resolve())
        except ValueError:
            problems.append(f"{p.name}: points outside the portal folder")
        if p.is_file():
            total += p.stat().st_size
    if total > MAX_BYTES:
        problems.append(f"portal is {total // 1024} KB - too large for a job-board CLI")
    skill = folder / "SKILL.md"
    if not skill.exists():
        problems.append("SKILL.md missing - not a community-portals portal folder")
    else:
        text = skill.read_text(encoding="utf-8", errors="replace")
        for m in DYNAMIC_CONTEXT.finditer(text):
            problems.append(f"SKILL.md: dynamic-context line {m.group(0)!r} (runs a command on load)")
        fm = parse_skill(text)["frontmatter"]
        if any(k.lower().replace("-", "").replace("_", "") == "hooks" for k in fm):
            problems.append("SKILL.md: frontmatter hooks are not allowed")
    if not (folder / "cli" / "src" / "cli.ts").exists():
        problems.append("cli/src/cli.ts missing")
    for manifest in [p for p in folder.rglob("package.json") if "node_modules" not in p.parts]:
        rel = manifest.relative_to(folder).as_posix()
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"), object_pairs_hook=_no_dup_keys)
        except (OSError, ValueError) as e:
            problems.append(f"{rel}: unreadable or invalid JSON ({e})")
            continue
        if not isinstance(data, dict):
            problems.append(f"{rel}: top-level value must be an object")
            continue
        scripts = data.get("scripts", {})
        if not isinstance(scripts, dict):
            problems.append(f"{rel}: scripts must be an object")
        else:
            bad = FORBIDDEN_SCRIPTS & set(scripts)
            if bad:
                problems.append(f"{rel}: lifecycle script(s) {sorted(bad)} run code during install - refused")
        if "trustedDependencies" in data:
            problems.append(f"{rel}: trustedDependencies re-enables dependency install scripts - refused")
        if "workspaces" in data:
            problems.append(f"{rel}: workspaces bring in unchecked packages - refused")
        for name in INSTALL_CONFIG_FILES:
            if (manifest.parent / name).exists():
                problems.append(f"{(manifest.parent / name).relative_to(folder).as_posix()}: "
                                f"{name} reconfigures the installer - refused")
    return problems


def _no_dup_keys(pairs):
    seen = set()
    for k, _ in pairs:
        if k in seen:
            raise ValueError(f"duplicate key {k!r}")
        seen.add(k)
    return dict(pairs)


# --------------------------------------------------------------------------- fetching
_TREE = re.compile(r"^https://github\.com/([\w.-]+)/([\w.-]+)/tree/([^/]+)/(.+?)/?$")


def parse_source(src: str) -> dict:
    m = _TREE.match(src.strip())
    if m:
        owner, repo, ref, sub = m.groups()
        return {"kind": "github", "owner": owner, "repo": repo, "ref": ref, "path": sub.strip("/")}
    p = Path(src).expanduser()
    if p.is_dir():
        return {"kind": "local", "path": str(p.resolve())}
    raise PortalError(f"not a GitHub folder URL (…/tree/<branch>/portals/<country>/<board>-search) or a local folder: {src}")


def _http(url: str, timeout=30) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:   # noqa: S310 (fixed github hosts)
        return r.read(60_000_000)


def resolve_sha(owner, repo, ref, http=_http) -> str:
    data = json.loads(http(f"https://api.github.com/repos/{owner}/{repo}/commits/{ref}"))
    return data["sha"]


def extract_from_tarball(blob: bytes, sub: str, dest: Path) -> None:
    """Extract only `<top>/<sub>/...` from a GitHub tarball into dest, refusing links and path tricks."""
    dest.mkdir(parents=True, exist_ok=True)
    count = 0
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tf:
        for m in tf.getmembers():
            parts = m.name.split("/", 1)
            if len(parts) < 2 or not (parts[1] == sub or parts[1].startswith(sub + "/")):
                continue
            rel = parts[1][len(sub):].lstrip("/")
            if not rel:
                continue
            if m.issym() or m.islnk():
                raise PortalError(f"{rel}: symlinks are not allowed in a portal")
            if rel.startswith("/") or ".." in Path(rel).parts or ":" in rel:
                raise PortalError(f"{rel}: unsafe path in archive")
            target = (dest / rel).resolve()
            target.relative_to(dest.resolve())   # raises if it escapes
            if m.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            if not m.isfile():
                continue
            count += 1
            if count > MAX_FILES:
                raise PortalError("archive has too many files for a portal")
            target.parent.mkdir(parents=True, exist_ok=True)
            f = tf.extractfile(m)
            target.write_bytes(f.read() if f else b"")
    if count == 0:
        raise PortalError(f"nothing found at {sub!r} in that repository")


def fetch(src: str, dest: Path, http=_http) -> tuple[str, str]:
    """Copy a portal folder into dest (a fresh staging dir). Returns (board_from_path, pinned sha/hash)."""
    s = parse_source(src)
    if s["kind"] == "github":
        sha = resolve_sha(s["owner"], s["repo"], s["ref"], http=http)
        blob = http(f"https://codeload.github.com/{s['owner']}/{s['repo']}/tar.gz/{sha}", timeout=60)
        extract_from_tarball(blob, s["path"], dest)
        return s["path"].rstrip("/").split("/")[-1], sha
    srcp = Path(s["path"])
    for p in srcp.rglob("*"):
        if "node_modules" in p.parts:
            continue
        if p.is_symlink():
            raise PortalError(f"{p.relative_to(srcp).as_posix()}: symlinks are not allowed in a portal")
    shutil.copytree(srcp, dest, ignore=shutil.ignore_patterns("node_modules", ".git"), dirs_exist_ok=True)
    return srcp.name, "local:" + _tree_hash(dest)


def _file_hashes(folder: Path) -> dict:
    out = {}
    for p in sorted(folder.rglob("*")):
        if p.is_file() and "node_modules" not in p.parts:
            out[p.relative_to(folder).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
    return out


def _tree_hash(folder: Path) -> str:
    return hashlib.sha256(json.dumps(_file_hashes(folder), sort_keys=True).encode()).hexdigest()[:12]


def _country_of(src: str) -> str:
    m = re.search(r"portals[/\\]([a-z]{2}|global)[/\\]", src.replace("\\", "/") + "/")
    return m.group(1) if m else ""


# --------------------------------------------------------------------------- bun
def bun_exe() -> str | None:
    return shutil.which("bun") or shutil.which("bun.cmd") or shutil.which("bun.exe")


def bun_version() -> str | None:
    exe = bun_exe()
    if not exe:
        return None
    try:
        return subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=15,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def bun_install(portal_dir: Path) -> tuple[bool, str]:
    """`bun install --ignore-scripts` in cli/ (dev types only for most portals). (ok, message)."""
    exe = bun_exe()
    if not exe:
        return False, "Bun isn't installed - get it from https://bun.sh, then run `legwork sources update`"
    cli = portal_dir / "cli"
    try:
        p = subprocess.run([exe, "install", "--ignore-scripts"], cwd=str(cli), capture_output=True, text=True,
                           timeout=300, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as e:
        return False, f"bun install failed: {e}"
    return p.returncode == 0, (p.stderr or p.stdout).strip()[-300:]


# --------------------------------------------------------------------------- install / manage
def preview(src: str, http=_http) -> dict:
    """Fetch into a temp dir, run guards, return what the person needs to decide (nothing installed)."""
    import tempfile
    with tempfile.TemporaryDirectory(dir=paths.tmp_dir(), ignore_cleanup_errors=True) as td:
        stage = Path(td) / "p"
        board, sha = fetch(src, stage, http=http)
        problems = guard(stage)
        info = parse_skill((stage / "SKILL.md").read_text(encoding="utf-8", errors="replace")) \
            if (stage / "SKILL.md").exists() else {}
    return {"board": board, "sha": sha, "problems": problems, "ships_enabled": info.get("enabled", False),
            "terms": info.get("terms", ""), "description": info.get("description", ""),
            "query_syntax": info.get("query_syntax", "")}


def needs_acceptance(p: Portal) -> bool:
    return (not p.ships_enabled) or bool(p.terms)


def install(src: str, accept_terms: bool = False, http=_http, run_bun=True) -> Portal:
    """Fetch -> guard -> place in <home>/portals/<board> -> bun install --ignore-scripts -> register."""
    import tempfile
    with tempfile.TemporaryDirectory(dir=paths.tmp_dir(), ignore_cleanup_errors=True) as td:
        stage = Path(td) / "p"
        board, sha = fetch(src, stage, http=http)
        if not BOARD_RE.match(board):
            raise PortalError(f"{board!r} isn't a portal folder name (<board>-search)")
        problems = guard(stage)
        if problems:
            raise PortalError("refused - this portal fails community-portals' safety checks:\n  - "
                              + "\n  - ".join(problems))
        info = parse_skill((stage / "SKILL.md").read_text(encoding="utf-8", errors="replace"))
        target = portals_dir() / board
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(stage, target)
    reg = load()
    old = reg.get(board)
    p = Portal(board=board, country=_country_of(src), source=src, sha=sha,
               installed_at=dt.datetime.now().replace(microsecond=0).isoformat(),
               ships_enabled=info["enabled"], name=info["name"] or board, description=info["description"][:400],
               terms=info["terms"], query_syntax=info["query_syntax"], flags=info["flags"],
               files=_file_hashes(target))
    p.terms_accepted = bool(accept_terms or (old and old.terms_accepted and old.terms == p.terms))
    p.enabled = (not needs_acceptance(p)) or p.terms_accepted
    if run_bun:
        ok, msg = bun_install(target)
        p.needs_bun = not ok and bun_exe() is None
    reg[board] = p
    save(reg)
    return p


def set_enabled(board: str, on: bool, accept_terms: bool = False) -> Portal:
    reg = load()
    p = get(board)
    if on and needs_acceptance(p) and not (p.terms_accepted or accept_terms):
        raise PortalError(f"{p.board} ships {'disabled' if not p.ships_enabled else 'with terms'} - read them "
                          f"(`legwork sources show {p.label}`) and enable with --accept-terms")
    if on and accept_terms:
        p.terms_accepted = True
    p.enabled = on
    reg[p.board] = p
    save(reg)
    return p


def remove(board: str) -> None:
    reg = load()
    p = get(board)
    shutil.rmtree(p.dir(), ignore_errors=True)
    reg.pop(p.board, None)
    save(reg)


def update(board: str | None = None, http=_http, run_bun=True) -> list[dict]:
    """Re-fetch at the latest commit, re-run the guards, report which files changed. Terms changes need re-acceptance."""
    out = []
    for p in ([get(board)] if board else list(load().values())):
        before = dict(p.files)
        was_enabled, old_terms = p.enabled, p.terms
        try:
            q = install(p.source, accept_terms=False, http=http, run_bun=run_bun)
        except PortalError as e:
            out.append({"board": p.board, "error": str(e)})
            continue
        after = q.files
        changed = {"added": sorted(set(after) - set(before)), "removed": sorted(set(before) - set(after)),
                   "changed": sorted(k for k in set(after) & set(before) if after[k] != before[k])}
        terms_changed = q.terms != old_terms
        if was_enabled and not terms_changed and not q.enabled:
            q = set_enabled(q.board, True, accept_terms=True)
        out.append({"board": q.board, "sha": q.sha, "terms_changed": terms_changed, "enabled": q.enabled, **changed})
    return out


# --------------------------------------------------------------------------- running a portal
def _default_runner(argv: list[str], cwd: str, timeout: int) -> tuple[int, str, str]:
    p = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return p.returncode, p.stdout, p.stderr


_runner = _default_runner          # tests replace this


def cli_argv(p: Portal, args: list[str]) -> list[str]:
    exe = bun_exe() or "bun"
    return [exe, "run", str(p.cli())] + args


def run_cli(p: Portal, args: list[str], timeout: int = 120) -> tuple[int, str, str]:
    return _runner(cli_argv(p, args), str(p.dir()), timeout)


# Remote-only filters for boards that document one (flag, value); passed only if the portal lists the flag.
REMOTE_ARGS = {"nhsjobs-search": ("pattern", "remote-working")}
DEFAULT_QUERY_CAP = 6


def ordered_searches(searches, cap: int = DEFAULT_QUERY_CAP) -> list[tuple[str, str, str]]:
    """Main-track titles first (dream, then others, stop-gap last), de-duplicated, at most `cap`."""
    rows, seen = [], set()
    for s in searches or []:
        track, term, mode = (list(s) + ["", "", ""])[:3]
        key = (str(term).strip().lower(), mode == "remote")
        if not str(term).strip() or key in seen:
            continue
        seen.add(key)
        rows.append((track, str(term).strip(), mode))
    rank = {"dream": 0, "stopgap": 2}
    rows = sorted(enumerate(rows), key=lambda x: (rank.get(x[1][0], 1), x[0]))
    return [r for _, r in rows][:max(1, int(cap))]


def search_args(p: Portal, query: str, location: str | None, jobage_days: int | None, limit: int,
                distance: int | None = None, remote: bool = False) -> list[str]:
    """Only pass flags this portal documents (an unknown flag is an error in the contract)."""
    args = ["search", "--query", query]
    if location and "location" in p.flags:
        args += ["--location", location]
        if distance and "distance" in p.flags:
            args += ["--distance", str(int(distance))]
    if remote and p.board in REMOTE_ARGS and REMOTE_ARGS[p.board][0] in p.flags:
        args += ["--" + REMOTE_ARGS[p.board][0], REMOTE_ARGS[p.board][1]]
    if jobage_days and "jobage" in p.flags:
        args += ["--jobage", str(max(1, jobage_days))]
    if "limit" in p.flags:
        args += ["--limit", str(limit)]
    return args + ["--format", "json"]


def parse_results(stdout: str) -> list[dict]:
    try:
        data = json.loads(stdout)
    except ValueError as e:
        raise PortalError(f"invalid JSON from portal: {e}") from None
    res = data.get("results") if isinstance(data, dict) else None
    if not isinstance(res, list):
        raise PortalError("portal output has no results list")
    return [r for r in res if isinstance(r, dict)]


_SAL = re.compile(r"£\s?([\d,]{4,})")


def to_job(r: dict, p: Portal, track: str) -> dict | None:
    url = str(r.get("url") or "").strip()
    title = str(r.get("title") or "").strip()
    if not url or not title:
        return None
    loc = str(r.get("location") or "")
    sal = str(r.get("salary") or r.get("salary_text") or r.get("pay") or "")
    m = _SAL.search(sal)
    text = f"{title} {loc} {r.get('workplace') or ''} {r.get('remote') or ''}".lower()
    return {"source": p.key, "track": track, "title": title, "company": str(r.get("company") or "(unknown)"),
            "location": loc, "remote": "remote" if "remote" in text else ("hybrid" if "hybrid" in text else "onsite"),
            "salary_min": int(m.group(1).replace(",", "")) if m else None, "salary_text": sal,
            "url": url, "description": str(r.get("description") or r.get("summary") or "")[:6000],
            "posted": str(r.get("date") or r.get("posted") or ""), "portal_id": str(r.get("id") or "")}


def harvest(prefs: dict, hours: int = 48, per: int | None = None, pause: float = 2.0,
            only: list[str] | None = None) -> tuple[list[dict], list[str], dict]:
    """Run every enabled portal x saved search. Returns (jobs, log lines, per-board stats).
    A failing portal is logged and skipped; the others carry on."""
    loc = prefs.get("location", {})
    town = loc.get("search_postcode") or loc.get("search_town") or ""
    radius = loc.get("search_radius_miles")
    remote_loc = loc.get("remote_search_location", "")
    # per-portal per-run query cap (default 6), main-track titles first
    searches = ordered_searches(prefs.get("harvest", {}).get("searches", []),
                                prefs.get("harvest", {}).get("portal_query_cap", DEFAULT_QUERY_CAP))
    per = per or int(prefs.get("harvest", {}).get("portal_limit", 10))
    jobs, log, stats = [], [], {}
    paused = _paused_keys()
    for p in enabled():
        if only and p.board not in only and p.label not in only:
            continue
        if p.key in paused and not only:      # paused on the Automations page (Run still works)
            log.append(f"{p.board}: paused - skipped")
            continue
        st = stats.setdefault(p.board, {"found": 0, "errors": 0, "searches": 0, "note": ""})
        if not p.cli().exists():
            st["errors"] += 1
            st["note"] = "files missing - run `legwork sources update`"
            continue
        if p.needs_bun and not bun_exe():
            st["errors"] += 1
            st["note"] = "needs Bun (https://bun.sh)"
            continue
        seen = set()
        for track, term, mode in searches:
            location = town if mode != "remote" else remote_loc
            st["searches"] += 1
            try:
                rc, out, err = run_cli(p, search_args(p, term, location, max(1, hours // 24), per,
                                                   distance=radius if mode != "remote" else None,
                                                   remote=(mode == "remote")))
                if rc != 0:
                    msg = err.strip()
                    try:
                        msg = json.loads(msg).get("error", msg)
                    except ValueError:
                        pass
                    raise PortalError(f"exit {rc}: {msg[:160]}")
                n = 0
                for r in parse_results(out):
                    j = to_job(r, p, track or "dream")
                    if j and j["url"] not in seen:
                        seen.add(j["url"])
                        jobs.append(j)
                        n += 1
                st["found"] += n
                log.append(f"{p.board} {term}/{mode}: {n} roles")
            except (PortalError, subprocess.SubprocessError, OSError) as e:
                st["errors"] += 1
                st["note"] = str(e)[:160]
                log.append(f"{p.board} {term}/{mode}: ERROR {e}")
            if pause:
                time.sleep(pause)
    return jobs, log, stats


def _paused_keys() -> set:
    try:
        from . import automation
        return {r["key"] for r in automation.conn().execute("SELECT key FROM automation_settings WHERE enabled=0")}
    except Exception:
        return set()


def log_runs(stats: dict, trigger: str = "legwork run") -> None:
    """One run-log row per portal per harvest (Automations page)."""
    from . import automation
    c = automation.conn()
    for board, st in stats.items():
        status = "failed" if st["errors"] and not st["found"] else ("warn" if st["errors"] else "ok")
        note = f"{st['found']} roles from {st['searches']} searches" + (f" · {st['note']}" if st["note"] else "")
        automation.log_run(c, f"portal:{board}", st["found"], st["found"], note[:160], status, trigger)
    c.commit()


def detail(p: Portal, ident: str) -> dict:
    """Full advert via the portal's `detail` command (json, falling back to plain text)."""
    rc, out, err = run_cli(p, ["detail", ident, "--format", "json"], timeout=90)
    if rc == 0:
        try:
            d = json.loads(out)
            if isinstance(d, dict):
                return d
        except ValueError:
            pass
    rc, out, err = run_cli(p, ["detail", ident, "--format", "plain"], timeout=90)
    if rc != 0:
        raise PortalError(f"detail failed: {err.strip()[:160]}")
    return {"description": out}


def fill_description(job_row: dict) -> str | None:
    """If a portal job has no advert text yet, fetch it with the portal's detail command. None if n/a."""
    src = str(job_row.get("source") or "")
    if not src.startswith("portal:") or (job_row.get("description") or "").strip():
        return None
    try:
        p = get(src.split(":", 1)[1])
    except PortalError:
        return None
    if not p.enabled:
        return None
    d = detail(p, str(job_row.get("url") or ""))
    text = d.get("description") or d.get("text") or ""
    if not text:
        parts = [f"{k}: {v}" for k, v in d.items() if isinstance(v, (str, int, float)) and str(v).strip()]
        text = "\n".join(parts)
    return str(text)[:12000] or None


def automation_rows() -> list[tuple]:
    """Installed portals as Automations rows (key, name, kind, method, target, cadence_h, runner)."""
    rows = []
    for p in sorted(load().values(), key=lambda x: x.board):
        rows.append((p.key, f"{p.label.replace('-', ' ').title()} board", "source", "portal",
                     f"{p.label} · {p.country or 'community'}", 24, "local"))
    return rows


def doctor_rows() -> list[tuple[str, str, str]]:
    """(status, name, detail) rows for `legwork doctor`."""
    reg = load()
    if not reg:
        return []
    rows = []
    v = bun_version()
    rows.append(("ok" if v else "warn", "Bun (job-board portals)", v or "not installed - portals can't run; get it from https://bun.sh"))
    from . import automation
    c = automation.conn()
    for p in sorted(reg.values(), key=lambda x: x.board):
        probs = guard(p.dir()) if p.dir().exists() else ["files missing"]
        last = c.execute("SELECT started_at, status, note FROM runs WHERE automation=? ORDER BY started_at DESC LIMIT 1",
                         (p.key,)).fetchone()
        state = "enabled" if p.enabled else ("disabled - terms not accepted" if needs_acceptance(p) and not p.terms_accepted
                                             else "disabled")
        lr = f"last run {last['started_at'][:16]} {last['status']}" if last else "never run"
        rows.append(("warn" if probs else "ok", f"portal {p.board}",
                     f"{state} · {'safety checks: ' + '; '.join(probs) if probs else 'safety checks pass'} · {lr}"))
    return rows
