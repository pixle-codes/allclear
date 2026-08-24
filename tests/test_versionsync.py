import tempfile
import unittest
from pathlib import Path

from .helpers import _run as helpers_run, build_repo
from allclear import core


class VersionSync(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _write_pyproject(self, repo: Path, body: str):
        # leaves the tree dirty on purpose; version-sync never consults clean
        (repo / "pyproject.toml").write_text(body)

    def test_matching_version_passes(self):
        repo = build_repo(self.root)  # tag v1.0.0
        self._write_pyproject(
            repo, '[project]\nname = "widget"\nversion = "1.0.0"\n'
        )
        check = core.check_version_sync(repo)
        self.assertEqual(check.status, core.OK)
        self.assertIn("v1.0.0", check.detail)

    def test_rotted_metadata_fails_naming_both_sides(self):
        # the s92 live class: pyproject rotted while tags moved on
        repo = build_repo(self.root)
        helpers_run(repo, "tag", "v1.1.0")
        self._write_pyproject(
            repo, '[project]\nname = "widget"\nversion = "1.0.0"\n'
        )
        check = core.check_version_sync(repo)
        self.assertEqual(check.status, core.FAIL)
        self.assertIn("1.0.0", check.detail)
        self.assertIn("v1.1.0", check.detail)

    def test_no_pyproject_skips(self):
        repo = build_repo(self.root)
        check = core.check_version_sync(repo)
        self.assertEqual(check.status, core.SKIPPED)
        self.assertIn("no pyproject.toml", check.detail)

    def test_dynamic_or_missing_version_skips(self):
        repo = build_repo(self.root)
        self._write_pyproject(
            repo, '[project]\nname = "widget"\ndynamic = ["version"]\n'
        )
        check = core.check_version_sync(repo)
        self.assertEqual(check.status, core.SKIPPED)
        self.assertIn("static", check.detail)

    def test_unreadable_toml_fails(self):
        repo = build_repo(self.root)
        self._write_pyproject(repo, "[project\nname == broken")
        check = core.check_version_sync(repo)
        self.assertEqual(check.status, core.FAIL)
        self.assertIn("unreadable pyproject.toml", check.detail)

    def test_no_semver_tags_skips(self):
        repo = build_repo(self.root, tag="wip-tag")
        self._write_pyproject(
            repo, '[project]\nname = "widget"\nversion = "1.0.0"\n'
        )
        check = core.check_version_sync(repo)
        self.assertEqual(check.status, core.SKIPPED)

    def test_newest_semver_tag_wins_over_older_and_nonsemver(self):
        repo = build_repo(self.root, tag=None)
        # v:refname sort must pick v1.2.0 regardless of creatordate ties
        helpers_run(repo, "tag", "v1.0.0")
        helpers_run(repo, "tag", "wip-tag")
        helpers_run(repo, "tag", "v1.2.0")
        self._write_pyproject(
            repo, '[project]\nname = "widget"\nversion = "1.2.0"\n'
        )
        check = core.check_version_sync(repo)
        self.assertEqual(check.status, core.OK)
        self.assertIn("v1.2.0", check.detail)

    def test_non_repository_skips(self):
        plain = self.root / "plain"
        plain.mkdir()
        (plain / "pyproject.toml").write_text(
            '[project]\nname = "x"\nversion = "1.0.0"\n'
        )
        check = core.check_version_sync(plain)
        self.assertEqual(check.status, core.SKIPPED)

    def test_order_sits_between_tag_pushed_and_gh(self):
        self.assertGreater(
            core.CHECK_ORDER.index("version-sync"),
            core.CHECK_ORDER.index("tag-pushed"),
        )
        self.assertLess(
            core.CHECK_ORDER.index("version-sync"),
            core.CHECK_ORDER.index("gh-description"),
        )

    def test_evaluate_emits_full_shape_in_order(self):
        repo = build_repo(self.root)
        results = core.evaluate(repo, core.default_config(), skip_clone=True)
        names = [c.name for c in results]
        self.assertEqual(names, core.CHECK_ORDER)
        by_name = {c.name: c for c in results}
        self.assertEqual(by_name["version-sync"].status, core.SKIPPED)


if __name__ == "__main__":
    unittest.main()
