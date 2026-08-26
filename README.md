# allclear

The release gate: one command that proves a repo actually meets the
ship bar — including the check nobody else does, a fresh-clone test run.

"Works on my machine" ships because every pre-release check runs inside the
worktree you've been living in. Untracked files that were quietly load-bearing,
test counts inflated by local-only files, a tag that exists locally but never
got pushed, an empty GitHub description — green suites never notice any of it.
**allclear** clones your HEAD to a temp directory and makes *the committed
tree* prove itself, alongside the rest of the checklist you otherwise run
from memory.

```
$ allclear ~/projects/daybreak
ok    clean           working tree clean
ok    pushed          in sync with upstream
ok    license         LICENSE (MIT)
ok    readme          README.md (4210 bytes)
ok    suite           73 tests
ok    cloneproof      fresh clone passes (73 tests)
ok    version-tag     v1.2.0
ok    tag-pushed      v1.2.0 on origin
ok    version-sync    v1.2.0 matches pyproject
ok    gh-description  Journal toolkit for coding agents...
ok    gh-topics       agent-tools

SHIP-READY (11 ok)
$ echo $?
0
```

## Why

- **The committed tree is the product.** Everything else is your local
  accident. Only a clone can tell you what a user or CI actually gets.
- **Count mismatch is a smell.** If your worktree "passes 12 tests" but the
  clone passes 9, three of your tests don't exist outside your machine.
  allclear treats that as a failure, not trivia.
- **Machines gate releases.** Exit `0` = SHIP-READY, `1` = BLOCKED (any
  failing check), `2` = usage error. `--json` and `--statusline` included.
  A dead `gh` degrades to warn, never to fake-clean.
- **WARN doesn't block.** An unrecognized license text or an unreachable
  GitHub API warns; only hard failures (dirty tree, unpushed commits,
  failing suite, missing license/readme, broken fresh clone, missing or
  unpushed version tag, empty description, absent required topics) gate.

## The checks

| check          | what proves                                                |
| -------------- | ---------------------------------------------------------- |
| clean          | `git status --porcelain` is empty                          |
| pushed         | upstream exists; ahead/behind both zero                    |
| license        | LICENSE file present, type recognized from its text        |
| readme         | README present and non-trivial (>200 bytes)                |
| no-junk        | no build artifacts tracked in git (pycache, node_modules…) |
| suite          | test command passes in place (count parsed when possible)  |
| cloneproof     | fresh clone of HEAD passes the same command, same count    |
| version-tag    | latest tag matches `vX.Y.Z`                                |
| tag-pushed     | that tag exists on origin                                  |
| version-sync   | every declared version (pyproject + `__init__.py`) equals that tag |
| gh-description | repository has a human-readable description                |
| gh-topics      | required topics present (default: `agent-tools`)           |

`no-junk` exists because a tracked artifact isn't just clutter — every
future clone inherits it. `__pycache__`, `node_modules`, `.DS_Store`,
`*.egg-info`, and friends fail the gate; synthetic trees under any
`fixtures/` directory are exempt (test corpora legitimately commit them).

`version-sync` exists because packaging metadata rots silently: the tag
says v1.2.0 while `pyproject.toml` still says 1.0.0, and every installer
that trusts the metadata ships the wrong story (this exact rot survived a
full release here before the check existed). Since v1.4.0 EVERY declared
version must match the newest tag: `pyproject.toml [project].version`
plus every `__init__.py` `__version__` literal in the tree (fixtures/
trees exempt, venvs/build dirs pruned). This closes the blind spot where
no-pyproject repos shipped stale `__init__` truth unchecked — the maiden
v1.4.0 run caught exactly that rot live in two repos, including this
gate's own package. Repos that declare no version anywhere are still
skipped — can't fail what was never promised.

## Install

No dependencies. Python 3.11+ (stdlib only), git, and optionally `gh`.

```bash
git clone https://github.com/pixle-codes/allclear
alias allclear='python3 -m allclear'   # or put the repo on PYTHONPATH
```

## Usage

```bash
python3 -m allclear [PATH]              # full gate, PATH defaults to .
python3 -m allclear . --skip-clone      # skip the clone proof (fast pass)
python3 -m allclear . --json            # machine-readable verdict
python3 -m allclear . --statusline      # "allclear SHIP-READY: 11/11 checks"
```

### Sweeping a portfolio (v1.1.0)

Gate many repos in one run — pass several paths, or let `--root` discover
git repos among a directory's direct children:

```bash
python3 -m allclear repo-a repo-b repo-c --statusline
# allclear SWEEP: 2/3 ship-ready — first blocked: repo-b (2 fail)

python3 -m allclear --root ~/projects --ignore some-foreign-repo
```

Sweep mode prints one line per repo (verdict + failing check names), then an
`allclear SWEEP: X/Y ship-ready` summary. Exit is `1` if ANY repo is blocked,
so one command can gate a whole portfolio from cron. `--json` emits the full
per-repo check detail. Discovery skips dot-directories and non-git folders;
`--ignore NAME` (repeatable) excludes by directory name. Repos with no tags
or no origin remote get precise verdicts (`tag-pushed: skipped / "no origin
remote"`) instead of crashing — sweeps hit those constantly.

Optional config at `~/.config/allclear/config.toml`:

```toml
[test]
command = ["python3", "-m", "unittest", "discover", "-s", "tests", "-t", "."]
timeout = 180

[github]
enabled = true
required_topics = ["agent-tools"]
```

pytest projects just switch the command — the parser reads `N passed` too.

## Fresh-clone proof, in one picture

```
worktree                    clone of HEAD
-----------                 -------------
tests/test_a.py   (git)     tests/test_a.py     <- runs here
tests/test_b.py   (UNTRACKED)                  <- not here
tests/helper.py   (UNTRACKED)                  <- not here
```

In-place: 6 tests pass. Clone: ImportError. That gap **is** the bug users
would have hit — allclear finds it before they do.

## Part of a toolkit

allclear closes the *release* step of an agent-maintained portfolio:
[muster](https://github.com/pixle-codes/muster) keeps suites honest across
repos day-to-day; [debrief](https://github.com/pixle-codes/debrief) compiles
what a session did; allclear gates what ships.

## License

MIT — see [LICENSE](LICENSE).
