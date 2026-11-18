#!/usr/bin/env python3
"""Clone fixed upstream revisions; optional local object cache stays read-only."""

import argparse
from pathlib import Path

from common import BUILD, DEPS, git, load_lock, main_guard, require, run, write_json


def fetch(cache=None, verify_upstream=False):
    records = []
    for repo in load_lock():
        target = DEPS / repo["path"]
        is_repo = (target / ".git").exists()
        if not is_repo:
            require(not target.exists() or not any(target.iterdir()),
                    f"Refusing to replace nonempty non-Git directory: {target}")
            target.parent.mkdir(parents=True, exist_ok=True)
            local = cache / repo["path"] if cache else None
            if local and (local / ".git").exists():
                # No alternates or hardlinks: deleting the cache cannot break this clone.
                run(["git", "clone", "--no-hardlinks", "--no-checkout", local, target])
                git(target, "remote", "set-url", "origin", repo["url"])
                source = "local-independent-clone"
            else:
                run(["git", "clone", "--no-checkout", "--filter=blob:none",
                     "--depth=1", repo["url"], target])
                source = "public-upstream"
            exists = run(["git", "-C", target, "cat-file", "-e",
                          f"{repo['commit']}^{{commit}}"], allowed_failure=True)
            if exists.returncode:
                git(target, "fetch", "--depth=1", "origin", repo["commit"])
            git(target, "checkout", "--detach", repo["commit"])
        else:
            require(git(target, "rev-parse", "--show-toplevel") == str(target.resolve()),
                    f"Not an independent repository: {target}")
            require(git(target, "rev-parse", "HEAD") == repo["commit"],
                    f"Wrong HEAD in {target}; existing work preserved. Use a new VDOT_DEPS.")
            require(git(target, "remote", "get-url", "origin") == repo["url"],
                    f"Unexpected origin in {target}; existing configuration preserved.")
            source = "existing-pinned-clone"
        actual = git(target, "rev-parse", "HEAD")
        require(actual == repo["commit"], f"Commit verification failed: {target}")
        if verify_upstream:
            run(["git", "-C", target, "fetch", "--no-tags", "origin", repo["commit"]])
        records.append(dict(name=repo["name"], path=repo["path"],
                            url=repo["url"], commit=actual, source=source,
                            public_upstream_verified=verify_upstream))
    write_json(BUILD / "dependencies.json", records)
    print(f"FETCH PASS repositories={len(records)} root={DEPS}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path,
                        help="Optional existing xs-env object cache; never modified")
    parser.add_argument("--verify-upstream", action="store_true",
                        help="Also verify each exact commit by fetching from its public upstream")
    args = parser.parse_args()
    fetch(args.cache.resolve() if args.cache else None, args.verify_upstream)


if __name__ == "__main__":
    main_guard(main)
