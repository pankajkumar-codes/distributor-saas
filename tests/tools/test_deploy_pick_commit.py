"""scripts/deploy/pick_commit.sh (item 31, #756): a rollback deploys only a commit that is already on main."""

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "deploy" / "pick_commit.sh"


def git(cwd, *args) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.in",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.in"}
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture()
def repo(tmp_path):
    """origin with main at c1 <- c2, and a side branch commit that never reached main; a clone at main."""
    origin = tmp_path / "origin"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    for name in ("c1", "c2"):
        (origin / name).write_text(name)
        git(origin, "add", name)
        git(origin, "commit", "-q", "-m", name)
    c1 = git(origin, "rev-parse", "HEAD~1")
    c2 = git(origin, "rev-parse", "HEAD")
    git(origin, "checkout", "-q", "-b", "side")
    (origin / "side").write_text("side")
    git(origin, "add", "side")
    git(origin, "commit", "-q", "-m", "side")
    side = git(origin, "rev-parse", "HEAD")
    git(origin, "checkout", "-q", "main")
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", str(origin), str(clone))
    git(clone, "fetch", "-q", "origin", "side")
    return clone, c1, c2, side, tmp_path


def run(repo, wanted):
    clone, *_, tmp = repo
    out, env_file = tmp / "out", tmp / "env"
    out.write_text("")
    env_file.write_text("")
    r = subprocess.run([str(SCRIPT), wanted], cwd=clone, capture_output=True, text=True,
                       env={**os.environ, "GITHUB_OUTPUT": str(out), "GITHUB_ENV": str(env_file)})
    return r, out.read_text(), env_file.read_text()


def test_empty_keeps_the_latest_main(repo):
    _, _, c2, _, _ = repo
    r, out, env = run(repo, "")
    assert r.returncode == 0, r.stderr
    assert out == f"commit={c2}\n" and env == f"TF_VAR_git_sha={c2}\n"


def test_an_earlier_commit_of_main_is_checked_out(repo):
    clone, c1, _, _, _ = repo
    r, out, env = run(repo, c1[:10])
    assert r.returncode == 0, r.stderr
    assert out == f"commit={c1}\n" and env == f"TF_VAR_git_sha={c1}\n"
    assert git(clone, "rev-parse", "HEAD") == c1


def test_a_commit_that_never_reached_main_is_refused(repo):
    _, _, _, side, _ = repo
    r, out, _ = run(repo, side)
    assert r.returncode == 1 and "not on main" in r.stderr and out == ""


@pytest.mark.parametrize("bad", ["main", "HEAD~1", "abc", "C0FFEE12", "1234567; rm -rf /"])
def test_anything_but_a_commit_id_is_refused(repo, bad):
    r, out, _ = run(repo, bad)
    assert r.returncode == 1 and out == ""


def test_an_unknown_commit_is_refused(repo):
    r, _, _ = run(repo, "deadbeefdeadbeef")
    assert r.returncode == 1 and "No commit" in r.stderr
