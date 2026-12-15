"""Shared paths, checked subprocesses and portable experiment metadata."""

import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
from urllib.parse import urlsplit


if not __debug__:
    raise RuntimeError("Validation must run without Python -O or PYTHONOPTIMIZE.")


ROOT = Path(__file__).resolve().parents[1]
DEPS = Path(os.environ.get("VDOT_DEPS", ROOT / ".deps/xs-env")).resolve()
BUILD = Path(os.environ.get("VDOT_BUILD", ROOT / ".build")).resolve()
RESULTS = Path(os.environ.get("VDOT_RESULTS", ROOT / "results")).resolve()
XS = DEPS / "XiangShan"
NEMU = DEPS / "NEMU"
AM = DEPS / "nexus-am"
REF = NEMU / "build/riscv64-nemu-interpreter-so"
EMU = XS / "build/verilator-compile/emu"
APP = AM / "apps/vdot_stage3"
BASE_IMAGES = ("hello", "existing", "regression", "latency")
EXTRA_IMAGES = ("contract", "throughput", "gemv", "sweep", "hazards", "extended", "redirect")
APP_IMAGES = BASE_IMAGES + EXTRA_IMAGES
ARCHITECTURES = ("fast", "pipe", "shared")
LOCK = ROOT / "deps.lock.json"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def architecture():
    arch = os.environ.get("VDOT_ARCH", "fast")
    require(arch in ARCHITECTURES, f"VDOT_ARCH must be one of {ARCHITECTURES}")
    return arch


def wakeup():
    value = os.environ.get("VDOT_WAKEUP", "1")
    require(value in ("0", "1"), "VDOT_WAKEUP must be 0 or 1")
    return value


def load_lock():
    data = json.loads(LOCK.read_text())
    require(data["schema"] == 1, "Unsupported dependency lock schema")
    names = set()
    for repo in data["repositories"]:
        require(repo["name"] not in names, "Duplicate repository name")
        names.add(repo["name"])
        path = Path(repo["path"])
        require(not path.is_absolute() and ".." not in path.parts,
                f"Unsafe dependency path: {path}")
        require(len(repo["commit"]) == 40 and all(
            c in "0123456789abcdef" for c in repo["commit"]), "Use full commit IDs")
        url = urlsplit(repo["url"])
        require(url.scheme == "https" and url.hostname == "github.com" and
                url.username is None and url.password is None,
                "Dependencies must use public credential-free GitHub URLs")
        for patch in repo["patches"]:
            require(not Path(patch).is_absolute() and ".." not in Path(patch).parts,
                    "Unsafe patch path")
    return data["repositories"]


def environment():
    env = dict(os.environ)
    env.update(NEMU_HOME=str(NEMU), NOOP_HOME=str(XS), AM_HOME=str(AM),
               DRAMSIM3_HOME=str(DEPS / "DRAMsim3"), GIT_TERMINAL_PROMPT="0")
    env.setdefault("TMPDIR", str(BUILD / "tmp"))
    Path(env["TMPDIR"]).mkdir(parents=True, exist_ok=True)
    return env


def run(command, *, cwd=ROOT, log=None, allowed_failure=False, env=None, quiet=False):
    command = [str(arg) for arg in command]
    if not quiet:
        print("+ " + shlex.join(command), flush=True)
    child_env = environment()
    if env:
        child_env.update(env)
    if log is None:
        proc = subprocess.run(command, cwd=cwd, env=child_env, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              errors="replace")
        if proc.stdout and not quiet:
            print(proc.stdout, end="", flush=True)
    else:
        log = Path(log)
        log.parent.mkdir(parents=True, exist_ok=True)
        print(f"  log: {log}", flush=True)
        with log.open("w") as stream:
            proc = subprocess.run(command, cwd=cwd, env=child_env,
                                  stdout=stream, stderr=subprocess.STDOUT)
        proc.stdout = log.read_text(errors="replace")
        if proc.stdout:
            print(proc.stdout[-3500:], end="", flush=True)
    require(proc.returncode == 0 or allowed_failure,
            f"Command failed ({proc.returncode}); see {log or 'output above'}")
    return proc


def git(repo, *arguments):
    return run(["git", "-C", repo, *arguments], quiet=True).stdout.strip()


def sha256(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def main_guard(main):
    try:
        main()
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        sys.exit(1)
