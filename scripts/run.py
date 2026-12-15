#!/usr/bin/env python3
"""One entry point for the pinned-source vdot submission workflow."""

import argparse
import subprocess
import sys

from common import ROOT, environment, main_guard


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="?", default="all",
                        choices=("all", "fetch", "patch", "doctor", "build", "test",
                                 "analyze", "check", "selftest", "package", "ppa", "ppa-tools",
                                 "power", "prove", "fu-test", "original", "baseline", "parent-test", "network-sta", "network-route", "mac-proof", "layout", "feedback", "steady", "events", "digits", "equivalence"))
    parser.add_argument("--cache", help="Optional read-only xs-env Git object cache")
    args, extra = parser.parse_known_args()
    scripts = {
        "fetch": "fetch_deps.py", "patch": "apply_patches.py", "doctor": "doctor.py",
        "build": "build.py", "test": "run_tests.py", "analyze": "analyze.py",
        "package": "package.py", "ppa": "ppa.py", "ppa-tools": "ppa_tools.py", "fu-test": "fu_check.py",
        "digits": "digits.py",
        "equivalence": "equivalence.py", "events": "events.py", "baseline": "baseline.py", "parent-test": "parent_check.py", "network-sta": "network_sta.py", "network-route": "network_route.py",
        "mac-proof": "mac_proof.py", "layout": "layout.py", "feedback": "feedback.py", "steady": "steady.py",
        "original": "benchmark_original.py", "power": "power.py", "prove": "prove.py",
    }
    cache = ["--cache", args.cache] if args.cache else []

    def step(command, options=()):
        if command == "check":
            argv = [sys.executable, "-c", "from apply_patches import check_sources; check_sources()"]
            cwd = ROOT / "scripts"
        elif command == "selftest":
            argv = [sys.executable, "-m", "unittest", "discover",
                    "-s", "tests", "-p", "test_*.py", "-v"]
            cwd = ROOT
        else:
            argv = [sys.executable, ROOT / "scripts" / scripts[command], *options]
            cwd = ROOT
        subprocess.run(argv, cwd=cwd, env=environment(), check=True)

    if args.command == "all":
        if extra:
            parser.error(f"Unknown arguments: {' '.join(extra)}")
        for command in ("fetch", "patch", "build", "test", "analyze"):
            step(command, cache if command == "fetch" else [])
    else:
        if args.cache and args.command not in ("fetch", "baseline"):
            parser.error("--cache applies only to all/fetch/baseline")
        step(args.command, cache + extra)


if __name__ == "__main__":
    main_guard(main)
