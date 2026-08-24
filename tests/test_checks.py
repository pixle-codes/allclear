import tempfile
import unittest
from pathlib import Path

from .helpers import _run as helpers_run, build_repo
from allclear import core


def helpers_commit(repo, message):
    helpers_run(repo, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "--quiet", "-m", message)


class GitChecks(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_green_repo_core_checks(self):
        repo = build_repo(self.root)
        checks = {c.name: c for c in core.check_git(repo)}
        self.assertEqual(checks["clean"].status, core.OK)
        self.assertEqual(checks["pushed"].status, core.OK)
        lic = core.check_license(repo)
        self.assertEqual((lic.status, "MIT" in lic.detail), (core.OK, True))
        self.assertEqual(core.check_readme(repo).status, core.OK)

    def test_dirty_tree_fails_clean(self):
        repo = build_repo(self.root, leave_dirty=True)
        checks = {c.name: c for c in core.check_git(repo)}
        self.assertEqual(checks["clean"].status, core.FAIL)
        self.assertIn("1 uncommitted", checks["clean"].detail)
        self.assertEqual(checks["pushed"].status, core.OK)

    def test_ahead_of_upstream(self):
        repo = build_repo(self.root, extra_commit_after_push=True)
        checks = {c.name: c for c in core.check_git(repo)}
        self.assertEqual(checks["pushed"].status, core.FAIL)
        self.assertIn("ahead 1", checks["pushed"].detail)

    def test_no_upstream(self):
        repo = build_repo(self.root, no_upstream=True)
        checks = {c.name: c for c in core.check_git(repo)}
        self.assertEqual(checks["pushed"].status, core.FAIL)
        self.assertIn("no upstream", checks["pushed"].detail)

    def test_not_a_repository(self):
        plain = self.root / "plain"
        plain.mkdir()
        (plain / "x.txt").write_text("hi")
        checks = core.check_git(plain)
        self.assertEqual(checks[0].name, "git")
        self.assertEqual(checks[0].status, core.FAIL)


class MetadataChecks(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_missing_license_fails(self):
        repo = build_repo(self.root)
        (repo / "LICENSE").unlink()
        self.assertEqual(core.check_license(repo).status, core.FAIL)

    def test_unrecognized_license_warns(self):
        repo = build_repo(self.root, license_text="do whatever\n")
        self.assertEqual(core.check_license(repo).status, core.WARN)

    def test_tiny_readme_warns(self):
        repo = build_repo(self.root, readme_bytes=10)
        check = core.check_readme(repo)
        self.assertEqual(check.status, core.WARN)
        self.assertIn("bytes", check.detail)

    def test_tag_checks(self):
        repo = build_repo(self.root)  # v1.0.0 committed AND pushed
        by_name = {c.name: c for c in core.check_tag(repo)}
        self.assertEqual(by_name["version-tag"].status, core.OK)
        self.assertEqual(by_name["tag-pushed"].status, core.OK)
        self.assertEqual(by_name["version-tag"].detail, "v1.0.0")

    def test_non_semver_latest_tag_fails(self):
        repo = build_repo(self.root, tag="wip-tag")
        by_name = {c.name: c for c in core.check_tag(repo)}
        self.assertEqual(by_name["version-tag"].status, core.FAIL)
        self.assertIn("not vX.Y.Z", by_name["version-tag"].detail)

    def test_unpushed_tag_fails(self):
        repo = build_repo(self.root, push_tag=False)
        by_name = {c.name: c for c in core.check_tag(repo)}
        self.assertEqual(by_name["version-tag"].status, core.OK)
        self.assertEqual(by_name["tag-pushed"].status, core.FAIL)

    def test_no_tags_at_all(self):
        repo = build_repo(self.root, tag=None)
        res = core.check_tag(repo)
        self.assertEqual(len(res), 2)
        by_name = {c.name: c for c in res}
        self.assertEqual(by_name["version-tag"].status, core.FAIL)
        # v1.1.0: tag-pushed always emitted so CHECK_ORDER never KeyErrors
        self.assertEqual(by_name["tag-pushed"].status, core.SKIPPED)


class JunkCheck(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _commit_junk(self, repo: Path, relpath: str, content="x\n"):
        p = repo / relpath
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
        helpers_run(repo, "add", relpath)
        helpers_commit(repo, "junk")

    def test_clean_repo_passes(self):
        repo = build_repo(self.root)
        check = core.check_junk(repo)
        self.assertEqual(check.status, core.OK)

    def test_tracked_pycache_fails(self):
        repo = build_repo(self.root)
        # .gitignore covers __pycache__/ so force-add like a swept-in commit
        p = repo / "widget/__pycache__/mod.cpython-313.pyc"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"\x00")
        helpers_run(repo, "add", "-f", "widget/__pycache__/mod.cpython-313.pyc")
        helpers_commit(repo, "oops")
        check = core.check_junk(repo)
        self.assertEqual(check.status, core.FAIL)
        self.assertIn("__pycache__", check.detail)
        self.assertIn("1 tracked artifact", check.detail)

    def test_ignored_but_untracked_pyc_passes(self):
        repo = build_repo(self.root)
        p = repo / "widget/__pycache__/mod.cpython-313.pyc"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"\x00")
        check = core.check_junk(repo)
        self.assertEqual(check.status, core.OK)

    def test_multiple_hits_counted_with_examples(self):
        repo = build_repo(self.root)
        self._commit_junk(repo, ".DS_Store", "\x00\x01")
        self._commit_junk(repo, "widget/node_modules/left-pad/index.js")
        self._commit_junk(repo, "dist/pkg.egg-info/PKG-INFO")
        check = core.check_junk(repo)
        self.assertEqual(check.status, core.FAIL)
        self.assertIn("3 tracked artifact file(s)", check.detail)
        self.assertIn(".DS_Store", check.detail)
        self.assertIn("(+1 more)", check.detail)

    def test_fixtures_exempt(self):
        repo = build_repo(self.root)
        self._commit_junk(repo, "tests/fixtures/tree/node_modules/hidden.py")
        check = core.check_junk(repo)
        self.assertEqual(check.status, core.OK)

    def test_non_repository_skips(self):
        plain = self.root / "plain"
        plain.mkdir()
        (plain / "x.txt").write_text("hi")
        check = core.check_junk(plain)
        self.assertEqual(check.status, core.SKIPPED)

    def test_check_order_places_no_junk_after_readme(self):
        self.assertGreater(
            core.CHECK_ORDER.index("no-junk"), core.CHECK_ORDER.index("readme")
        )
        self.assertLess(
            core.CHECK_ORDER.index("no-junk"), core.CHECK_ORDER.index("suite")
        )


if __name__ == "__main__":
    unittest.main()
