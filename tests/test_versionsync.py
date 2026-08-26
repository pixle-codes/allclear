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
        # v1.4.0: detail widened -- absence is judged across BOTH sources
        repo = build_repo(self.root)
        check = core.check_version_sync(repo)
        self.assertEqual(check.status, core.SKIPPED)
        self.assertIn("no declared version", check.detail)

    def test_dynamic_or_missing_version_skips(self):
        repo = build_repo(self.root)
        self._write_pyproject(
            repo, '[project]\nname = "widget"\ndynamic = ["version"]\n'
        )
        check = core.check_version_sync(repo)
        self.assertEqual(check.status, core.SKIPPED)
        self.assertIn("no declared version", check.detail)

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


class VersionSyncInitDeclarations(unittest.TestCase):
    """v1.4.0: __init__.py __version__ literals are packaging truth too.

    Live demand: frontburner s101 shipped v1.4.0 while __init__ said 1.3.0;
    jog v1.3.0 found __init__ saying 1.1.0 since v1.2.0; muster s137 had
    __init__ lagging pyproject while version-sync read ONLY pyproject and
    honestly skipped every no-pyproject repo -- exactly where rot landed.
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _set_pkg_version(self, repo: Path, pkg: str, text: str):
        init = repo / pkg / "__init__.py"
        init.write_text(text)

    def test_stale_init_without_pyproject_fails_naming_file(self):
        # THE frontburner/jog killer shape: no pyproject, __init__ rotted
        repo = build_repo(self.root)
        helpers_run(repo, "tag", "v1.1.0")
        self._set_pkg_version(repo, "widget", '__version__ = "1.0.0"\n')
        check = core.check_version_sync(repo)
        self.assertEqual(check.status, core.FAIL)
        self.assertIn("widget/__init__.py", check.detail)
        self.assertIn("1.0.0", check.detail)
        self.assertIn("v1.1.0", check.detail)

    def test_fresh_init_without_pyproject_passes(self):
        repo = build_repo(self.root)
        self._set_pkg_version(repo, "widget", '__version__ = "1.0.0"\n')
        check = core.check_version_sync(repo)
        self.assertEqual(check.status, core.OK)
        self.assertIn("v1.0.0", check.detail)

    def test_single_quoted_and_typed_annotations_parse(self):
        repo = build_repo(self.root)
        helpers_run(repo, "tag", "v2.0.0")
        self._set_pkg_version(
            repo, "widget", '__version__: str = \'1.0.0\'\n'
        )
        check = core.check_version_sync(repo)
        self.assertEqual(check.status, core.FAIL)

    def test_pyproject_and_init_agree_passes_listing_both(self):
        repo = build_repo(self.root)
        self._set_pkg_version(repo, "widget", '__version__ = "1.0.0"\n')
        (repo / "pyproject.toml").write_text(
            '[project]\nname = "w"\nversion = "1.0.0"\n'
        )
        check = core.check_version_sync(repo)
        self.assertEqual(check.status, core.OK)
        self.assertIn("pyproject.toml", check.detail)
        self.assertIn("widget/__init__.py", check.detail)

    def test_pyproject_stale_while_init_matches_tag_fails(self):
        # the muster s137 double-truth class, other half
        repo = build_repo(self.root)
        helpers_run(repo, "tag", "v1.1.0")
        self._set_pkg_version(repo, "widget", '__version__ = "1.1.0"\n')
        (repo / "pyproject.toml").write_text(
            '[project]\nname = "w"\nversion = "1.0.0"\n'
        )
        check = core.check_version_sync(repo)
        self.assertEqual(check.status, core.FAIL)
        self.assertIn("pyproject.toml", check.detail)
        self.assertIn("1.0.0", check.detail)

    def test_fixture_trees_are_exempt(self):
        # scanner-style repos commit synthetic trees (s34/s92 precedent);
        # a fake package version inside fixtures/ must never gate a ship
        repo = build_repo(self.root)
        fake = repo / "tests" / "fixtures" / "fakepkg"
        fake.mkdir(parents=True)
        (fake / "__init__.py").write_text('__version__ = "9.9.9"\n')
        check = core.check_version_sync(repo)
        self.assertEqual(check.status, core.SKIPPED)

    def test_unparseable_init_version_fails_naming_value(self):
        repo = build_repo(self.root)
        self._set_pkg_version(repo, "widget", '__version__ = "1.0"\n')
        check = core.check_version_sync(repo)
        self.assertEqual(check.status, core.FAIL)
        self.assertIn("widget/__init__.py", check.detail)
        self.assertIn("1.0", check.detail)

    def test_unreadable_init_fails_naming_path(self):
        import os
        import stat
        repo = build_repo(self.root)
        self._set_pkg_version(repo, "widget", '__version__ = "1.0.0"\n')
        init = repo / "widget" / "__init__.py"
        os.chmod(init, 0o000)
        try:
            check = core.check_version_sync(repo)
        finally:
            os.chmod(init, stat.S_IRUSR | stat.S_IWUSR)
        self.assertEqual(check.status, core.FAIL)
        self.assertIn("widget/__init__.py", check.detail)

    def test_dynamic_pyproject_but_init_declares_is_verified(self):
        # flit/hatch-style dynamic projects keep truth in __init__; the
        # old check skipped them wholesale, the new one verifies
        repo = build_repo(self.root)
        helpers_run(repo, "tag", "v1.1.0")
        self._set_pkg_version(repo, "widget", '__version__ = "1.0.0"\n')
        (repo / "pyproject.toml").write_text(
            '[project]\nname = "w"\ndynamic = ["version"]\n'
        )
        check = core.check_version_sync(repo)
        self.assertEqual(check.status, core.FAIL)
        self.assertIn("widget/__init__.py", check.detail)

    def test_venv_and_dotdirs_pruned(self):
        repo = build_repo(self.root)
        junk = repo / ".venv" / "lib" / "stalepkg"
        junk.mkdir(parents=True)
        (junk / "__init__.py").write_text('__version__ = "0.0.1"\n')
        check = core.check_version_sync(repo)
        self.assertNotIn("0.0.1", check.detail)
