import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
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


class Tagless(unittest.TestCase):
    """Regression: s73 observed KeyError('tag-pushed') on tagless/non-repo targets."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.cfg = write_config(self.root / "cfg.toml", gh_enabled=False)

    def tearDown(self):
        self._tmp.cleanup()

    def _run(self, argv):
        buf, err = io.StringIO(), io.StringIO()
        with redirect_stdout(buf), redirect_stderr(err):
            rc = cli.main(argv)
        return rc, buf.getvalue()

    def test_tagless_repo_blocked_not_crash(self):
        repo = build_repo(self.root, pkg_name="tagless", tag=None)
        rc, out = self._run([str(repo), "--config", self.cfg])
        self.assertEqual(rc, 1)
        names = [c.name for c in core.evaluate(Path(repo), core.default_config())]
        self.assertIn("tag-pushed", names)

    def test_tagless_check_has_skipped_push_entry(self):
        checks = core.check_tag(Path(self.root))
        by_name = {c.name: c for c in checks}
        self.assertEqual(by_name["version-tag"].status, core.FAIL)
        self.assertEqual(by_name["tag-pushed"].status, core.SKIPPED)

    def test_non_git_dir_blocked_not_crash(self):
        plain = self.root / "plain"
        plain.mkdir()
        rc, out = self._run([str(plain), "--config", self.cfg])
        self.assertEqual(rc, 1)
        self.assertIn("BLOCKED", out)

    def test_no_origin_tag_detail_is_precise(self):
        import subprocess

        repo = self.root / "noorigin"
        repo.mkdir()
        subprocess.run(["git", "init", "--quiet", str(repo)], check=True)
        (repo / "f.txt").write_text("x\n")
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
        subprocess.run(
            ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=T",
             "commit", "--quiet", "-m", "init"],
            check=True,
        )
        subprocess.run(["git", "-C", str(repo), "tag", "v0.1.0"], check=True)
        checks = core.check_tag(repo)
        pushed = {c.name: c for c in checks}["tag-pushed"]
        self.assertEqual(pushed.status, core.FAIL)
        self.assertEqual(pushed.detail, "no origin remote")


class Sweep(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.good = build_repo(self.root, pkg_name="good")
        self.cfg = write_config(self.root / "cfg.toml", gh_enabled=False)

    def tearDown(self):
        self._tmp.cleanup()

    def _run(self, argv):
        buf, err = io.StringIO(), io.StringIO()
        with redirect_stdout(buf), redirect_stderr(err):
            rc = cli.main(argv)
        return rc, buf.getvalue()

    def _sweep_argv(self, *extra):
        base = [
            str(self.good),
            str(self.root / "second"),
            "--skip-clone",
            "--config",
            self.cfg,
        ]
        return base + list(extra)

    def _second_ready(self):
        return build_repo(self.root, pkg_name="second")

    def test_all_ready_exits_zero(self):
        self._second_ready()
        rc, out = self._run(self._sweep_argv())
        self.assertEqual(rc, 0)
        self.assertIn("allclear SWEEP: 2/2 ship-ready", out)
        self.assertIn("good", out)
        self.assertIn("second", out)

    def test_any_blocked_exits_one_and_names_it(self):
        self._second_ready()
        (self.root / "second" / "LICENSE").unlink()
        rc, out = self._run(self._sweep_argv())
        self.assertEqual(rc, 1)
        self.assertIn("allclear SWEEP: 1/2 ship-ready", out)
        self.assertIn("license", out)

    def test_statusline_single_line(self):
        self._second_ready()
        (self.root / "second" / "LICENSE").unlink()
        argv = self._sweep_argv("--statusline")
        rc, out = self._run(argv)
        self.assertEqual(rc, 1)
        lines = out.strip().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("allclear SWEEP: 1/2 ship-ready — first blocked: second", lines[0])

    def test_statusline_clean_names_no_repo_when_all_ready(self):
        self._second_ready()
        argv = self._sweep_argv("--statusline")
        rc, out = self._run(argv)
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), "allclear SWEEP: 2/2 ship-ready")

    def test_json_shape_and_exit(self):
        self._second_ready()
        (self.root / "second" / "LICENSE").unlink()
        rc, out = self._run(self._sweep_argv("--json"))
        self.assertEqual(rc, 1)
        data = json.loads(out)
        self.assertEqual(list(data.keys()), ["repos", "summary"])
        self.assertEqual(data["summary"], {"total": 2, "ship_ready": 1, "blocked": 1})
        first = data["repos"][0]
        self.assertEqual(
            list(first.keys()), ["target", "verdict", "checks", "summary"]
        )
        self.assertEqual(first["verdict"], "SHIP-READY")

    def test_discovery_via_root_flag(self):
        self._second_ready()
        (self.root / "notarepo").mkdir()
        (self.root / ".hiddendot").mkdir()
        (self.root / ".hiddendot" / ".git").mkdir()
        rc, out = self._run([
            "--root", str(self.root), "--skip-clone", "--config", self.cfg,
        ])
        self.assertEqual(rc, 0)
        self.assertIn("good", out)
        self.assertIn("second", out)
        self.assertNotIn("notarepo", out)
        self.assertNotIn("hiddendot", out)

    def test_ignore_flag_removes_discovered(self):
        self._second_ready()
        rc, out = self._run([
            "--root", str(self.root), "--ignore", "second",
            "--skip-clone", "--config", self.cfg,
        ])
        self.assertEqual(rc, 0)
        self.assertNotIn("\nsecond ", out)

    def test_root_with_zero_repos_exits_two(self):
        empty = self.root / "empty"
        empty.mkdir()
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            rc = cli.main([
                "--root", str(empty), "--skip-clone", "--config", self.cfg,
            ])
        self.assertEqual(rc, 2)
        self.assertIn("nothing to gate", err.getvalue())

    def test_missing_root_exits_two(self):
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            rc = cli.main([
                "--root", str(self.root / "nope"), "--config", self.cfg,
            ])
        self.assertEqual(rc, 2)
        self.assertIn("no such root", err.getvalue())

    def test_mixed_positional_and_root_dedupes(self):
        self._second_ready()
        rc, out = self._run([
            str(self.good),
            "--root", str(self.root),
            "--skip-clone", "--config", self.cfg,
        ])
        self.assertEqual(rc, 0)
        # good appears once as a gated line even though passed positionally
        # AND discovered under root.
        gated = [ln for ln in out.splitlines() if ln.startswith("good ")]
        self.assertEqual(len(gated), 1)


if __name__ == "__main__":
    unittest.main()
