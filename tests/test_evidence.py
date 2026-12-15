"""Negative tests for the optimized evidence. No HDL compiler or cell libraries needed."""

import gzip
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import analyze
import digits
import evidence
import layout
import loop_route
import matrix
import prove
import report
import sta_report
import trace_model
from common import sha256, write_json
from workloads import TRAP_WORDS


class Measurements(unittest.TestCase):
    def test_trap_field_and_order_are_all_mandatory(self):
        rows = [f"TRAP,{i},2,1,1,1,{word}" for i, word in enumerate(TRAP_WORDS)]
        analyze.validate_contract("\n".join(rows))
        for field in range(1, 7):
            modified = rows[0].split(",")
            modified[field] = str(int(modified[field]) ^ 1)
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                analyze.validate_contract("\n".join([",".join(modified), *rows[1:]]))
        with self.assertRaises(RuntimeError):
            analyze.validate_contract("\n".join(reversed(rows)))

    def test_same_value_from_wrong_producer_fails(self):
        # All RAW results are 36. Comparing values alone misses an incorrect mux selection.
        retired = [dict(issued=2*i, wb=2*i+1, operands=[v], origins=[(13, 2*i-1)],
                        port=13, expected=v)
                   for i, (_, v) in enumerate(trace_model.expected_retirements("latency"))]
        self.assertEqual(trace_model.analyze_issue("latency", retired)["dependent_intervals"], {"2": 2331})
        retired[17]["origins"] = [(15, 33)]
        with self.assertRaisesRegex(RuntimeError, "another result"):
            trace_model.analyze_issue("latency", retired)

    def test_inference_checks_every_hidden_value(self):
        path = evidence.ARCHIVE / "fast/digits/abi.bin.gz"
        raw = bytearray(gzip.decompress(path.read_bytes()))
        self.assertEqual(len(digits.read_abi(raw)), digits.NSAMPLES * len(digits.KERNELS))
        raw[-1] ^= 1
        with self.assertRaisesRegex(RuntimeError, "ABI mismatch"):
            digits.read_abi(raw)
        with self.assertRaisesRegex(RuntimeError, "Incomplete"):
            digits.read_abi(raw[:-1])

    def test_paired_slope_not_ratio_of_medians(self):
        rows = [dict(n=n, sample=i, base_cycles=100+a*n, custom_cycles=40+b*n, base_instret=10, custom_instret=5)
                for i, (a, b) in enumerate([(2, 1)]*3 + [(4, 8)]*3 + [(8, 4)])
                for n in (16, 64, 256)]
        values = analyze.summarize(rows)
        self.assertEqual(values["slope_base_median"], values["slope_custom_median"])
        self.assertEqual(values["slope_speedup_median"], 2)


class PhysicalEvidence(unittest.TestCase):
    def test_booth_pipeline_write_must_be_delayed(self):
        graph = evidence.read(evidence.ARCHIVE / "pipe/proof/VDot64b.json")
        self.assertEqual(prove.prove(graph, "VDot64b", "pipe")["intermediate_bits"], 66)
        out = graph["ports"]["io_vd"][0]
        driver = next(g for g in graph["gates"] if g[0] == out)
        self.assertEqual(driver[1], "reg")
        driver[3] = graph["ports"]["io_fire"][0]
        with self.assertRaisesRegex(RuntimeError, "write enable"):
            prove.prove(graph, "VDot64b", "pipe")

    def test_unrelated_lane_is_detected_by_polynomial(self):
        graph = evidence.read(evidence.ARCHIVE / "fast/proof/VDot64b.json")
        bits = graph["ports"]["io_vs1"]
        bits[7], bits[15] = bits[15], bits[7]
        with self.assertRaisesRegex(RuntimeError, "nonzero difference"):
            prove.prove(graph, "VDot64b", "fast")

    def test_routing_rejects_missing_results_or_drc(self):
        report_path = evidence.ARCHIVE / "physical/slice/route/quiet-1/nangate45/route.log"
        body = report_path.read_text()
        self.assertGreater(sta_report.layout(body, 0)["wire_um"], 0)
        for text, size in [(body, 10), (body.replace("VDOT_ROUTED", ""), 0),
                           (body.replace("Number of violations = 0.", "Number of violations = 1."), 0)]:
            with self.assertRaises(RuntimeError):
                sta_report.layout(text, size)

    def test_negative_slack_preserved_and_wrong_clock_rejected(self):
        path = evidence.ARCHIVE / "physical/slice/route/tree-1/nangate45/routed-TT.sta"
        text = path.read_text()
        checked = sta_report.timing(text, "nangate45", True, period_ps=1250)
        self.assertLess(checked["setup_ps"], 0)
        self.assertGreater(checked["hold_ps"], 0)
        with self.assertRaises(RuntimeError):
            sta_report.timing(text, "nangate45", True, period_ps=2500)
        with self.assertRaises(RuntimeError):
            sta_report.timing(text.replace("clock network delay (propagated)", "ideal"),
                              "nangate45", True, period_ps=1250)

    def test_def_path_matches_the_same_sta_report(self):
        folder = evidence.ARCHIVE / "physical/slice"
        for name in layout.DESIGNS:
            data = evidence.read(folder / "layout" / (name + ".json"))
            points, nets = layout.critical((folder / "route" / name / "nangate45/routed-TT.sta").read_text())
            self.assertEqual(points, data["path"])
            self.assertEqual(len(points), len(nets)+1)
            self.assertEqual(len(data["wires"]), len(nets))


class ExecutionLoop(unittest.TestCase):
    def test_clock_gate_observes_all_controls(self):
        text = ("module DotLoop(clock);\n  input clock;\n"
                "  CLKGATETST_X8 gate0 (.E(func), .SE(test), .GCK(branch), .CK(clock));\n"
                "endmodule\n")
        gates, design = loop_route.cut_clocks(text)
        self.assertEqual(gates, {"gate0": "CLKGATETST_X8"})
        for index, pin in enumerate(("clock", "func", "test")):
            self.assertIn(f"assign icg_inputs[{index}] = {pin} ;", design)
        self.assertIn("assign branch = icg_state[0]", design)
        for bad in (text.replace(".SE(test), ", ""), text.replace(".SE", ".E"),
                    text.replace("CLKGATETST_X8", "CLKGATE_X1")):
            with self.assertRaises(RuntimeError):
                loop_route.cut_clocks(bad)

    @unittest.skipUnless(
        (evidence.ARCHIVE / "fast/loop/registers.json").is_file(),
        "combined execution-loop route was not included in this snapshot",
    )
    def test_rejects_lost_execution_paths(self):
        path = evidence.ARCHIVE / "fast/loop"
        groups = evidence.read(path / "registers.json")
        rows = loop_route.measure_arcs(path, "fast", groups, "routed")
        self.assertEqual(len(rows), 10)
        self.assertIn(("byte13", "pipe15"), [(r["launch"], r["capture"]) for r in rows])
        groups["pipe15"], groups["pipe13"] = groups["pipe13"], groups["pipe15"]
        with self.assertRaises(RuntimeError):
            loop_route.measure_arcs(path, "fast", groups, "routed")


class Release(unittest.TestCase):
    def test_index_rejects_changes_and_links(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            data = folder / "raw"
            data.write_text("good")
            write_json(folder / evidence.INDEX, {"raw": sha256(data)})
            self.assertEqual(evidence.verify_inventory(folder), 1)
            data.write_text("bad")
            with self.assertRaises(RuntimeError):
                evidence.verify_inventory(folder)
            data.write_text("good")
            (folder / "extra").write_text("unlisted")
            with self.assertRaises(RuntimeError):
                evidence.verify_inventory(folder)
            (folder / "link").symlink_to(data)
            with self.assertRaisesRegex(RuntimeError, "link"):
                evidence.inventory(folder)

    def test_collection_does_not_replace_previous_archive(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            with self.assertRaisesRegex(RuntimeError, "new directory"):
                matrix.assemble(folder, folder)

    def test_html_payload_round_trip(self):
        sample = {"label": "</script><script>alert(1)</script>", "delay": -1.2}
        html = report.render(sample)
        body = html.split('type="application/json">', 1)[1].split("</script>", 1)[0]
        self.assertEqual(json.loads(body), sample)
        self.assertNotIn(sample["label"], html)


if __name__ == "__main__":
    unittest.main()
