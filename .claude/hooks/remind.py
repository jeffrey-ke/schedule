"""Stop hook: app code changed since Claude last finished, but not the tests or the docs? Ask Claude about it, once per change."""
import json, pathlib, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parents[2]


def git(*args, **options):
    return subprocess.run(["git", "-C", str(ROOT), "-c", "core.quotePath=false", *args], capture_output=True, text=True, check=True, **options).stdout


def is_app(path):
    return path.startswith("static/") or path.startswith("phone/") and path.endswith((".js", ".mjs")) or path.endswith(".py") and "/" not in path


def on_disk():
    """{path: a hash of what's in it} for everything that isn't ignored."""
    paths = [p for p in git("ls-files", "--cached", "--others", "--exclude-standard").splitlines() if (ROOT / p).is_file()]
    return dict(zip(paths, git("hash-object", "--stdin-paths", input="\n".join(paths)).split()))


def committed():
    return {line.split("\t")[1]: line.split()[2] for line in git("ls-tree", "-r", "HEAD").splitlines()}


again = json.load(sys.stdin).get("stop_hook_active")  # Claude is finishing after this reminder
seen = ROOT / git("rev-parse", "--git-path", "claude-last-finish.json").strip()
before, now = json.loads(seen.read_text()) if seen.exists() else committed(), on_disk()
seen.write_text(json.dumps(now))

changed = {p for p in before.keys() | now.keys() if before.get(p) != now.get(p)}
app = sorted(filter(is_app, changed))
missing = [what for what, touched in [
    ("the tests (tests/)", any(p.startswith("tests/") for p in changed)),
    ("the docs (README.md for behaviour, DESIGN.md for promises and structure)", changed & {"README.md", "DESIGN.md"}),
] if not touched]
if app and missing and not again:
    print(f"Changed: {', '.join(app)}. Not changed: {' or '.join(missing)}. Update what this change makes wrong or leaves "
          "untested, or tell the user in a line why nothing is needed. Don't edit just to satisfy this reminder.", file=sys.stderr)
    sys.exit(2)
