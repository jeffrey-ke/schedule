"""This repository is public, and changed from computers other than the owner's: what mustn't get into it, and what mustn't be skipped there."""
import json, os, re, subprocess
import conftest
import pytest

ROOT = conftest.ROOT
OWN = ROOT / "desiderata.toml"
EVERYDAY = {"sleep", "work", "math"}  # words any code has


def git(folder, *args, **options):
    return subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@users.noreply.github.com", *args],
                          capture_output=True, text=True, **options)


def files():
    """Everything git has or is about to get, as text."""
    names = git(ROOT, "ls-files", "--cached", "--others", "--exclude-standard").stdout.splitlines()
    return {n: (ROOT / n).read_text() for n in names if (ROOT / n).is_file() and not n.endswith((".png", ".shortcut", ".min.js", "lock", "-lock.json"))}


# ---- Nothing of the owner's

def test_the_owners_files_stay_out_of_git():
    assert not {"desiderata.toml", "live.toml", "live.bak.toml"} & set(git(ROOT, "ls-files").stdout.splitlines())
    for name in ["desiderata.toml", "live.toml", "live.bak.toml", "live 2026-12-26.toml", "desiderata 2026-12-26.toml", "schedule report 2026-12-26.txt"]:
        assert git(ROOT, "check-ignore", "-q", name).returncode == 0, name


def test_none_of_the_owners_events_are_named():
    if not OWN.exists():
        pytest.skip("only the owner's computer has their events")
    names = set(re.findall(r'(?m)^name = "(.+)"', OWN.read_text())) - EVERYDAY
    for path, text in files().items():
        assert not re.findall(rf"(?i)\b({'|'.join(map(re.escape, names))})\b", text), path


# ---- The hook that looks at what's pushed

@pytest.fixture
def push(tmp_path, monkeypatch):
    """push(files, email) -> whether it got through: one more commit, pushed to an empty repository."""
    for name in [n for n in os.environ if n.startswith("GIT_")]:  # in a commit hook, git says whose commit it is
        monkeypatch.delenv(name)
    here, there = tmp_path / "here", tmp_path / "there"
    git(tmp_path, "init", "-q", "--bare", str(there), check=True)
    git(tmp_path, "init", "-q", "-b", "main", str(here), check=True)

    def push(*names, email="1+t@users.noreply.github.com"):
        for name in names:
            (here / name).parent.mkdir(parents=True, exist_ok=True)
            (here / name).write_text("x")
        git(here, "add", "-A", check=True)
        subprocess.run(["git", "-C", str(here), "-c", "user.name=t", "-c", f"user.email={email}", "-c", "core.hooksPath=/dev/null", "commit", "-qm", "x"], check=True)
        r = git(here, "-c", f"core.hooksPath={ROOT / '.githooks'}", "push", "-q", str(there), "HEAD:main")
        assert (r.returncode == 0) == (not r.stderr), r.stderr
        return r.returncode == 0
    return push


def test_ordinary_work_can_be_pushed(push):
    assert push("solve.py") and push("README.md", "golden/desiderata/week.toml")


def test_a_copy_of_the_owners_schedule_cant_be_pushed_from_any_folder(push):
    assert not push("copies/live 2026-12-26.toml")


def test_a_problem_report_cant_be_pushed(push):
    assert not push("copies/schedule report 2026-12-26.txt")


def test_the_owners_schedule_cant_be_pushed_even_once_its_deleted_again(push):
    assert not push("desiderata.toml")
    assert not push("solve.py")  # it's still in the history


def test_a_personal_address_cant_be_pushed(push):
    assert not push("solve.py", email="someone@example.com")


# ---- On other computers

@pytest.mark.parametrize("where", ["CI", "CLAUDE_CODE_REMOTE"])
def test_what_cant_run_is_a_failure_away_from_the_owners_computer(monkeypatch, where):
    for name in ["CI", "CLAUDE_CODE_REMOTE"]:
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(pytest.skip.Exception):
        conftest.cannot_run("no browser")
    monkeypatch.setenv(where, "true")
    with pytest.raises(pytest.fail.Exception, match="no browser"):
        conftest.cannot_run("no browser")


@pytest.mark.parametrize("remote", [True, False])
def test_a_cloud_session_gets_what_the_tests_need_first(tmp_path, remote):
    for name in ["uv", "npm", "git"]:  # they only say how they were called
        (tmp_path / name).write_text(f'#!/bin/sh\necho {name} "$@" >> "{tmp_path}/called"\n')
        (tmp_path / name).chmod(0o755)
    [entry] = json.loads((ROOT / ".claude" / "settings.json").read_text())["hooks"]["SessionStart"]
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_REMOTE"} | {"PATH": f"{tmp_path}:/usr/bin:/bin", "CLAUDE_PROJECT_DIR": str(ROOT)}
    subprocess.run(entry["hooks"][0]["command"], shell=True, check=True, env=env | ({"CLAUDE_CODE_REMOTE": "true"} if remote else {}))
    called = (tmp_path / "called").read_text() if remote else ""
    assert (tmp_path / "called").exists() == remote
    assert all(what in called for what in ["uv sync", "npm ci --prefix phone", "git config core.hooksPath .githooks"]) == remote
