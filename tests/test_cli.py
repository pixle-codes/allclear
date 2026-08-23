import json
import tempfile
import unittest
from pathlib import Path

from .helpers import build_repo
from allclear import cli, core


def write_config(path: Path, gh_enabled: bool):
    path.write_text(
        "[test]\n"
        'command = ["python3", "-m", "unittest", "discover", "-s", "tests", "-t", "."]\n'
        "timeout = 120\n\n"
        "[github]\n"
        f"enabled = {str(gh_enabled).lower()}\n"
    )
    return str(path)


class Cli(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.repo = build_repo(self.root)
        self.cfg_offline = write_config(self.root / "cfg.toml", gh_enabled=False)

    def tearDown(self):
        self._tmp.cleanup()

    def _run(self, argv):
        import io
        from contextlib import redirect_stdout

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli.main(argv)
        return rc, buf.getvalue()

    def test_ship_ready_repo_exits_zero(self):
        rc, out = self._run([str(self.repo), "--config", self.cfg_offline])
        self.assertEqual(rc, 0)
        self.assertIn("SHIP-READY", out)

    def test_blocked_repo_exits_one(self):
        (self.repo / "LICENSE").unlink()
        rc, out = self._run([str(self.repo), "--config", self.cfg_offline])
        self.assertEqual(rc, 1)
        self.assertIn("BLOCKED", out)

    def test_missing_path_exits_two(self):
        from contextlib import redirect_stderr
        import io

        err = io.StringIO()
        with redirect_stderr(err):
            rc = cli.main([str(self.root / "nope"), "--config", self.cfg_offline])
        self.assertEqual(rc, 2)
        self.assertIn("no such path", err.getvalue())

    def test_broken_config_exits_two(self):
        bad = self.root / "bad.toml"
        bad.write_text("[test]\ncommand = 5\n")
        from contextlib import redirect_stderr
        import io

        err = io.StringIO()
        with redirect_stderr(err):
            rc = cli.main([str(self.repo), "--config", str(bad)])
        self.assertEqual(rc, 2)
        self.assertIn("test.command", err.getvalue())

    def test_json_output_shape(self):
        rc, out = self._run(
            [str(self.repo), "--json", "--skip-clone", "--config", self.cfg_offline]
        )
        self.assertEqual(rc, 0)
        payload = json.loads(out)
        self.assertEqual(payload["verdict"], "SHIP-READY")
        names = [c["name"] for c in payload["checks"]]
        self.assertEqual(names, core.CHECK_ORDER)
        statuses = {c["status"] for c in payload["checks"]}
        self.assertNotIn("fail", statuses)
        proof = next(c for c in payload["checks"] if c["name"] == "cloneproof")
        self.assertEqual(proof["status"], "skipped")
        skipped = [c["name"] for c in payload["checks"] if c["status"] == "skipped"]
        self.assertIn("gh-description", skipped)

    def test_statusline_single_line(self):
        rc, out = self._run(
            [str(self.repo), "--statusline", "--config", self.cfg_offline]
        )
        self.assertEqual(rc, 0)
        line = out.strip()
        self.assertTrue(line.startswith("allclear SHIP-READY:"), line)
        self.assertNotIn("\n", line)


class Statusline(unittest.TestCase):
    def test_blocked_names_first_failure(self):
        checks = [
            core.Check("clean", core.OK, ""),
            core.Check("pushed", core.FAIL, "ahead 2, behind 0"),
            core.Check("license", core.WARN, "unrecognized"),
        ]
        line = core.statusline(checks)
        self.assertEqual(line, "allclear BLOCKED: 1 fail, 1 warn — first: pushed (ahead 2, behind 0)")

    def test_ready_counts_skips_as_absent(self):
        checks = [
            core.Check("clean", core.OK, ""),
            core.Check("gh-topics", core.SKIPPED, "disabled"),
        ]
        self.assertEqual(core.statusline(checks), "allclear SHIP-READY: 1/1 checks")


if __name__ == "__main__":
    unittest.main()
