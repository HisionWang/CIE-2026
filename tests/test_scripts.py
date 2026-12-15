"""Regression tests for dependency safety, patch integrity and acceptance parsing."""

from contextlib import ExitStack, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import analyze
import artifacts
import apply_patches
import build as builder
import common
import fetch_deps
import package as submission_package
import run as workflow
import run_tests as simulation


class LockTests(unittest.TestCase):
    def test_pinned_public_graph_and_payload(self):
        repositories = common.load_lock()
        self.assertEqual(len(repositories), 24)
        names = {repo["name"] for repo in repositories}
        self.assertTrue({"XiangShan", "yunsuan", "rocket-chip", "NEMU",
                         "nexus-am", "ready-to-run", "softfloat"} <= names)
        apply_patches.check_payload()

    def test_all_entry_point_order(self):
        with patch.object(sys, "argv", ["run.py", "all", "--cache", "/example/cache"]):
            with patch.object(workflow.subprocess, "run") as child:
                workflow.main()
        calls = [call.args[0] for call in child.call_args_list]
        self.assertEqual([Path(call[1]).name for call in calls], [
            "fetch_deps.py", "apply_patches.py", "build.py", "run_tests.py", "analyze.py"])
        self.assertEqual(calls[0][-2:], ["--cache", "/example/cache"])

    def test_all_stops_at_first_failed_step(self):
        with patch.object(sys, "argv", ["run.py", "all"]):
            with patch.object(workflow.subprocess, "run", side_effect=[
                None, None, subprocess.CalledProcessError(1, "build"),
            ]) as child:
                with self.assertRaises(subprocess.CalledProcessError):
                    workflow.main()
        self.assertEqual(child.call_count, 3)

    def test_make_all_uses_shared_entry_point(self):
        output = subprocess.check_output([
            "make", "--no-print-directory", "-n", "all",
            "PYTHON=python3", "CACHE=/example/cache",
        ], cwd=ROOT, text=True)
        self.assertEqual(shlex.split(output), [
            "PYTHON=python3", "bash", "./run.sh", "all", "--cache", "/example/cache",
        ])


class SubmissionTests(unittest.TestCase):
    def test_package_has_only_submission_payload(self):
        paths = {path.relative_to(ROOT) for path in submission_package.selected_files()}
        self.assertTrue({Path("README.md"), Path("deps.lock.json"),
                         Path("docs/STAGE3_REPORT.md"), Path("docs/SUBMISSION.md"),
                         Path("scripts/run.py"), Path("physical/route.tcl"),
                         Path("tests/target/gemv_asm.S")} <= paths)
        forbidden = {".git", ".deps", ".build", ".venv", "results", "dist", "__pycache__"}
        self.assertTrue(all(not forbidden.intersection(path.parts) for path in paths))
        removed = {
            Path("requirements.txt"), Path("tests/negative_ref.c"),
            Path("scripts/analyze_wave.py"), Path("scripts/analyze_vadd_wave.py"),
            Path("scripts/snapshot_results.py"),
        }
        self.assertFalse(paths & removed)

    def test_results_package_includes_only_core_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            results = root / "results"
            results.mkdir()
            (root / "README.md").write_text("fixture\n")
            reference = ROOT / "reference-results/optimized/fast"
            for name in analyze.RESULT_FILES:
                shutil.copy2(reference / name, results / name)
            (results / "metrics.json").write_text("stale")
            (results / "unused.vcd").write_text("unused\n")
            (results / "unrelated.log").write_text("ABORT\n")
            with patch.multiple(submission_package, ROOT=root, RESULTS=results,
                                TOP_FILES=("README.md",), TOP_DIRS=()):
                paths = {path.relative_to(root)
                         for path in submission_package.selected_files(with_results=True)}
            self.assertEqual(json.loads((results / "metrics.json").read_text())["architecture"], "fast")
            self.assertEqual(paths, {Path("README.md")} |
                             {Path("results") / name for name in analyze.RESULT_FILES})

    def test_reference_snapshot_integrity(self):
        reference = ROOT / "reference-results/stage3"
        manifest = json.loads((reference / "origin.json").read_text())
        for name, digest in manifest["files"].items():
            self.assertEqual(common.sha256(reference / name), digest, name)

    def test_local_markdown_targets_exist(self):
        paths = submission_package.selected_files()
        for path in paths:
            if path.suffix != ".md":
                continue
            targets = re.findall(r"!?\[[^\]]*\]\(([^()\n]+)\)", path.read_text())
            for target in targets:
                if "://" in target or target.startswith("#"):
                    continue
                target = target.split("#", 1)[0]
                self.assertTrue((path.parent / target).exists(),
                                f"Missing link in {path.relative_to(ROOT)}: {target}")


class CleanTests(unittest.TestCase):
    def test_clean_removes_local_dependencies_and_outputs_and_is_repeatable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo = root / "vdot"
            repo.mkdir()
            shutil.copy2(ROOT / "Makefile", repo / "Makefile")
            outputs = (".deps", ".build", "results", "dist")
            for name in outputs:
                path = repo / name / "nested/output"
                path.parent.mkdir(parents=True)
                path.write_text("generated\n")
            preserved = (
                ".venv/keep",
                "reference-results/evidence.log", "patches/source.patch",
                ".git/config", "README.md", "clean",
            )
            for name in preserved:
                path = repo / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("keep\n")
            external = root / "external"
            external.mkdir()
            (external / "keep").write_text("keep\n")
            with patch.dict(os.environ, {
                "VDOT_DEPS": str(external), "VDOT_BUILD": str(external),
                "VDOT_RESULTS": str(external),
            }):
                for _ in range(2):
                    subprocess.run(["make", "clean"], cwd=repo, check=True,
                                   capture_output=True, text=True)
                    self.assertTrue(all(not (repo / name).exists() for name in outputs))
                    for name in preserved:
                        self.assertEqual((repo / name).read_text(), "keep\n")
                    self.assertEqual((external / "keep").read_text(), "keep\n")

    def test_clean_does_not_follow_dependency_or_output_symlinks(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo = root / "vdot"
            repo.mkdir()
            shutil.copy2(ROOT / "Makefile", repo / "Makefile")
            external = root / "external"
            external.mkdir()
            (external / "keep").write_text("keep\n")
            for name in (".deps", ".build", "results", "dist"):
                (repo / name).symlink_to(external, target_is_directory=True)
            subprocess.run(["make", "clean"], cwd=repo, check=True,
                           capture_output=True, text=True)
            for name in (".deps", ".build", "results", "dist"):
                self.assertFalse((repo / name).is_symlink())
            self.assertEqual((external / "keep").read_text(), "keep\n")


class FetchTests(unittest.TestCase):
    def test_cached_clone_is_independent_and_preserves_existing_work(self):
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(io.StringIO()):
            root = Path(directory)
            cache = root / "cache"
            source = cache / "example"
            source.mkdir(parents=True)
            subprocess.run(["git", "init", "-q", str(source)], check=True)
            (source / "example.c").write_text("committed\n")
            subprocess.run(["git", "-C", source, "add", "."], check=True)
            subprocess.run(["git", "-C", source, "-c", "user.name=Fixture",
                            "-c", "user.email=fixture@example.invalid",
                            "commit", "-qm", "test fixture"], check=True)
            commit = common.git(source, "rev-parse", "HEAD")
            (source / "example.c").write_text("original user edit\n")
            (source / "untracked.c").write_text("original untracked source\n")
            url = "https://github.com/example/submission-fixture.git"
            lock = [dict(name="example", path="example", commit=commit,
                         url=url, patches=[])]
            with patch.multiple(fetch_deps, DEPS=root / "checkout", BUILD=root / "build"):
                with patch.object(fetch_deps, "load_lock", return_value=lock):
                    fetch_deps.fetch(cache)
                    target = root / "checkout/example"
                    self.assertEqual((target / "example.c").read_text(), "committed\n")
                    self.assertFalse((target / "untracked.c").exists())
                    self.assertFalse((target / ".git/objects/info/alternates").exists())
                    self.assertEqual(common.git(target, "remote", "get-url", "origin"), url)
                    objects = list((source / ".git/objects").glob("[0-9a-f][0-9a-f]/*"))
                    self.assertTrue(objects)
                    for obj in objects:
                        copy = target / ".git/objects" / obj.relative_to(source / ".git/objects")
                        self.assertNotEqual(obj.stat().st_ino, copy.stat().st_ino)
                    (target / "example.c").write_text("new checkout user edit\n")
                    fetch_deps.fetch(cache)
                    self.assertEqual((target / "example.c").read_text(), "new checkout user edit\n")
            self.assertEqual((source / "example.c").read_text(), "original user edit\n")
            self.assertTrue((source / "untracked.c").exists())
            self.assertEqual(common.git(source, "rev-parse", "HEAD"), commit)


class BuildTests(unittest.TestCase):
    def test_explicit_team_ip_does_not_require_hostname_resolution(self):
        with tempfile.TemporaryDirectory() as directory:
            build = Path(directory)
            (build / "boot.bin").write_bytes(bytes.fromhex("9b0210009392f2016780020000000000"))
            with ExitStack() as stack:
                stack.enter_context(patch.object(builder, "BUILD", build))
                stack.enter_context(patch.dict(os.environ, TEAM_NAME="fixture", TEAM_IP="192.0.2.1"))
                lookup = stack.enter_context(patch.object(
                    builder.socket, "gethostbyname", side_effect=AssertionError("Unexpected DNS")))
                commands = stack.enter_context(patch.object(builder, "run"))
                images = stack.enter_context(patch.object(builder, "copy_image"))
                metadata = stack.enter_context(patch.object(builder, "write_json"))
                builder.build_apps()
                lookup.assert_not_called()
                metadata.assert_called_once_with(
                    build / "hello-identity.json",
                    dict(team_name="fixture", ip_address="192.0.2.1"))
                self.assertEqual([call.args[2] for call in images.call_args_list],
                                 list(common.BASE_IMAGES))
                modes = [arg for call in commands.call_args_list for arg in call.args[0]
                         if isinstance(arg, str) and arg.startswith("MODE=")]
                self.assertEqual(modes, [f"MODE={k}" for k in common.APP_IMAGES[2:]])
                hello = next(call.args[0] for call in commands.call_args_list
                             if call.kwargs.get("cwd") == builder.AM / "apps/hello_stage1")
                self.assertIn("--what-if=hello_stage1.c", hello)
                self.assertFalse(any(arg.startswith("DST_DIR=") for arg in hello))

    def test_clean_recursive_build_and_hello_identity_refresh(self):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            root = Path(directory)
            am = root / "nexus-am"
            hello = am / "apps/hello_stage1"
            library = am / "am"
            hello.mkdir(parents=True)
            library.mkdir()
            (hello / "hello_stage1.c").write_text("fixture\n")
            (hello / "Makefile").write_text(
                "DST_DIR ?= $(CURDIR)/build/$(ARCH)\n"
                "$(shell mkdir -p $(DST_DIR))\n"
                "default: $(DST_DIR)/hello.o am\n"
                "$(DST_DIR)/hello.o: hello_stage1.c\n"
                "\t@printf '%s\\n' '$(CPPFLAGS)' > $@\n"
                "am:\n"
                "\t@$(MAKE) --no-print-directory -C ../../am\n"
                ".PHONY: default am\n")
            (library / "Makefile").write_text(
                "DST_DIR ?= $(CURDIR)/build/$(ARCH)\n"
                "ARCHIVE := $(CURDIR)/build/am-$(ARCH).a\n"
                "$(shell mkdir -p $(DST_DIR))\n"
                "default: $(ARCHIVE)\n"
                "$(ARCHIVE): $(DST_DIR)/library.o\n"
                "\t@cp $< $@\n"
                "$(DST_DIR)/library.o:\n"
                "\t@printf 'library\\n' > $@\n")
            build = root / "build"
            build.mkdir()
            (build / "boot.bin").write_bytes(bytes.fromhex("9b0210009392f2016780020000000000"))

            def run_hello(command, **kwargs):
                if kwargs.get("cwd") == hello:
                    return subprocess.run(command, cwd=hello, check=True,
                                          capture_output=True, text=True)

            stack.enter_context(patch.multiple(builder, AM=am, BUILD=build))
            stack.enter_context(patch.object(builder, "run", side_effect=run_hello))
            stack.enter_context(patch.object(builder, "copy_image"))
            stack.enter_context(patch.object(builder, "write_json"))
            stack.enter_context(patch.dict(
                os.environ, TEAM_NAME="first", TEAM_IP="192.0.2.1"))
            builder.build_apps()
            archive = library / "build/am-riscv64-xs.a"
            self.assertEqual(archive.read_text(), "library\n")
            obj = hello / "build/riscv64-xs/hello.o"
            self.assertIn("first", obj.read_text())
            with patch.dict(os.environ, TEAM_NAME="second", TEAM_IP="192.0.2.2"):
                builder.build_apps()
            self.assertIn("second", obj.read_text())
            self.assertIn("192.0.2.2", obj.read_text())
            self.assertNotIn("first", obj.read_text())
            self.assertEqual(archive.read_text(), "library\n")

    def test_emu_trace_is_disabled_by_default_and_explicitly_optional(self):
        with tempfile.TemporaryDirectory() as directory:
            emulator = Path(directory) / "emu"
            emulator.touch()
            for trace in (None, "0", "1"):
                with self.subTest(trace=trace), patch.dict(os.environ):
                    if trace is None:
                        os.environ.pop("EMU_TRACE", None)
                    else:
                        os.environ["EMU_TRACE"] = trace
                    folder = Path(directory)
                    with patch.multiple(builder, EMU=emulator, BUILD=folder, XS=folder), \
                            patch.object(builder, "rtl_identity", return_value={}), \
                            patch.object(builder, "run") as command:
                        command.return_value.stdout = (
                            f"VDOT_ARCH={common.architecture()} VDOT_WAKEUP={common.wakeup()}")
                        builder.build_emu()
                    self.assertIn(f"EMU_TRACE={trace or '0'}", command.call_args.args[0])
                    self.assertEqual(command.call_args.kwargs["env"]["VDOT_ARCH"], common.architecture())

    def test_wrong_architecture_cannot_be_reused(self):
        info = dict(source=artifacts.source_id("emu"), architecture="shared")
        with patch.object(artifacts, "record", return_value=info), \
                patch.dict(os.environ, VDOT_ARCH="fast"):
            with self.assertRaisesRegex(RuntimeError, "Architecture changed"):
                artifacts.validate_build("emu")

    def test_rtl_signatures_inspect_instantiations(self):
        with tempfile.TemporaryDirectory() as tmp:
            here = Path(tmp)
            for name in ("VDot64b", "VDotFold"):
                (here / f"{name}.sv").write_text(f"module {name}; endmodule\n")
            (here / "VIAluFix.sv").write_text("VDot64b dot ( );\n")
            (here / "VIMacU.sv").write_text("VDotFold fold ( );\n")
            (here / "Scheduler_2.sv").write_text("module Scheduler_2; endmodule\n")
            bypass = here / "BypassNetwork.sv"
            enabled = ("bypass2DataVec_REG\n" + "".join(
                f"io_fromDataPath_vf_{i}_0_bits_exuSources_0\n" for i in (0, 1)))
            bypass.write_text(enabled)
            with patch.dict(os.environ, VDOT_WAKEUP="1"):
                self.assertIn("VDot64b", artifacts.rtl_identity(here, "fast"))
                bypass.write_text(enabled + "io_fromDataPath_vf_2_0_bits_exuSources_0\n")
                with self.assertRaisesRegex(RuntimeError, "topology"):
                    artifacts.rtl_identity(here, "fast")
            with patch.dict(os.environ, VDOT_WAKEUP="0"):
                with self.assertRaisesRegex(RuntimeError, "WAKEUP"):
                    artifacts.rtl_identity(here, "fast")
                bypass.write_text("module BypassNetwork; endmodule\n")
                self.assertIn("BypassNetwork", artifacts.rtl_identity(here, "fast"))
            for other in ("pipe", "shared"):
                with self.assertRaisesRegex(RuntimeError, "inconsistent"):
                    artifacts.rtl_identity(here, other)
            # An old module file alone cannot satisfy the architecture check.
            (here / "VIAluFix.sv").write_text("// VDot64b dot ( );\n")
            with self.assertRaisesRegex(RuntimeError, "inconsistent"):
                artifacts.rtl_identity(here, "fast")


class SimulationTests(unittest.TestCase):
    def good_log(self):
        return (f"The image is /test/existing.bin\nDifftest enabled.\nThe reference model is {simulation.REF}\n"
                "HIT GOOD TRAP\nPASS=5 FAIL=0\n")

    def test_only_normal_reference_is_used_without_waveform_capture(self):
        result = subprocess.CompletedProcess([], 0, stdout=self.good_log())
        with patch.object(simulation, "run", return_value=result) as command:
            with redirect_stdout(io.StringIO()):
                simulation.simulate("existing", "existing_five_cases.log",
                                    markers=("PASS=5", "FAIL=0"))
        argv = command.call_args.args[0]
        self.assertIn(f"--diff={simulation.REF}", argv)
        self.assertNotIn("--dump-wave", argv)
        self.assertNotIn("allowed_failure", command.call_args.kwargs)

    def test_error_markers_are_rejected_even_with_good_trap(self):
        for marker in ("ABORT", "BAD TRAP", "Mismatch", "FAIL=1", "STAGE3 FAIL"):
            with self.subTest(marker=marker):
                result = subprocess.CompletedProcess([], 0, stdout=self.good_log() + marker)
                with patch.object(simulation, "run", return_value=result):
                    with self.assertRaisesRegex(RuntimeError, "Simulation reported failure"):
                        simulation.simulate("existing", "existing_five_cases.log")

    def test_all_runs_only_required_suites(self):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            root = Path(directory)
            stack.enter_context(patch.object(sys, "argv", ["run_tests.py", "--suite", "all"]))
            stack.enter_context(patch.multiple(
                simulation, BUILD=root / "build", RESULTS=root / "results"))
            stack.enter_context(patch.object(simulation, "check_sources"))
            stack.enter_context(patch.object(simulation, "sha256", return_value="0" * 64))
            stack.enter_context(patch.object(simulation, "write_json"))
            stack.enter_context(patch.object(simulation, "validate_build", return_value={}))
            stack.enter_context(patch.dict(os.environ, SIM_JOBS="1"))
            units = stack.enter_context(patch.object(simulation, "unit", side_effect=[
                "nemu_unit.log", "nemu_gemv.log"]))
            child = stack.enter_context(patch.object(simulation, "simulate"))
            stack.enter_context(redirect_stdout(io.StringIO()))
            simulation.main()
        self.assertEqual([c.args[0] for c in units.call_args_list], ["test_nemu.py", "test_gemv.py"])
        self.assertEqual([call.args[0] for call in child.call_args_list],
                         list(common.APP_IMAGES))


class LegacyLogTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.here = Path(self.temp.name)
        reference = ROOT / "reference-results/stage3"
        for name in (*analyze.LEGACY_LOGS, "nemu_unit.log"):
            shutil.copy2(reference / name, self.here / name)

    def change(self, name, before, after):
        path = self.here / name
        text = path.read_text()
        self.assertIn(before, text)
        path.write_text(text.replace(before, after, 1))

    def test_real_recordings(self):
        rows, overhead = analyze.validate_logs(self.here, legacy=True)
        metrics = analyze.summarize(rows, overhead)
        self.assertEqual(metrics["slope_speedup_median"], 3.5)
        self.assertEqual(len(rows), 21)

    def test_instruction_boundary_drift_rejected(self):
        self.change("latency_serialized.log", "413,173,74,26", "413,173,75,26")
        with self.assertRaisesRegex(RuntimeError, "Retirement boundary drift"):
            analyze.validate_logs(self.here, legacy=True)

    def test_missing_sample_rejected(self):
        self.change("latency_serialized.log", "LAT,6,256,", "IGNORED,6,256,")
        with self.assertRaisesRegex(RuntimeError, "Expected 21"):
            analyze.validate_logs(self.here, legacy=True)

    def test_false_good_trap_rejected(self):
        self.change("stage3_regression.log", "STAGE3 PASS", "STAGE3 PASS\nABORT")
        with self.assertRaisesRegex(RuntimeError, "failure marker"):
            analyze.validate_logs(self.here, legacy=True)

    def test_disabled_difftest_rejected(self):
        self.change("existing_five_cases.log", "Difftest enabled.", "Difftest disabled.")
        with self.assertRaisesRegex(RuntimeError, "failure marker"):
            analyze.validate_logs(self.here, legacy=True)

    def test_reference_mismatch_rejected(self):
        self.change("stage3_regression.log", "The reference model is ",
                    "The reference model is incorrect-")
        with self.assertRaisesRegex(RuntimeError, "different reference"):
            analyze.validate_logs(self.here, legacy=True)

    def test_wrong_numerical_result_rejected(self):
        self.change("latency_serialized.log", "74,26,36,36,36", "74,26,36,37,36")
        with self.assertRaisesRegex(RuntimeError, "Different numerical"):
            analyze.validate_logs(self.here, legacy=True)

    def test_analysis_writes_only_statistics_and_needs_only_core_logs(self):
        with redirect_stdout(io.StringIO()):
            metrics = analyze.analyze(self.here, legacy=True)
        self.assertEqual(metrics["slope_speedup_median"], 3.5)
        expected = {*analyze.LEGACY_LOGS, "nemu_unit.log",
                    "latency.csv", "metrics.json", "metrics_table.md"}
        self.assertEqual({path.name for path in self.here.iterdir()}, expected)


class PatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root / "deps/fake"
        self.repo.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.source = self.repo / "example.c"
        self.source.write_text("before\n")
        (self.repo / "unrelated.c").write_text("keep\n")
        subprocess.run(["git", "-C", self.repo, "add", "."], check=True)
        subprocess.run(["git", "-C", self.repo, "-c", "user.name=Fixture",
                        "-c", "user.email=fixture@example.invalid",
                        "commit", "-qm", "test fixture"], check=True)
        commit = subprocess.check_output(
            ["git", "-C", self.repo, "rev-parse", "HEAD"], text=True).strip()
        self.source.write_text("after\n")
        payload = subprocess.check_output(["git", "-C", self.repo, "diff"])
        self.source.write_text("before\n")
        patches = self.root / "patches"
        patches.mkdir()
        self.patchfile = patches / "example.patch"
        self.patchfile.write_bytes(payload)
        (patches / "checksums.json").write_text(json.dumps({
            "patches/example.patch": hashlib.sha256(payload).hexdigest()}))
        (patches / "expected-files.json").write_text(json.dumps({
            "fake": {"example.c": hashlib.sha256(b"after\n").hexdigest()}}))
        lock = [dict(name="fake", path="fake", commit=commit, patches=["patches/example.patch"])]
        stack = self.enterContext(ExitStack())
        stack.enter_context(patch.multiple(apply_patches, ROOT=self.root,
                                           DEPS=self.root / "deps", BUILD=self.root / "build"))
        stack.enter_context(patch.object(apply_patches, "load_lock", return_value=lock))
        stack.enter_context(redirect_stdout(io.StringIO()))

    def test_apply_is_idempotent(self):
        apply_patches.apply()
        apply_patches.apply()
        self.assertEqual(self.source.read_text(), "after\n")

    def test_conflicting_source_is_preserved(self):
        self.source.write_text("user edit\n")
        with self.assertRaises(RuntimeError):
            apply_patches.apply()
        self.assertEqual(self.source.read_text(), "user edit\n")

    def test_tampered_patch_is_rejected(self):
        self.patchfile.write_bytes(self.patchfile.read_bytes() + b"tampered\n")
        with self.assertRaisesRegex(RuntimeError, "checksum mismatch"):
            apply_patches.apply()
        self.assertEqual(self.source.read_text(), "before\n")

    def test_unrelated_tracked_edit_is_rejected_and_preserved(self):
        apply_patches.apply()
        unrelated = self.repo / "unrelated.c"
        unrelated.write_text("user edit\n")
        with self.assertRaisesRegex(RuntimeError, "Unexpected source edits"):
            apply_patches.check_sources()
        self.assertEqual(unrelated.read_text(), "user edit\n")

    def test_untracked_source_injection_is_rejected(self):
        apply_patches.apply()
        (self.repo / "extra.c").write_text("unexpected source\n")
        with self.assertRaisesRegex(RuntimeError, "Unexpected source edits"):
            apply_patches.check_sources()


if __name__ == "__main__":
    unittest.main()
