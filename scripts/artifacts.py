"""Bind signatures to real generated modules, selected architecture and binaries."""

import hashlib
import json
from pathlib import Path
import re

from common import APP_IMAGES, BUILD, EMU, LOCK, REF, ROOT, XS, architecture, require, sha256, wakeup


def source_id(component):
    """Fingerprint locked inputs, avoiding timestamps and absolute path names."""
    patches = json.loads((ROOT / "patches/expected-files.json").read_text())
    relevant = {"emu": ("XiangShan", "yunsuan", "rocket-chip"),
                "apps": ("nexus-am",), "nemu": ("NEMU",), "slice": ("yunsuan",)}
    sources = {"dependencies": sha256(LOCK)}
    sources.update({name: patches[name] for name in relevant[component]})
    if component == "apps":
        files = [ROOT / "tests/boot.S", *(ROOT / "tests/target").glob("*")]
        sources.update({str(p.relative_to(ROOT)): sha256(p) for p in files if p.is_file()})
    elif component == "nemu":
        sources["config"] = sha256(ROOT / "config/nemu.config")
    return hashlib.sha256(json.dumps(sources, sort_keys=True).encode()).hexdigest()


def test_sources():
    return {name: sha256(ROOT / name) for name in
            ("tests/test_nemu.py", "tests/test_gemv.py", "scripts/workloads.py")}


def modules_for(arch):
    return (["VIAluFix", "VIMacU", "VDotFold", "BypassNetwork", "Scheduler_2"]
            + ([] if arch == "shared" else ["VDot64b"]))


def rtl_identity(rtl, arch):
    """Inspect instantiated blocks. A stale, unused .sv file proves nothing."""
    rtl = Path(rtl)
    alu = (rtl / "VIAluFix.sv").read_text()
    mac = (rtl / "VIMacU.sv").read_text()

    def uses(text, name):
        return bool(re.search(rf"^\s*{name}\s+\w+\s*\(", text, re.M))

    require(uses(mac, "VDotFold") and
            uses(mac, "VDot64b") == (arch == "pipe") and
            uses(alu, "VDot64b") == (arch == "fast"),
            f"Generated RTL is inconsistent with VDOT_ARCH={arch}")
    bypass = (rtl / "BypassNetwork.sv").read_text()
    enabled = wakeup() == "1"
    require(("bypass2DataVec_REG" in bypass) == enabled,
            "Generated vector bypass state is inconsistent with VDOT_WAKEUP")
    for queue in range(3):
        require((f"io_fromDataPath_vf_{queue}_0_bits_exuSources_0" in bypass)
                == (enabled and queue != 2), "Unexpected vector wakeup topology")
    return {name: sha256(rtl / f"{name}.sv") for name in modules_for(arch)}


def emulator_id(trace):
    return dict(architecture=architecture(), wakeup=wakeup(), config="MinimalConfig", num_cores=1,
                trace=trace, dramsim3=0, source=source_id("emu"))


def artifacts(component):
    if component == "emu":
        return [EMU]
    if component == "nemu":
        return [REF]
    return [BUILD / "boot.bin", *(BUILD / "images" / f"{name}.{ext}"
            for name in APP_IMAGES for ext in ("bin", "elf", "txt"))]


def record(component):
    path = BUILD / f"build-{component}.json"
    require(path.is_file(), f"Missing {path.name}. Run make {component}.")
    return json.loads(path.read_text())


def validate_build(component):
    data = record(component)
    require(data["source"] == source_id(component),
            f"Source inputs changed. Run make {component}.")
    if component == "emu":
        require(data["architecture"] == architecture(),
                "Architecture changed. Run make emu with the same VDOT_ARCH as make test.")
        require(data.get("wakeup") == wakeup(), "Wakeup setting changed. Run make emu.")
        require(data["rtl"] == rtl_identity(XS / "build/rtl", architecture()),
                "Generated RTL changed since the emulator build")
    for path in artifacts(component):
        require(path.is_file() and not path.is_symlink() and
                data["files"].get(path.name) == sha256(path),
                f"Missing or changed {path.name}. Run make {component}.")
    return data
