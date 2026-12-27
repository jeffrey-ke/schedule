"""The hook that asks Claude about tests and docs when it finishes (.claude/hooks/remind.py), in a repository of its own."""
import json, pathlib, shutil, subprocess, sys
import pytest

HOOK = pathlib.Path(__file__).resolve().parents[1] / ".claude" / "hooks" / "remind.py"
FILES = ["solve.py", "static/index.html", "phone/app.js", "phone/PLAN.md", "tests/test_solve.py", "README.md", "DESIGN.md"]


class Repo:
    def __init__(self, root):
        self.root = root
        (root / ".claude" / "hooks").mkdir(parents=True)
        shutil.copy(HOOK, root / ".claude" / "hooks")
        for path in FILES:
            (root / path).parent.mkdir(exist_ok=True)
            (root / path).write_text("first\n")
        self.git("init", "-q")
        self.commit()

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "core.hooksPath=/dev/null", *args],
                       check=True, capture_output=True)

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-q", "-m", "x")

    def change(self, *paths):
        for path in paths:
            with open(self.root / path, "a") as f:
                f.write("more\n")

    def finish(self, again=False):
        """What the hook says when Claude finishes. "" when it lets it."""
        r = subprocess.run([sys.executable, str(self.root / ".claude/hooks/remind.py")], input=json.dumps({"stop_hook_active": again}),
                           capture_output=True, text=True)
        assert r.returncode == (2 if r.stderr else 0), r.stderr
        return r.stderr


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path)


@pytest.mark.parametrize("app", ["solve.py", "static/index.html", "phone/app.js"])
def test_it_asks_when_only_the_app_changed(repo, app):
    repo.change(app)
    said = repo.finish()
    assert app in said and "tests/" in said and "README.md" in said
    assert repo.finish(again=True) == repo.finish() == ""  # once per change


def test_it_asks_only_for_what_wasnt_touched(repo):
    repo.change("solve.py", "tests/test_solve.py")
    said = repo.finish()
    assert "README.md" in said and "tests/" not in said
    repo.change("solve.py", "DESIGN.md", "tests/test_solve.py")
    assert repo.finish() == ""


def test_each_round_needs_its_own_tests_and_docs(repo):
    """Not only since the last commit: earlier edits that wait for one don't count for later work."""
    repo.change("solve.py", "tests/test_solve.py", "README.md")
    assert repo.finish() == ""
    repo.change("phone/app.js")
    said = repo.finish()
    assert "phone/app.js" in said and "solve.py" not in said and "tests/" in said and "README.md" in said


def test_work_committed_before_finishing_still_counts(repo):
    assert repo.finish() == ""
    repo.change("solve.py")
    repo.commit()
    assert "solve.py" in repo.finish()


def test_committing_what_it_already_asked_about_is_quiet(repo):
    repo.change("solve.py")
    assert repo.finish()
    repo.commit()
    assert repo.finish() == ""


def test_a_new_file_or_a_deleted_one_is_a_change(repo):
    assert repo.finish() == ""
    (repo.root / "phone" / "new.js").write_text("x")
    assert "phone/new.js" in repo.finish()
    (repo.root / "static" / "index.html").unlink()
    assert "static/index.html" in repo.finish()


def test_docs_plans_and_answers_need_nothing(repo):
    assert repo.finish() == ""
    repo.change("README.md", "phone/PLAN.md", "tests/test_solve.py")
    assert repo.finish() == ""
