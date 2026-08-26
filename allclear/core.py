"""allclear — mechanical release gate for a single repository."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

OK = "ok"
WARN = "warn"
FAIL = "fail"
SKIPPED = "skipped"

DEFAULT_TEST_COMMAND = ["python3", "-m", "unittest", "discover", "-s", "tests", "-t", "."]
DEFAULT_TIMEOUT = 180
DEFAULT_REQUIRED_TOPICS = ["agent-tools"]

_TAG_RE = re.compile(r"^v\d+\.\d+\.\d+$")
_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")
_INIT_VERSION_RE = re.compile(
    r'^__version__(?:\s*:\s*str)?\s*=\s*["\']([^"\']+)["\']', re.MULTILINE
)
_VERSION_SCAN_PRUNE_DIRS = {
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    "dist",
    "build",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
}
_VERSION_SCAN_MAX_INITS = 500
_UNITTEST_RAN = re.compile(r"Ran (\d+) tests?")
_PYTEST_PASSED = re.compile(r"(\d+) passed")

_JUNK_DIR_SEGMENTS = {
    "__pycache__",
    "node_modules",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
}
_JUNK_SUFFIXES = (".pyc", ".pyo")
_JUNK_NAMES = {".DS_Store", "Thumbs.db"}
# scanner-style repos legitimately commit synthetic trees here (s34 lesson)
_JUNK_EXEMPT_SEGMENT = "fixtures"


def _is_junk_path(path: str) -> bool:
    parts = path.split("/")
    base = parts[-1]
    if any(seg in _JUNK_DIR_SEGMENTS for seg in parts[:-1]):
        return True
    if any(seg.endswith(".egg-info") for seg in parts[:-1]):
        return True
    if base.endswith(_JUNK_SUFFIXES) or base in _JUNK_NAMES:
        return True
    return False


def check_junk(repo: Path) -> Check:
    """Tracked build artifacts block ship: every future clone inherits them."""
    ls = _git(repo, "ls-files", "--cached")
    if ls.returncode != 0:
        return Check("no-junk", SKIPPED, "not a git repository")
    hits = []
    for line in (ls.stdout or "").splitlines():
        line = line.strip()
        if not line:
            continue
        if not _is_junk_path(line):
            continue
        if _JUNK_EXEMPT_SEGMENT in line.split("/")[:-1]:
            continue
        hits.append(line)
    if not hits:
        return Check("no-junk", OK, "no tracked build artifacts")
    shown = ", ".join(hits[:2])
    more = len(hits) - 2
    detail = f"{len(hits)} tracked artifact file(s): {shown}"
    if more > 0:
        detail += f" (+{more} more)"
    return Check("no-junk", FAIL, detail[:200])

_LICENSE_HINTS = [
    ("Apache License", "Apache-2.0"),
    ("MIT License", "MIT"),
    ("Permission is hereby granted, free of charge", "MIT"),
    ("GNU GENERAL PUBLIC LICENSE", "GPL"),
    ("GNU LESSER GENERAL PUBLIC LICENSE", "LGPL"),
    ("BSD", "BSD"),
    ("ISC License", "ISC"),
    ("Mozilla Public License", "MPL-2.0"),
    ("Boost Software License", "BSL-1.0"),
    ("The Unlicense", "Unlicense"),
]


@dataclass
class Check:
    name: str
    status: str
    detail: str


@dataclass
class Config:
    test_command: list
    timeout: int
    gh_enabled: bool
    required_topics: list


def default_config() -> Config:
    return Config(
        test_command=list(DEFAULT_TEST_COMMAND),
        timeout=DEFAULT_TIMEOUT,
        gh_enabled=True,
        required_topics=list(DEFAULT_REQUIRED_TOPICS),
    )


def load_config(explicit=None) -> tuple:
    """Returns (Config, source_path_or_None). Bad file raises ValueError."""
    cfg = default_config()
    path = Path(explicit) if explicit else Path.home() / ".config" / "allclear" / "config.toml"
    if not path.is_file():
        return cfg, None
    try:
        import tomllib
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"unreadable config {path}: {exc}") from exc
    test = data.get("test") or {}
    if "command" in test:
        cmd = test["command"]
        if isinstance(cmd, str):
            cmd = cmd.split()
        if not isinstance(cmd, list) or not all(isinstance(p, str) for p in cmd) or not cmd:
            raise ValueError("test.command must be a non-empty list of strings")
        cfg.test_command = cmd
    if "timeout" in test:
        t = test["timeout"]
        if not isinstance(t, int) or t <= 0:
            raise ValueError("test.timeout must be a positive integer")
        cfg.timeout = t
    gh = data.get("github") or {}
    if "enabled" in gh:
        cfg.gh_enabled = bool(gh["enabled"])
    if "required_topics" in gh:
        topics = gh["required_topics"]
        if not isinstance(topics, list) or not all(isinstance(t, str) for t in topics):
            raise ValueError("github.required_topics must be a list of strings")
        cfg.required_topics = topics
    return cfg, str(path)


def _git(repo: Path, *args, timeout=30):
    """Runs git in repo; returns CompletedProcess (never raises on nonzero)."""
    try:
        return subprocess.run(
            ["git", *args], cwd=str(repo), capture_output=True, text=True, timeout=timeout
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return subprocess.CompletedProcess(["git"], 127, "", str(exc))


def parse_count(output: str):
    m = _UNITTEST_RAN.search(output)
    if m:
        return int(m.group(1))
    m = _PYTEST_PASSED.search(output)
    if m:
        return int(m.group(1))
    return None


def run_suite(repo: Path, command: list, timeout: int):
    """Runs the suite; returns (ok, count_or_None, detail)."""
    try:
        proc = subprocess.run(
            command, cwd=str(repo), capture_output=True, text=True, timeout=timeout
        )
    except subprocess.TimeoutExpired:
        return False, None, f"timed out after {timeout}s"
    except OSError as exc:
        return False, None, f"cannot run command: {exc}"
    merged = (proc.stdout or "") + (proc.stderr or "")
    count = parse_count(merged)
    if proc.returncode != 0:
        tail = merged.strip().splitlines()[-1] if merged.strip() else f"exit {proc.returncode}"
        return False, count, f"suite failed: {tail[:120]}"
    if count is None:
        return True, None, "passed (no recognizable count line)"
    return True, count, f"{count} tests"


def check_git(repo: Path) -> list:
    checks = []
    if not (repo / ".git").exists():
        probe = _git(repo, "rev-parse", "--git-dir")
        if probe.returncode != 0:
            return [Check("git", FAIL, "not a git repository")]

    st = _git(repo, "status", "--porcelain")
    dirty = [ln for ln in (st.stdout or "").splitlines() if ln.strip()]
    checks.append(
        Check("clean", OK, "working tree clean")
        if not dirty
        else Check("clean", FAIL, f"{len(dirty)} uncommitted change(s)")
    )

    up = _git(repo, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    if up.returncode != 0:
        checks.append(Check("pushed", FAIL, "no upstream branch configured"))
    else:
        ahead = _git(repo, "rev-list", "--count", "@{u}..HEAD").stdout.strip() or "?"
        behind = _git(repo, "rev-list", "--count", "HEAD..@{u}").stdout.strip() or "?"
        if ahead == "0" and behind == "0":
            checks.append(Check("pushed", OK, "in sync with upstream"))
        else:
            checks.append(Check("pushed", FAIL, f"ahead {ahead}, behind {behind}"))
    return checks


def check_license(repo: Path) -> Check:
    for name in ("LICENSE", "LICENSE.md", "LICENSE.txt", "COPYING"):
        p = repo / name
        if p.is_file():
            try:
                head = p.read_text(errors="replace")[:2000].upper()
            except OSError:
                return Check("license", WARN, f"{name} unreadable")
            for needle, spdx in _LICENSE_HINTS:
                if needle.upper() in head:
                    return Check("license", OK, f"{name} ({spdx})")
            return Check("license", WARN, f"{name} present but license type unrecognized")
    return Check("license", FAIL, "no LICENSE file")


def check_readme(repo: Path) -> Check:
    for name in ("README.md", "README.rst", "README.txt", "README"):
        p = repo / name
        if p.is_file():
            size = p.stat().st_size
            if size < 200:
                return Check("readme", WARN, f"{name} is only {size} bytes")
            return Check("readme", OK, f"{name} ({size} bytes)")
    return Check("readme", FAIL, "no README")


def check_tag(repo: Path) -> list:
    tags = _git(repo, "tag", "--list", "--sort=-creatordate").stdout.split()
    if not tags:
        return [
            Check("version-tag", FAIL, "no tags (expected vX.Y.Z)"),
            Check("tag-pushed", SKIPPED, "no tags to push"),
        ]
    latest = tags[0]
    out = []
    if _TAG_RE.match(latest):
        out.append(Check("version-tag", OK, latest))
    else:
        out.append(Check("version-tag", FAIL, f"latest tag '{latest}' is not vX.Y.Z"))
    has_origin = (
        _git(repo, "remote", "get-url", "origin").returncode == 0
    )
    if not has_origin:
        out.append(Check("tag-pushed", FAIL, "no origin remote"))
        return out
    remote_tags = _git(repo, "ls-remote", "--tags", "origin", timeout=60).stdout
    if f"refs/tags/{latest}" in remote_tags:
        out.append(Check("tag-pushed", OK, f"{latest} on origin"))
    else:
        out.append(Check("tag-pushed", FAIL, f"{latest} missing on origin"))
    return out


def _init_version_declarations(repo: Path) -> tuple:
    """Scans the tree for __init__.py __version__ literals.

    Returns ({display_path: raw_version}, [problem_messages]). fixtures/
    trees are exempt (scanner repos legitimately commit synthetic trees,
    s34/s92 precedent); dot-dirs, venvs and build dirs are pruned.
    """
    found = {}
    problems = []
    scanned = 0
    for dirpath, dirnames, filenames in os.walk(repo):
        rel = os.path.relpath(dirpath, repo)
        parts = () if rel == "." else tuple(rel.split(os.sep))
        if "fixtures" in parts:
            dirnames[:] = []
            continue
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in _VERSION_SCAN_PRUNE_DIRS
            and not d.startswith(".")
            and not d.endswith(".egg-info")
        )
        if "__init__.py" not in filenames:
            continue
        scanned += 1
        if scanned > _VERSION_SCAN_MAX_INITS:
            problems.append(
                f"__init__.py scan cap hit ({_VERSION_SCAN_MAX_INITS}); "
                "declared-version results incomplete"
            )
            break
        p = Path(dirpath) / "__init__.py"
        display = str(Path(rel) / "__init__.py")
        try:
            text = p.read_text(errors="replace")
        except OSError as exc:
            problems.append(f"unreadable {display}: {exc}")
            continue
        m = _INIT_VERSION_RE.search(text)
        if m:
            found[display] = m.group(1).strip()
    return found, problems


def check_version_sync(repo: Path) -> Check:
    """Every DECLARED version must match the latest vX.Y.Z tag (s92 rot class).

    Declared sources: pyproject.toml [project].version (static only) plus
    every __init__.py __version__ literal. v1.4.0 closes the blind spot
    where no-pyproject repos shipped stale __init__ truth unchecked
    (frontburner s101 / jog v1.3.0 / muster s137 live incidents).
    """
    py = repo / "pyproject.toml"
    declared = {}
    if py.is_file():
        try:
            import tomllib
            with open(py, "rb") as fh:
                data = tomllib.load(fh)
        except (OSError, tomllib.TOMLDecodeError) as exc:
            return Check("version-sync", FAIL, f"unreadable pyproject.toml: {exc}"[:200])
        project = data.get("project")
        version = (project or {}).get("version") if isinstance(project, dict) else None
        # dynamic versions can't be verified from pyproject itself, but a
        # package __init__ __version__ still can -- collected below either way
        if isinstance(version, str) and version.strip():
            declared["pyproject.toml"] = version.strip()
    inits, problems = _init_version_declarations(repo)
    for src, ver in sorted(inits.items()):
        if _SEMVER_RE.match(ver.lstrip("v")):
            declared[src] = ver
        else:
            problems.append(f"unparseable __version__ in {src}: '{ver}'")
    if problems:
        return Check("version-sync", FAIL, "; ".join(problems)[:200])
    if not declared:
        # nothing declared anywhere: can't fail what was never promised
        # (toolvitals absent=warn precedent)
        return Check(
            "version-sync",
            SKIPPED,
            "no declared version (looked for pyproject [project].version "
            "and __init__.py __version__)",
        )
    tags = [
        t
        for t in _git(repo, "tag", "--list", "--sort=-v:refname").stdout.split()
        if _TAG_RE.match(t)
    ]
    if not tags:
        return Check("version-sync", SKIPPED, "no vX.Y.Z tags to compare against")
    latest = tags[0]
    mismatches = [
        f"{src} declares {ver} != {latest}"
        for src, ver in sorted(declared.items())
        if ver.lstrip("v") != latest[1:]
    ]
    if mismatches:
        return Check(
            "version-sync",
            FAIL,
            ("metadata lies to installers: " + "; ".join(mismatches))[:200],
        )
    srcs = ", ".join(sorted(declared))
    return Check("version-sync", OK, f"{latest} matches {srcs}")


def discover(root: Path) -> list:
    """Direct children of root that are git repositories, sorted by name."""
    found = []
    for child in sorted(root.iterdir(), key=lambda p: p.name):
        if not child.is_dir() or child.name.startswith("."):
            continue
        if (child / ".git").exists():
            found.append(child)
    return found


def check_cloneproof(repo: Path, config: Config) -> Check:
    with tempfile.TemporaryDirectory(prefix="allclear-clone-") as tmp:
        clone_dir = Path(tmp) / "clone"
        cp = _git(repo, "clone", "--quiet", str(repo.resolve()), str(clone_dir), timeout=config.timeout)
        if cp.returncode != 0:
            return Check("cloneproof", FAIL, f"clone failed: {(cp.stderr or '').strip()[-120:]}")
        ok, count, detail = run_suite(clone_dir, config.test_command, config.timeout)
        if not ok:
            return Check("cloneproof", FAIL, f"fresh clone fails its own suite: {detail}")
        return Check("cloneproof", OK, f"fresh clone passes ({detail})")


def _gh_json(args: list):
    try:
        proc = subprocess.run(
            ["gh", *args], capture_output=True, text=True, timeout=60
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    import json
    try:
        return json.loads(proc.stdout)
    except ValueError:
        return None


def _repo_slug(repo: Path):
    rem = _git(repo, "remote", "get-url", "origin").stdout.strip()
    m = re.search(r"github\.com[:/](.+?)(?:\.git)?$", rem)
    return m.group(1) if m else None


def check_github(repo: Path, config: Config) -> list:
    if not config.gh_enabled:
        return [
            Check("gh-description", SKIPPED, "github checks disabled"),
            Check("gh-topics", SKIPPED, "github checks disabled"),
        ]
    slug = _repo_slug(repo)
    if not slug:
        return [
            Check("gh-description", SKIPPED, "origin is not github"),
            Check("gh-topics", SKIPPED, "origin is not github"),
        ]
    data = _gh_json(["repo", "view", slug, "--json", "description,repositoryTopics"])
    if data is None:
        return [
            Check("gh-description", WARN, "could not verify (gh unavailable or failed)"),
            Check("gh-topics", WARN, "could not verify (gh unavailable or failed)"),
        ]
    desc = (data.get("description") or "").strip()
    if desc:
        dcheck = Check("gh-description", OK, desc[:60])
    else:
        dcheck = Check("gh-description", FAIL, "repository description is empty")
    have = {t.get("name", "").lower() for t in data.get("repositoryTopics") or []}
    missing = [t for t in config.required_topics if t.lower() not in have]
    if missing:
        tcheck = Check("gh-topics", FAIL, f"missing topic(s): {', '.join(missing)}")
    else:
        tcheck = Check("gh-topics", OK, ", ".join(config.required_topics))
    return [dcheck, tcheck]


CHECK_ORDER = [
    "clean",
    "pushed",
    "license",
    "readme",
    "no-junk",
    "suite",
    "cloneproof",
    "version-tag",
    "tag-pushed",
    "version-sync",
    "gh-description",
    "gh-topics",
]


def evaluate(target: Path, config: Config, skip_clone=False) -> list:
    """Runs every check; returns them in fixed CHECK_ORDER."""
    target = target.resolve()
    results = {}
    git_checks = check_git(target)
    for c in git_checks:
        results[c.name] = c
    if results.get("git", Check("git", OK, "")).status == FAIL:
        # not a repository: emit the full shape so CHECK_ORDER never KeyErrors
        results.setdefault("clean", Check("clean", FAIL, "not a git repository"))
        results.setdefault("pushed", Check("pushed", SKIPPED, "not a git repository"))
    results["license"] = check_license(target)
    results["readme"] = check_readme(target)
    results["no-junk"] = check_junk(target)

    ok, count, detail = run_suite(target, config.test_command, config.timeout)
    results["suite"] = Check("suite", OK if ok else FAIL, detail)
    inplace_count = count if ok else None

    if skip_clone:
        results["cloneproof"] = Check("cloneproof", SKIPPED, "--skip-clone")
    elif "git" in results and results["git"].status == FAIL:
        results["cloneproof"] = Check("cloneproof", SKIPPED, "not a repository")
    else:
        proof = check_cloneproof(target, config)
        results["cloneproof"] = proof
        if proof.status == OK and inplace_count is not None:
            m = re.search(r"\((\d+) tests\)", proof.detail)
            clone_count = int(m.group(1)) if m else None
            if clone_count is not None and clone_count != inplace_count:
                results["cloneproof"] = Check(
                    "cloneproof",
                    FAIL,
                    f"count mismatch: in-place {inplace_count} vs fresh clone {clone_count}",
                )

    for c in check_tag(target):
        results[c.name] = c
    results["version-sync"] = check_version_sync(target)
    for c in check_github(target, config):
        results[c.name] = c

    return [results[name] for name in CHECK_ORDER]


def verdict(checks: list) -> str:
    return "BLOCKED" if any(c.status == FAIL for c in checks) else "SHIP-READY"


def statusline(checks: list) -> str:
    v = verdict(checks)
    fails = sum(1 for c in checks if c.status == FAIL)
    warns = sum(1 for c in checks if c.status == WARN)
    passed = sum(1 for c in checks if c.status == OK)
    total = len([c for c in checks if c.status != SKIPPED])
    if v == "SHIP-READY":
        base = f"allclear SHIP-READY: {passed}/{total} checks"
        if warns:
            base += f", {warns} warn"
        return base
    first = next((c for c in checks if c.status == FAIL), None)
    head = f"allclear BLOCKED: {fails} fail"
    if warns:
        head += f", {warns} warn"
    if first:
        head += f" — first: {first.name} ({first.detail})"
    return head
