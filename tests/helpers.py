"""Hermetic git-repo fixtures for allclear tests (local bare remotes, offline)."""

import subprocess
from pathlib import Path


def _run(repo: Path, *args):
    proc = subprocess.run(
        ["git", *args], cwd=str(repo), capture_output=True, text=True
    )
    assert proc.returncode == 0, f"git {args} failed: {proc.stderr}"
    return proc


def build_repo(
    root: Path,
    *,
    license_text: str = "MIT License\n\nPermission is hereby granted, free of charge.\n",
    readme_bytes: int = 400,
    tag: str = "v1.0.0",
    push_tag: bool = True,
    extra_commit_after_push: bool = False,
    untracked_dependency: bool = False,
    untracked_extra_test: bool = False,
    leave_dirty: bool = False,
    no_upstream: bool = False,
    pkg_name: str = "widget",
):
    """Creates a realistic minimal repo under root/widget with a bare remote."""
    repo = root / pkg_name
    remote = root / f"{pkg_name}-remote.git"
    repo.mkdir(parents=True)
    subprocess.run(["git", "init", "--quiet", str(repo)], check=True)
    _run(repo, "config", "user.email", "t@t")
    _run(repo, "config", "user.name", "T")
    subprocess.run(["git", "init", "--bare", "--quiet", str(remote)], check=True)

    (repo / ".gitignore").write_text("__pycache__/\n*.pyc\n")
    (repo / "LICENSE").write_text(license_text)
    body_txt = "# widget\n\n" + ("All about this package. " * 40)
    if readme_bytes < len(body_txt):
        body_txt = ("x" * max(readme_bytes - 10, 1)) + "\n# w\n"
    (repo / "README.md").write_text(body_txt)
    pkg = repo / pkg_name
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    tests = repo / "tests"
    tests.mkdir()
    (tests / "__init__.py").write_text("")
    body = "import unittest\n\n"
    if untracked_dependency:
        body += "from . import secret_helper\n\n"
    body += (
        "class T(unittest.TestCase):\n"
        "    def test_ok(self):\n"
        "        self.assertTrue(True)\n"
    )
    (tests / "test_basic.py").write_text(body)

    _run(repo, "add", "-A")
    _run(repo, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "--quiet", "-m", "init")
    if untracked_dependency:
        # present in the worktree, NEVER committed -> fresh clones break.
        # Written AFTER the commit or `add -A` would sweep it in (fixture bug).
        (tests / "secret_helper.py").write_text("VALUE = 42\n")
    if untracked_extra_test:
        # committed one test; this second file stays untracked so in-place
        # discovery finds MORE tests than the clone does
        (tests / "test_extra.py").write_text(
            "import unittest\n\n"
            "class X(unittest.TestCase):\n"
            "    def test_more(self):\n"
            "        self.assertTrue(True)\n"
        )
    if not no_upstream:
        _run(repo, "remote", "add", "origin", str(remote))
        _run(repo, "push", "--quiet", "-u", "origin", "HEAD")
    if tag:
        _run(repo, "tag", tag)
        if push_tag and not no_upstream:
            _run(repo, "push", "--quiet", "origin", tag)
    if extra_commit_after_push:
        (repo / "NOTES.md").write_text("wip\n")
        _run(repo, "add", "-A")
        _run(repo, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "--quiet", "-m", "wip")
    if leave_dirty:
        (repo / "SCRATCH.txt").write_text("uncommitted\n")
    return repo
