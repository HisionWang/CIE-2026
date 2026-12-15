#!/usr/bin/env python3
"""Package only submission sources/docs; never vendor dependency Git directories."""

import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import tarfile
import tempfile

from apply_patches import check_payload
from common import RESULTS, ROOT, main_guard, require, sha256, write_json


TOP_FILES = ("README.md", "Makefile", "run.sh", "deps.lock.json",
             "LICENSE", "THIRD_PARTY_NOTICES.md", ".gitignore")
TOP_DIRS = ("scripts", "patches", "examples", "config", "tests", "docs", "physical", "reference-results")
SECRET = re.compile(rb"(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
                    rb"|https?://[^/\s\"<>]+:[^/\s\"<>]+@)")


def selected_files(with_results=False):
    files = [ROOT / name for name in TOP_FILES]
    for name in TOP_DIRS:
        files += [path for path in (ROOT / name).rglob("*")
                  if path.is_file() and "__pycache__" not in path.parts and
                  path.suffix != ".pyc"]
    if with_results:
        from analyze import RESULT_FILES, analyze
        require(ROOT in RESULTS.resolve().parents and not RESULTS.is_symlink(),
                "Results must be under the submission directory")
        for name in RESULT_FILES:
            require(not (RESULTS / name).is_symlink(), f"Unsafe result: {name}")
        analyze(RESULTS)
        files += [RESULTS / name for name in RESULT_FILES]
    for path in files:
        require(path.is_file() and not path.is_symlink(), f"Missing/unsafe package member: {path}")
        require(ROOT in path.resolve().parents, f"Package member outside this repository: {path}")
        require(not SECRET.search(path.read_bytes()), f"Possible credential in package member: {path}")
    return sorted(set(files))


def write_archive(archive, files):
    """Normalize file order, ownership, times and permissions, including the gzip header."""
    manifest = {str(path.relative_to(ROOT)): sha256(path) for path in files}
    payload = (json.dumps(manifest, indent=2) + "\n").encode()
    with archive.open("wb") as sink, gzip.GzipFile(
            filename="", fileobj=sink, mode="wb", mtime=0, compresslevel=6) as zipped, \
            tarfile.open(fileobj=zipped, mode="w|", format=tarfile.PAX_FORMAT) as tar:
        for path in files:
            info = tarfile.TarInfo("vdot/" + path.relative_to(ROOT).as_posix())
            info.size = path.stat().st_size
            info.mode = 0o755 if path.stat().st_mode & 0o111 else 0o644
            with path.open("rb") as stream:
                tar.addfile(info, stream)
        info = tarfile.TarInfo("vdot/manifest.json")
        info.size = len(payload)
        info.mode = 0o644
        tar.addfile(info, io.BytesIO(payload))

    expected = {"vdot/" + k: v for k, v in manifest.items()}
    expected["vdot/manifest.json"] = hashlib.sha256(payload).hexdigest()
    with tarfile.open(archive, "r|gz") as tar:
        for member in tar:
            require(member.isreg() and member.name in expected, f"Unexpected member: {member.name}")
            stream = tar.extractfile(member)
            require(stream is not None and hashlib.file_digest(stream, "sha256").hexdigest()
                    == expected.pop(member.name), f"Archive verification failed: {member.name}")
    require(not expected, "Incomplete submission archive")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--with-results", action="store_true",
                        help="Include validated test logs and latency statistics")
    args = parser.parse_args()
    check_payload()
    files = selected_files(args.with_results)
    output = ROOT / "dist"
    output.mkdir(exist_ok=True)
    archive = output / ("vdot-with-results.tar.gz" if args.with_results else "vdot-submission.tar.gz")
    with tempfile.TemporaryDirectory(dir=output) as temporary:
        staged = Path(temporary) / archive.name
        write_archive(staged, files)
        staged.replace(archive)
    write_json(output / f"{archive.name}.sha256.json", {archive.name: sha256(archive)})
    print(f"PACKAGE PASS files={len(files)} archive={archive} bytes={archive.stat().st_size}")


if __name__ == "__main__":
    main_guard(main)
