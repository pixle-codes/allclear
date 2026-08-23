"""CLI entry for allclear: `python3 -m allclear`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import core


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="allclear",
        description="Mechanical release gate: prove a repo meets the DONE bar.",
    )
    p.add_argument(
        "targets", nargs="*", default=None, metavar="TARGET",
        help="repository path(s) (default: .)",
    )
    p.add_argument(
        "--root", action="append", default=[], metavar="DIR",
        help="discover git repos among direct children of DIR (repeatable)",
    )
    p.add_argument(
        "--ignore", action="append", default=[], metavar="NAME",
        help="exclude directory NAME from --root discovery (repeatable)",
    )
    p.add_argument("--skip-clone", action="store_true", help="skip the fresh-clone suite proof")
    p.add_argument("--config", help="TOML config path (default ~/.config/allclear/config.toml)")
    p.add_argument("--json", action="store_true", dest="as_json", help="machine-readable output")
    p.add_argument("--statusline", action="store_true", help="one-line verdict")
    return p


def _resolve_targets(args) -> tuple:
    """Returns (ordered unique repo paths, error_or_None). Positionals keep
    argv order; discoveries follow per --root in sorted name order."""
    ordered = {}
    for raw in args.targets or []:
        path = Path(raw)
        if not path.exists():
            return [], f"no such path: {path}"
        ordered.setdefault(path.resolve(), path)
    for raw_root in args.root:
        root = Path(raw_root).expanduser()
        if not root.is_dir():
            return [], f"no such root: {root}"
        for child in core.discover(root):
            if child.name in args.ignore:
                continue
            ordered.setdefault(child.resolve(), child)
    return list(ordered.items()), None


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        config, _src = core.load_config(args.config)
    except ValueError as exc:
        print(f"allclear: {exc}", file=sys.stderr)
        return 2

    resolved, err = _resolve_targets(args)
    if err:
        print(f"allclear: {err}", file=sys.stderr)
        return 2
    if not resolved:
        print("allclear: nothing to gate (no targets)", file=sys.stderr)
        return 2

    single = len(resolved) == 1 and not args.root
    results = [
        (path, core.evaluate(path, config, skip_clone=args.skip_clone))
        for path, _raw in resolved
    ]

    if not single and args.as_json:
        payload = {
            "repos": [
                {
                    "target": str(path),
                    "verdict": core.verdict(checks),
                    "checks": [
                        {"name": c.name, "status": c.status, "detail": c.detail}
                        for c in checks
                    ],
                    "summary": {
                        "pass": sum(1 for c in checks if c.status == core.OK),
                        "fail": sum(1 for c in checks if c.status == core.FAIL),
                        "warn": sum(1 for c in checks if c.status == core.WARN),
                        "skipped": sum(1 for c in checks if c.status == core.SKIPPED),
                    },
                }
                for path, checks in results
            ],
            "summary": {
                "total": len(results),
                "ship_ready": sum(1 for _, cs in results if core.verdict(cs) == "SHIP-READY"),
                "blocked": sum(1 for _, cs in results if core.verdict(cs) == "BLOCKED"),
            },
        }
        print(json.dumps(payload, indent=2))
        return 1 if payload["summary"]["blocked"] else 0

    if single:
        path, checks = results[0]
        return _print_single(path, checks, as_json=args.as_json, statusline=args.statusline)

    return _print_sweep(results, statusline=args.statusline)


def _check_table(checks: list) -> None:
    width = max(len(c.name) for c in checks)
    for c in checks:
        mark = {
            core.OK: "ok  ",
            core.FAIL: "FAIL",
            core.WARN: "warn",
            core.SKIPPED: "skip",
        }[c.status]
        print(f"{mark}  {c.name:<{width}}  {c.detail}")
    summary = {core.OK: 0, core.FAIL: 0, core.WARN: 0, core.SKIPPED: 0}
    for c in checks:
        summary[c.status] += 1
    bits = []
    if summary[core.FAIL]:
        bits.append(f"{summary[core.FAIL]} fail")
    if summary[core.WARN]:
        bits.append(f"{summary[core.WARN]} warn")
    if summary[core.SKIPPED]:
        bits.append(f"{summary[core.SKIPPED]} skipped")
    tail = " — ".join(["", ", ".join(bits)]) if bits else ""
    print(f"\n{core.verdict(checks)} ({summary[core.OK]} ok{tail})")


def _print_single(target: Path, checks: list, as_json=False, statusline=False) -> int:
    if as_json:
        payload = {
            "target": str(target.resolve()),
            "verdict": core.verdict(checks),
            "checks": [
                {"name": c.name, "status": c.status, "detail": c.detail} for c in checks
            ],
            "summary": {
                "pass": sum(1 for c in checks if c.status == core.OK),
                "fail": sum(1 for c in checks if c.status == core.FAIL),
                "warn": sum(1 for c in checks if c.status == core.WARN),
                "skipped": sum(1 for c in checks if c.status == core.SKIPPED),
            },
        }
        print(json.dumps(payload, indent=2))
    elif statusline:
        print(core.statusline(checks))
    else:
        _check_table(checks)
    return 1 if core.verdict(checks) == "BLOCKED" else 0


def _sweep_statusline(results: list) -> str:
    ready = sum(1 for _, cs in results if core.verdict(cs) == "SHIP-READY")
    blocked = [(path, cs) for path, cs in results if core.verdict(cs) == "BLOCKED"]
    head = f"allclear SWEEP: {ready}/{len(results)} ship-ready"
    if blocked:
        first_path, first_checks = blocked[0]
        fails = sum(1 for c in first_checks if c.status == core.FAIL)
        head += (
            f" — first blocked: {first_path.name}"
            f" ({fails} fail)"
        )
    return head


def _print_sweep(results: list, statusline=False) -> int:
    blocked_count = sum(1 for _, cs in results if core.verdict(cs) == "BLOCKED")
    if statusline:
        print(_sweep_statusline(results))
    else:
        width = max(len(path.name) for path, _ in results)
        for path, checks in results:
            v = core.verdict(checks)
            bad = [
                c.name
                for c in checks
                if c.status in (core.FAIL, core.WARN)
            ]
            note = f" — {', '.join(bad)}" if bad else ""
            print(f"{path.name:<{width}}  {v} ({len(checks)} checks){note}")
        ready = len(results) - blocked_count
        print(f"\nallclear SWEEP: {ready}/{len(results)} ship-ready")
    return 1 if blocked_count else 0


if __name__ == "__main__":
    sys.exit(main())
