import tempfile
import unittest
from pathlib import Path

from .helpers import build_repo
from allclear import core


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


if __name__ == "__main__":
    unittest.main()
