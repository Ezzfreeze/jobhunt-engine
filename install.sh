#!/bin/sh
# POSIX installer for macOS/Linux and Git Bash.
set -eu
umask 077

INSTALL_SOURCE='https://github.com/Ezzfreeze/jobhunt-engine@main' # REPO-RENAME: update after repository rename
REPO_URL=${INSTALL_SOURCE%@*}
DEFAULT_BRANCH=${INSTALL_SOURCE##*@}
BRANCH=$DEFAULT_BRANCH
NO_DEMO=0
YES=0
UNINSTALL=0
NO_PATH=0
INSTALL_DIR=''
PATH_ADDED=0
STEP='parse arguments'
FAILED_REPORTED=0

usage() {
    printf '%s\n' 'Usage: install.sh [--branch NAME] [--no-demo] [--yes] [--uninstall] [--install-dir DIR] [--no-path]'
}

fail() {
    FAILED_REPORTED=1
    printf "Installer stopped during step '%s': %s\n" "$STEP" "$*" >&2
    exit 1
}

trap 'status=$?; if [ "$status" -ne 0 ] && [ "$FAILED_REPORTED" -eq 0 ]; then printf "Installer stopped during step '\''%s'\'': exit code %s\\n" "$STEP" "$status" >&2; fi' EXIT

while [ "$#" -gt 0 ]; do
    case "$1" in
        --branch)
            [ "$#" -ge 2 ] || fail '--branch needs a value'
            BRANCH=$2
            shift 2
            ;;
        --branch=*) BRANCH=${1#*=}; shift ;;
        --no-demo) NO_DEMO=1; shift ;;
        --yes) YES=1; shift ;;
        --uninstall) UNINSTALL=1; shift ;;
        --install-dir)
            [ "$#" -ge 2 ] || fail '--install-dir needs a value'
            INSTALL_DIR=$2
            shift 2
            ;;
        --install-dir=*) INSTALL_DIR=${1#*=}; shift ;;
        --no-path) NO_PATH=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) fail "unknown option: $1" ;;
    esac
done

STEP='validate installer options'
case "$BRANCH" in
    ''|*[!A-Za-z0-9._/-]*|*..*|*//*|/*|*/) fail 'branch contains unsupported characters or traversal components' ;;
esac
[ -n "$HOME" ] || fail 'HOME is not set'
if [ -z "$INSTALL_DIR" ]; then
    INSTALL_DIR=${XDG_DATA_HOME:-"$HOME/.local/share"}/legwork
fi
DATA_HOME=${LEGWORK_HOME:-"$HOME/.legwork"}
DEMO_HOME=${LEGWORK_DEMO_HOME:-"$HOME/.legwork-demo"}
SYSTEM_KIND=unix
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*)
    SYSTEM_KIND=windows
    INSTALL_DIR=$(cygpath -u "$INSTALL_DIR")
    DATA_HOME=$(cygpath -u "$DATA_HOME")
    DEMO_HOME=$(cygpath -u "$DEMO_HOME")
    ;;
esac
case "$INSTALL_DIR" in
    ''|/|"$HOME"|"$HOME/"|"$DATA_HOME"|"$DEMO_HOME"|*'*'*|*'?'*) fail 'install directory must be separate from your user home and Legwork data' ;;
esac
case "$DATA_HOME" in "$INSTALL_DIR"/*) fail 'install directory must not be inside the Legwork data home' ;; esac
case "$INSTALL_DIR" in "$DATA_HOME"/*) fail 'install directory must not contain the Legwork data home' ;; esac
case "$DEMO_HOME" in "$INSTALL_DIR"/*) fail 'install directory must not be inside the demo data home' ;; esac
case "$INSTALL_DIR" in "$DEMO_HOME"/*) fail 'install directory must not contain the demo data home' ;; esac

BIN_DIR=$INSTALL_DIR/bin
USER_BIN_DIR=$HOME/.local/bin
VENV_DIR=$INSTALL_DIR/venv
MANIFEST=$INSTALL_DIR/install.json
LAUNCHER=$BIN_DIR/legwork
USER_LAUNCHER=$USER_BIN_DIR/legwork
if [ "$SYSTEM_KIND" = 'windows' ] && command -v cygpath >/dev/null 2>&1; then
    USER_BIN_DIR=$(cygpath -u "$HOME/.local/bin")
    LAUNCHER=$BIN_DIR/legwork
    USER_LAUNCHER=$USER_BIN_DIR/legwork
fi

find_python() {
    if [ -n "${LEGWORK_PYTHON:-}" ]; then
        "$LEGWORK_PYTHON" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)' >/dev/null 2>&1 || return 1
        printf '%s\n' "$LEGWORK_PYTHON"
        return
    fi
    for candidate in python3 python; do
        if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)' >/dev/null 2>&1; then
            command -v "$candidate"
            return 0
        fi
    done
    return 1
}

STEP='find Python 3.10 or newer'
printf '%s\n' 'Step 1/5: Find Python 3.10 or newer.'
PYTHON=$(find_python || true)
if [ -z "$PYTHON" ]; then
    printf '%s\n' 'Python 3.10 or newer was not found.'
    if [ "$(uname -s)" = 'Darwin' ]; then
        printf '%s\n' 'Install it with: brew install python@3.12 (or download it from python.org), then rerun this installer.'
    elif command -v apt-get >/dev/null 2>&1; then
        printf '%s\n' 'Install it with: apt-get install python3 python3-venv, then rerun this installer.'
    elif command -v dnf >/dev/null 2>&1; then
        printf '%s\n' 'Install it with: dnf install python3, then rerun this installer.'
    else
        printf '%s\n' 'Install Python 3.10 or newer with your distribution package manager, then rerun this installer.'
    fi
    exit 1
fi
case "$SYSTEM_KIND" in
    windows) : ;;
    unix) PYTHON=$(cd "$(dirname "$PYTHON")" && pwd -P)/$(basename "$PYTHON") ;;
esac
"$PYTHON" -c 'import sys; print("Python " + ".".join(map(str,sys.version_info[:3])))'
JSON_PYTHON=$PYTHON

read_marker() {
    [ -f "$MANIFEST" ] || return 1
    "$JSON_PYTHON" -I - "$MANIFEST" "$INSTALL_DIR" "$REPO_URL" "$LAUNCHER" "$USER_LAUNCHER" <<'PY'
import json
import pathlib
import re
import sys
manifest, install_dir, repo, launcher, user_launcher = sys.argv[1:]
try:
    data = json.loads(pathlib.Path(manifest).read_text(encoding="utf-8"))
    norm = lambda value: str(pathlib.Path(value).resolve()).rstrip("/\\").casefold()
    branch = str(data.get("branch", ""))
    valid = (norm(data.get("installDir", "")) == norm(install_dir)
             and data.get("repo") == repo and data.get("launcher") == launcher
             and data.get("userLauncher") == user_launcher
             and data.get("kind") in {"git", "zip", "local"}
             and isinstance(data.get("pathAdded"), bool)
             and (data.get("kind") != "local" or data.get("source"))
             and re.fullmatch(r"[A-Za-z0-9._/-]+", branch)
             and ".." not in branch and "//" not in branch
             and not branch.startswith("/") and not branch.endswith("/"))
    if valid:
        print(json.dumps(data))
        raise SystemExit(0)
except (OSError, ValueError, KeyError, TypeError, AttributeError):
    pass
raise SystemExit(1)
PY
}

# Launcher text lives in functions: macOS /bin/bash 3.2 cannot parse a here-document that contains
# 'case ... )' patterns inside $( ... ), so never inline these into a command substitution.
launcher_text_any() {
    cat <<'LAUNCHER_EOF'
#!/bin/sh
SOURCE=$0
while [ -L "$SOURCE" ]; do
    DIR=$(CDPATH= cd -P -- "$(dirname "$SOURCE")" && pwd)
    LINK=$(readlink "$SOURCE")
    case "$LINK" in /*) SOURCE=$LINK ;; *) SOURCE=$DIR/$LINK ;; esac
done
SCRIPT_DIR=$(CDPATH= cd -P -- "$(dirname "$SOURCE")" && pwd)
INSTALL_ROOT=$(CDPATH= cd -P -- "$SCRIPT_DIR/.." && pwd)
case "$(uname -s)" in
    MINGW*|MSYS*|CYGWIN*) exec "$INSTALL_ROOT/venv/Scripts/legwork.exe" "$@" ;;
    *) exec "$INSTALL_ROOT/venv/bin/legwork" "$@" ;;
esac
LAUNCHER_EOF
}

launcher_text_unix() {
    cat <<'LAUNCHER_EOF'
#!/bin/sh
SOURCE=$0
while [ -L "$SOURCE" ]; do
    DIR=$(CDPATH= cd -P -- "$(dirname "$SOURCE")" && pwd)
    LINK=$(readlink "$SOURCE")
    case "$LINK" in /*) SOURCE=$LINK ;; *) SOURCE=$DIR/$LINK ;; esac
done
SCRIPT_DIR=$(CDPATH= cd -P -- "$(dirname "$SOURCE")" && pwd)
INSTALL_ROOT=$(CDPATH= cd -P -- "$SCRIPT_DIR/.." && pwd)
exec "$INSTALL_ROOT/venv/bin/legwork" "$@"
LAUNCHER_EOF
}

if [ "$UNINSTALL" -eq 1 ]; then
    STEP='uninstall'
    printf '%s\n' 'Step 1/1: Remove the Legwork virtual environment and launchers.'
    marker=$(read_marker) || fail "no valid Legwork install marker at $INSTALL_DIR; nothing was removed"
    case "$SYSTEM_KIND" in
        windows)
            expected_launcher=$(launcher_text_any)
            [ -f "$LAUNCHER" ] && [ -f "$USER_LAUNCHER" ] || fail 'launchers missing; nothing was removed'
            [ "$(cat "$LAUNCHER")" = "$expected_launcher" ] || fail 'private launcher changed; nothing was removed'
            [ "$(cat "$USER_LAUNCHER")" = "$expected_launcher" ] || fail 'user launcher changed; nothing was removed'
            ;;
        unix)
            if [ -e "$LAUNCHER" ] || [ -L "$LAUNCHER" ]; then
                [ ! -L "$LAUNCHER" ] || fail 'private launcher became a symlink; nothing was removed'
                expected_private=$(launcher_text_unix)
                [ "$(cat "$LAUNCHER")" = "$expected_private" ] || fail 'private launcher changed; nothing was removed'
            fi
            if [ -e "$USER_LAUNCHER" ] || [ -L "$USER_LAUNCHER" ]; then
                [ -L "$USER_LAUNCHER" ] || fail 'user launcher is not a symlink; nothing was removed'
                [ "$(readlink "$USER_LAUNCHER")" = "$LAUNCHER" ] || fail 'user launcher changed; nothing was removed'
            fi
            ;;
    esac
    if [ -x "$VENV_DIR/bin/legwork" ]; then
        LEGWORK_HOME="$DATA_HOME" "$VENV_DIR/bin/legwork" setup --remove-native || printf '%s\n' 'Native messaging cleanup was skipped; remove app.legwork.bridge registrations manually.' >&2
    elif [ -x "$VENV_DIR/Scripts/legwork.exe" ]; then
        LEGWORK_HOME="$DATA_HOME" "$VENV_DIR/Scripts/legwork.exe" setup --remove-native || printf '%s\n' 'Native messaging cleanup was skipped; remove app.legwork.bridge registrations manually.' >&2
    fi
    marker_path_added=$(printf '%s' "$marker" | "$JSON_PYTHON" -I -c 'import json,sys; print("1" if json.load(sys.stdin).get("pathAdded") else "0")')
    if [ "$marker_path_added" = '1' ]; then
        profile_file=$HOME/.profile
        if [ -f "$profile_file" ]; then
            profile_tmp=$profile_file.legwork-tmp
            awk '$0 == "# >>> Legwork PATH >>>" {skip=1;next} $0 == "# <<< Legwork PATH <<<" {skip=0;next} !skip {print}' "$profile_file" > "$profile_tmp" || fail 'could not remove installer PATH block'
            mv "$profile_tmp" "$profile_file" || fail 'could not update ~/.profile'
        fi
    fi
    [ ! -d "$VENV_DIR" ] || rm -rf "$VENV_DIR" || fail 'could not remove virtual environment'
    [ ! -f "$MANIFEST" ] || rm -f "$MANIFEST" || fail 'could not remove install metadata'
    [ ! -e "$LAUNCHER" ] || rm -f "$LAUNCHER" || fail 'could not remove private launcher'
    if [ "$SYSTEM_KIND" = windows ]; then
        [ ! -e "$USER_LAUNCHER" ] || rm -f "$USER_LAUNCHER" || fail 'could not remove user launcher'
    else
        [ ! -e "$USER_LAUNCHER" ] && [ ! -L "$USER_LAUNCHER" ] || rm -f "$USER_LAUNCHER" || fail 'could not remove user launcher'
    fi
    rmdir "$BIN_DIR" 2>/dev/null || :
    rmdir "$INSTALL_DIR" 2>/dev/null || :
    printf 'Legwork was uninstalled. Your Legwork data was left alone at %s/.legwork (or LEGWORK_HOME).\n' "$HOME"
    exit 0
fi

STEP='create private install directory and virtual environment'
printf '%s\n' 'Step 2/5: Create a private install directory and its virtual environment.'
marker=''
SOURCE_REQUESTED=0
if [ -e "$INSTALL_DIR" ]; then
    marker=$(read_marker) || fail "install directory exists without a valid Legwork marker: $INSTALL_DIR"
    if [ "$(printf '%s' "$marker" | "$JSON_PYTHON" -I -c 'import json,sys; print(json.load(sys.stdin).get("kind", ""))')" = local ]; then
        [ -n "${LEGWORK_INSTALL_SOURCE:-}" ] || fail 'This install uses a local source; set LEGWORK_INSTALL_SOURCE to upgrade it.'
        requested_source=$(cd "$LEGWORK_INSTALL_SOURCE" && pwd -P) || fail 'could not resolve LEGWORK_INSTALL_SOURCE'
        recorded_source=$(printf '%s' "$marker" | "$JSON_PYTHON" -I -c 'import json,sys; print(json.load(sys.stdin).get("source", ""))')
        [ "$requested_source" = "$recorded_source" ] || fail 'local source changed; refusing to replace the installed source'
    fi
    PATH_ADDED=$(printf '%s' "$marker" | "$JSON_PYTHON" -I -c 'import json,sys; print("1" if json.load(sys.stdin).get("pathAdded") else "0")')
fi
mkdir -p "$INSTALL_DIR" "$BIN_DIR" "$USER_BIN_DIR" || fail "could not create $INSTALL_DIR or launcher directories"
"$PYTHON" -m venv "$VENV_DIR" || fail 'creating the virtual environment failed'
case "$SYSTEM_KIND" in
    windows) PIP=$VENV_DIR/Scripts/pip.exe; VENV_PYTHON=$VENV_DIR/Scripts/python.exe; VENV_LEGWORK=$VENV_DIR/Scripts/legwork.exe ;;
    unix) PIP=$VENV_DIR/bin/pip; VENV_PYTHON=$VENV_DIR/bin/python; VENV_LEGWORK=$VENV_DIR/bin/legwork ;;
esac
JSON_PYTHON=$VENV_PYTHON

STEP='install Legwork into the virtual environment'
printf '%s\n' 'Step 3/5: Install Legwork and its MCP/import extras into the virtual environment.'
SOURCE_DIR=''
if [ -n "${LEGWORK_INSTALL_SOURCE:-}" ]; then
    SOURCE_REQUESTED=1
    [ -d "$LEGWORK_INSTALL_SOURCE" ] || fail 'LEGWORK_INSTALL_SOURCE is not a directory'
    SOURCE_DIR=$(cd "$LEGWORK_INSTALL_SOURCE" && pwd -P) || fail 'could not resolve LEGWORK_INSTALL_SOURCE'
    (cd "$SOURCE_DIR" && "$PIP" install --upgrade '.[mcp,import]') || fail 'pip install from LEGWORK_INSTALL_SOURCE failed'
    INSTALL_KIND=local
elif command -v git >/dev/null 2>&1; then
    "$PIP" install --upgrade "legwork-app[mcp,import] @ git+$REPO_URL@$BRANCH" || fail 'pip install from the Git repository failed'
    INSTALL_KIND=git
else
    repo_path=${REPO_URL#https://github.com/}
    owner=${repo_path%%/*}
    repo=${repo_path#*/}
    repo=${repo%.git}
    archive="https://github.com/$owner/$repo/archive/refs/heads/$BRANCH.zip"
    "$PIP" install --upgrade "legwork-app[mcp,import] @ $archive" || fail 'pip install from the GitHub archive failed'
    INSTALL_KIND=zip
fi

STEP='install user launcher and update PATH'
printf '%s\n' 'Step 4/5: Install the user launcher and add ~/.local/bin to PATH if needed.'
launcher_script=$(launcher_text_any)
if [ -e "$LAUNCHER" ] || [ -L "$LAUNCHER" ]; then
    [ ! -L "$LAUNCHER" ] || fail 'private launcher is a symlink'
    [ "$(cat "$LAUNCHER")" = "$launcher_script" ] || fail 'private launcher changed'
fi
printf '%s\n' "$launcher_script" > "$LAUNCHER"
chmod 755 "$LAUNCHER" || fail 'could not make private launcher executable'
if [ "$SYSTEM_KIND" = windows ]; then
    if [ -e "$USER_LAUNCHER" ] && [ "$(cat "$USER_LAUNCHER")" != "$launcher_script" ]; then fail 'user launcher changed'; fi
    printf '%s\n' "$launcher_script" > "$USER_LAUNCHER"
else
    if [ -e "$USER_LAUNCHER" ] || [ -L "$USER_LAUNCHER" ]; then
        [ -L "$USER_LAUNCHER" ] || fail 'user launcher is not a symlink'
        [ "$(readlink "$USER_LAUNCHER")" = "$LAUNCHER" ] || fail 'user launcher points elsewhere'
    fi
    ln -sfn "$LAUNCHER" "$USER_LAUNCHER" || fail 'could not create user launcher'
fi

case ":${PATH:-}:" in
    *":$USER_BIN_DIR:"*) printf '%s\n' 'The Legwork launcher folder is already on PATH.' ;;
    *)
        if [ "$NO_PATH" -eq 1 ]; then
            printf 'PATH was not changed (--no-path). Add this folder yourself if needed: %s\n' "$USER_BIN_DIR"
        else
            profile_file=$HOME/.profile
            if [ -f "$profile_file" ] && grep -F '>>> Legwork PATH >>>' "$profile_file" >/dev/null 2>&1; then
                if grep -F "$USER_BIN_DIR" "$profile_file" >/dev/null 2>&1; then PATH_ADDED=1; fi
                printf 'PATH setup is already in %s; open a new terminal to use it.\n' "$profile_file"
            else
                {
                    printf '%s\n' '# >>> Legwork PATH >>>'
                    printf 'export PATH="%s:$PATH"\n' "$USER_BIN_DIR"
                    printf '%s\n' '# <<< Legwork PATH <<<'
                } >> "$profile_file" || fail "could not add PATH block to $profile_file"
                PATH_ADDED=1
                printf 'Added the PATH line to %s. Open a new terminal to use it.\n' "$profile_file"
            fi
        fi
        ;;
esac

STEP='write install metadata'
printf '%s\n' 'Recording installer metadata for safe updates and uninstall.'
INSTALL_DIR_ABS=$(cd "$INSTALL_DIR" && pwd -P) || fail 'could not resolve install directory'
BIN_DIR_ABS=$(cd "$INSTALL_DIR/bin" && pwd -P) || fail 'could not resolve launcher directory'
LAUNCHER_ABS=$BIN_DIR_ABS/legwork
USER_BIN_ABS=$(cd "$USER_BIN_DIR" && pwd -P) || fail 'could not resolve user launcher directory'
USER_LAUNCHER_ABS=$USER_BIN_ABS/legwork
"$VENV_PYTHON" -I - "$MANIFEST" "$INSTALL_KIND" "$REPO_URL" "$BRANCH" "$INSTALL_DIR_ABS" "$LAUNCHER_ABS" "$USER_LAUNCHER_ABS" "$PATH_ADDED" "$SOURCE_DIR" <<'PY' || fail 'could not write install metadata'
import json
import pathlib
import sys
manifest, kind, repo, branch, install_dir, launcher, user_launcher, path_added, source = sys.argv[1:]
pathlib.Path(manifest).write_text(json.dumps({
    "kind": kind,
    "repo": repo,
    "branch": branch,
    "installDir": install_dir,
    "launcher": launcher,
    "userLauncher": user_launcher,
    "pathAdded": path_added == "1",
    "source": source,
}), encoding="utf-8")
PY

STEP='run doctor and open the demo'
printf '%s\n' 'Step 5/5: Run the offline install check, then offer the fictional demo.'
"$VENV_PYTHON" -m legwork.cli doctor --offline || fail 'legwork doctor --offline reported a problem'
OPEN_DEMO=0
if [ "$NO_DEMO" -eq 0 ]; then
    if [ "$YES" -eq 1 ] || [ ! -t 0 ]; then
        OPEN_DEMO=1
    else
        printf '%s' 'Open the demo with fictional data now? [Y/n] '
        if IFS= read -r answer; then
            case "$answer" in n|N|no|NO|No) OPEN_DEMO=0 ;; *) OPEN_DEMO=1 ;; esac
        else
            OPEN_DEMO=1
        fi
    fi
fi
if [ "$OPEN_DEMO" -eq 1 ]; then
    "$LAUNCHER" demo || fail 'legwork demo failed'
else
    printf '%s\n' 'Demo skipped. You can open it later with: legwork demo'
fi
printf '\n%s\n' 'Next: legwork serve  (open the dashboard and finish setup in your browser)' '      legwork demo   (explore with fictional data)' 'Uninstall: sh install.sh --uninstall'
