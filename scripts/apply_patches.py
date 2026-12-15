#!/usr/bin/env python3
"""Apply only checked patches, idempotently, without reset/clean/forced checkout."""

import json
from pathlib import Path

from common import BUILD, DEPS, ROOT, git, load_lock, main_guard, require, run, sha256, write_json


def patch_root(original):
    return ROOT / ("patches/original" if original else "patches")


def patch_path(patch, original):
    archived = patch_root(original) / Path(patch).relative_to("patches")
    # The nexus-am application patch is identical at both revisions.
    return archived if archived.exists() else ROOT / patch


def check_payload(original=False):
    checksums = json.loads((patch_root(original) / "checksums.json").read_text())
    listed = {patch for repo in load_lock() for patch in repo["patches"]}
    require(listed == set(checksums), "Patch lock and checksums disagree")
    for patch, digest in checksums.items():
        require(sha256(patch_path(patch, original)) == digest, f"Patch checksum mismatch: {patch}")


def check_sources(original=False):
    check_payload(original)
    expected = json.loads((patch_root(original) / "expected-files.json").read_text())
    records = []
    for repo in load_lock():
        target = DEPS / repo["path"]
        require(git(target, "rev-parse", "HEAD") == repo["commit"],
                f"Unexpected base commit: {target}")
        files = expected.get(repo["name"], {})
        dirty = set(git(target, "diff", "HEAD", "--name-only",
                        "--ignore-submodules=all").splitlines())
        untracked = set(git(target, "ls-files", "--others", "--exclude-standard").splitlines())
        unexpected = (dirty | untracked) - set(files)
        require(not unexpected, f"Unexpected source edits in {target}: {sorted(unexpected)}")
        for name, digest in files.items():
            require((target / name).is_file() and sha256(target / name) == digest,
                    f"Patched source mismatch: {repo['name']}/{name}")
        records.append(dict(name=repo["name"], path=repo["path"],
                            commit=repo["commit"], files=files))
    write_json(BUILD / "patched-sources.json", records)
    print(f"SOURCE CHECK PASS repositories={len(records)}")


def apply(original=False):
    check_payload(original)
    for repo in load_lock():
        target = DEPS / repo["path"]
        require(git(target, "rev-parse", "HEAD") == repo["commit"],
                f"Wrong base for patching: {target}")
        for name in repo["patches"]:
            patch = patch_path(name, original)
            reversed_patch = run(["git", "-C", target, "apply", "--reverse",
                                  "--check", patch], allowed_failure=True, quiet=True)
            if reversed_patch.returncode == 0:
                print(f"Already applied: {name}")
                continue
            run(["git", "-C", target, "apply", "--check", patch])
            run(["git", "-C", target, "apply", patch])
    check_sources(original)
    print("PATCH PASS")


if __name__ == "__main__":
    main_guard(apply)
