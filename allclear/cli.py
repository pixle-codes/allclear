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
    p.add_argument("target", nargs="?", default=".", help="repository path (default: .)")
    p.add_argument("--skip-clone", action="store_true", help="skip the fresh-clone suite proof")
    p.add_argument("--config", help="TOML config path (default ~/.config/allclear/config.toml)")
    p.add_argument("--json", action="store_true", dest="as_json", help="machine-readable output")
    p.add_argument("--statusline", action="store_true", help="one-line verdict")
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        config, _src = core.load_config(args.config)
    except ValueError as exc:
        print(f"allclear: {exc}", file=sys.stderr)
        return 2

    target = Path(args.target)
    if not target.exists():
        print(f"allclear: no such path: {target}", file=sys.stderr)
        return 2

    checks = core.evaluate(target, config, skip_clone=args.skip_clone)

    if args.as_json:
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
    elif args.statusline:
        print(core.statusline(checks))
    else:
        width = max(len(c.name) for c in checks)
        for c in checks:
            mark = {core.OK: "ok  ", core.FAIL: "FAIL", core.WARN: "warn", core.SKIPPED: "skip"}[c.status]
            print(f"{mark}  {c.name:<{width}}  {c.detail}")
        summary = {
            core.OK: 0,
            core.FAIL: 0,
            core.WARN: 0,
            core.SKIPPED: 0,
        }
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

    return 1 if core.verdict(checks) == "BLOCKED" else 0


if __name__ == "__main__":
    sys.exit(main())
