#!/usr/bin/env python3
"""Optional, unprivileged OpenROAD, OpenSTA and sv2v setup for Ubuntu 24.04 x86-64."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import zipfile

from common import BUILD, ROOT, main_guard, require, sha256

LOCK = ROOT / "physical/tools.lock.json"
MIRRORS = ("https://archive.ubuntu.com/ubuntu/", "https://mirrors.ustc.edu.cn/ubuntu/",
           "https://mirrors.tuna.tsinghua.edu.cn/ubuntu/", "https://mirrors.aliyun.com/ubuntu/")
ENV = """# Source this file from Bash.
_vdot_tools="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/@TAG@"
export PATH="$_vdot_tools/usr/bin:$PATH"
export LD_LIBRARY_PATH="$_vdot_tools/usr/lib/x86_64-linux-gnu:$_vdot_tools/opt/or-tools/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
unset _vdot_tools
"""


def obtain(directory, name, item, offline):
    dest = directory / name
    require(Path(name).name == name and not dest.is_symlink(), f"Unsafe download name {name}")
    if dest.exists():
        require(sha256(dest) == item["sha256"], f"Unexpected local package, preserved {dest}")
        return dest
    require(not offline, f"Missing cached package {dest}")
    source = item["source"]
    urls = [base + source for base in MIRRORS] if source.startswith("pool/") else [source]
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        part = Path(tmp) / name
        for url in urls:
            completed = subprocess.run(["curl", "--fail", "--silent", "--show-error", "--location",
                                        "--proto", "=https", "--connect-timeout", "15",
                                        "--max-time", "180", "--retry", "1", "-o", part, url])
            if completed.returncode == 0 and sha256(part) == item["sha256"]:
                part.rename(dest)
                return dest
    raise RuntimeError(f"Could not fetch and verify {name}. Supply a copy in {directory}")


def check(tools):
    env = os.environ.copy()
    libs = [str(tools / "usr/lib/x86_64-linux-gnu"), str(tools / "opt/or-tools/lib")]
    if env.get("LD_LIBRARY_PATH"):
        libs.append(env["LD_LIBRARY_PATH"])
    env["LD_LIBRARY_PATH"] = ":".join(libs)
    for name, option, wanted in [("openroad", "-version", "v2.0-17598-ga008522d8"),
                                 ("sta", "-version", "2.6.0"), ("sv2v", "--version", "sv2v v0.0.13")]:
        version = subprocess.check_output([tools / "usr/bin" / name, option], text=True, env=env)
        require(version.strip().splitlines()[-1] == wanted, f"Unexpected {name} version")
        print(name, wanted)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    root = BUILD / "eda"
    parser.add_argument("--downloads", type=Path, default=root / "downloads")
    parser.add_argument("--offline", action="store_true", help="Only read the download cache")
    args = parser.parse_args()
    require(platform.system() == "Linux" and platform.machine() == "x86_64",
            "Prebuilt tools require Linux x86-64. Other hosts can use their own PATH.")
    lock = json.loads(LOCK.read_text())
    root.mkdir(exist_ok=True, parents=True)
    tag = sha256(LOCK)[:16]
    tools = root / tag
    require(not tools.is_symlink(), "Unsafe EDA tool location")
    if not tools.exists():
        cache = args.downloads.resolve()
        cache.mkdir(exist_ok=True, parents=True)
        with ThreadPoolExecutor(max_workers=4) as pool:
            packages = list(pool.map(lambda n: obtain(cache, n, lock[n], args.offline), lock))
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            target = Path(tmp) / tag
            for package in packages:
                require(sha256(package) == lock[package.name]["sha256"], f"Changed {package.name}")
                if package.suffix == ".deb":
                    subprocess.run(["dpkg-deb", "-x", package, target], check=True)
                else:
                    executable = target / "usr/bin/sv2v"
                    executable.parent.mkdir(exist_ok=True, parents=True)
                    with zipfile.ZipFile(package) as z, z.open("sv2v-Linux/sv2v") as source:
                        with executable.open("xb") as stream:
                            shutil.copyfileobj(source, stream)
                    executable.chmod(0o755)
            check(target)
            target.rename(tools)
    else:
        check(tools)
    init = root / "env.sh"
    require(not init.is_symlink(), "Unexpected symlink for env.sh")
    init.write_text(ENV.replace("@TAG@", tag))
    print(f"TOOLS PASS. Run: source {init}")


if __name__ == "__main__":
    main_guard(main)
