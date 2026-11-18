#!/usr/bin/env python3
"""Package only submission sources/docs; never vendor dependency Git directories."""

import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import tarfile

from apply_patches import check_payload
from common import RESULTS, ROOT, main_guard, require, sha256, write_json


TOP_FILES = ("README.md", "Makefile", "run.sh", "deps.lock.json",
             "LICENSE", "THIRD_PARTY_NOTICES.md", ".gitignore")
TOP_DIRS = ("scripts", "patches", "config", "tests", "docs", "reference-results")
SECRET = re.compile(rb"(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
                    rb"|https?://[^/\s\"<>]+:[^/\s\"<>]+@)")


def selected_files(with_results=False):
    files = [ROOT / name for name in TOP_FILES]
    for name in TOP_DIRS:
        files += [path for path in (ROOT / name).rglob("*")
                  if path.is_file() and "__pycache__" not in path.parts and
                  path.suffix != ".pyc"]
    if with_results:
        from analyze import RESULT_FILES, validate_logs
        validate_logs(RESULTS)
        files += [RESULTS / name for name in RESULT_FILES if (RESULTS / name).is_file()]
    for path in files:
        require(path.is_file() and not path.is_symlink(), f"Missing/unsafe package member: {path}")
        require(ROOT in path.resolve().parents, f"Package member outside this repository: {path}")
        require(not SECRET.search(path.read_bytes()), f"Possible credential in package member: {path}")
    return sorted(set(files))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--with-results", action="store_true",
                        help="Include validated test logs and latency statistics")
    args = parser.parse_args()
    check_payload()
    files = selected_files(args.with_results)
    manifest = {str(path.relative_to(ROOT)): sha256(path) for path in files}
    output = ROOT / "dist"
    output.mkdir(exist_ok=True)
    archive = output / ("vdot-with-results.tar.gz" if args.with_results else "vdot-submission.tar.gz")
    with tarfile.open(archive, "w:gz") as tar:
        for path in files:
            tar.add(path, arcname=str(Path("vdot") / path.relative_to(ROOT)), recursive=False)
        payload = (json.dumps(manifest, indent=2) + "\n").encode()
        info = tarfile.TarInfo("vdot/manifest.json")
        info.size = len(payload)
        info.mode = 0o644
        tar.addfile(info, io.BytesIO(payload))
    with tarfile.open(archive) as tar:
        for name, digest in manifest.items():
            stream = tar.extractfile(f"vdot/{name}")
            require(stream is not None and hashlib.file_digest(stream, "sha256").hexdigest() == digest,
                    f"Archive verification failed: {name}")
    write_json(output / f"{archive.name}.sha256.json", {archive.name: sha256(archive)})
    print(f"PACKAGE PASS files={len(files)} archive={archive} bytes={archive.stat().st_size}")


if __name__ == "__main__":
    main_guard(main)
