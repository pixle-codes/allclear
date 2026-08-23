import tempfile
import unittest
from pathlib import Path

from .helpers import build_repo
from allclear import core


class CloneProof(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.config = core.default_config()

    def tearDown(self):
        self._tmp.cleanup()

    def test_clean_repo_clones_and_passes(self):
        repo = build_repo(self.root)
        check = core.check_cloneproof(repo, self.config)
        self.assertEqual(check.status, core.OK, check.detail)
        self.assertIn("fresh clone passes", check.detail)

    def test_untracked_dependency_breaks_fresh_clone_only(self):
        """THE load-bearing scenario: in-place suite green, fresh clone red."""
        repo = build_repo(self.root, untracked_dependency=True)
        inplace = core.run_suite(repo, self.config.test_command, self.config.timeout)
        self.assertTrue(inplace[0], "fixture sanity: in-place must pass")
        proof = core.check_cloneproof(repo, self.config)
        self.assertEqual(proof.status, core.FAIL)
        self.assertIn("fresh clone fails", proof.detail)

    def test_untracked_extra_test_causes_count_mismatch(self):
        repo = build_repo(self.root, untracked_extra_test=True)
        checks = core.evaluate(repo, self.config, skip_clone=False)
        proof = next(c for c in checks if c.name == "cloneproof")
        self.assertEqual(proof.status, core.FAIL)
        self.assertIn("count mismatch", proof.detail)
        self.assertIn("2", proof.detail)  # in-place ran 2
        self.assertIn("1", proof.detail)  # clone ran 1

    def test_evaluate_respects_skip_flag(self):
        repo = build_repo(self.root)
        checks = core.evaluate(repo, self.config, skip_clone=True)
        proof = next(c for c in checks if c.name == "cloneproof")
        self.assertEqual(proof.status, core.SKIPPED)

    def test_suite_count_parsing_unittest_and_pytest(self):
        self.assertEqual(core.parse_count("Ran 12 tests in 0.3s"), 12)
        self.assertEqual(core.parse_count("=========== 7 passed in 0.5s ==========="), 7)
        self.assertIsNone(core.parse_count("nothing here"))

    def test_run_suite_timeout_reports_failure(self):
        repo = build_repo(self.root)
        ok, count, detail = core.run_suite(
            repo, ["python3", "-c", "import time; time.sleep(5)"], timeout=1
        )
        self.assertFalse(ok)
        self.assertIsNone(count)
        self.assertIn("timed out", detail)


if __name__ == "__main__":
    unittest.main()
