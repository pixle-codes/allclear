import tempfile
import unittest
from pathlib import Path
from unittest import mock

from .helpers import build_repo
from allclear import core


class GithubChecks(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.repo = build_repo(self.root)
        self.config = core.default_config()

    def tearDown(self):
        self._tmp.cleanup()

    def test_disabled_config_skips(self):
        self.config.gh_enabled = False
        checks = core.check_github(self.repo, self.config)
        self.assertTrue(all(c.status == core.SKIPPED for c in checks))

    def test_non_github_origin_skips_without_gh_call(self):
        with mock.patch.object(core, "_gh_json") as fake:
            checks = core.check_github(self.repo, self.config)
            fake.assert_not_called()
        self.assertTrue(all(c.status == core.SKIPPED for c in checks))
        self.assertIn("not github", checks[0].detail)

    def test_green_metadata(self):
        data = {
            "description": "Find duplicate files fast.",
            "repositoryTopics": [{"name": "agent-tools"}, {"name": "cli"}],
        }
        with mock.patch.object(core, "_repo_slug", return_value="pixle-codes/widget"), \
                mock.patch.object(core, "_gh_json", return_value=data):
            checks = {c.name: c for c in core.check_github(self.repo, self.config)}
        self.assertEqual(checks["gh-description"].status, core.OK)
        self.assertEqual(checks["gh-topics"].status, core.OK)

    def test_empty_description_fails(self):
        data = {"description": "", "repositoryTopics": [{"name": "agent-tools"}]}
        with mock.patch.object(core, "_repo_slug", return_value="pixle-codes/widget"), \
                mock.patch.object(core, "_gh_json", return_value=data):
            checks = {c.name: c for c in core.check_github(self.repo, self.config)}
        self.assertEqual(checks["gh-description"].status, core.FAIL)
        self.assertEqual(checks["gh-topics"].status, core.OK)

    def test_missing_required_topic_fails(self):
        self.config.required_topics = ["agent-tools", "release"]
        data = {"description": "x", "repositoryTopics": [{"name": "agent-tools"}]}
        with mock.patch.object(core, "_repo_slug", return_value="pixle-codes/widget"), \
                mock.patch.object(core, "_gh_json", return_value=data):
            checks = {c.name: c for c in core.check_github(self.repo, self.config)}
        self.assertEqual(checks["gh-topics"].status, core.FAIL)
        self.assertIn("release", checks["gh-topics"].detail)

    def test_gh_unavailable_warns_never_fake_clean(self):
        with mock.patch.object(core, "_repo_slug", return_value="pixle-codes/widget"), \
                mock.patch.object(core, "_gh_json", return_value=None):
            checks = core.check_github(self.repo, self.config)
        self.assertTrue(all(c.status == core.WARN for c in checks))


if __name__ == "__main__":
    unittest.main()
