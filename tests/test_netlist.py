"""网表判据（N 组）测试 —— 连接意图这一路输入。"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "cases"

from fai.checks import CHECKS, RunContext, run_all  # noqa: E402
from fai.netlist import NetlistError, load_netlist, parse_netlist_text  # noqa: E402

CLEAN = CASES / "net_clean" / "net_clean.net"
BROKEN = CASES / "net_broken" / "net_broken.net"
WARN_ONLY = CASES / "net_warn_only" / "net_warn_only.net"


def _run(path: Path, strict: bool = False) -> dict[str, dict]:
    nl = load_netlist(path)
    ctx = RunContext(project=None, netlist=nl, strict=strict)
    return {f["code"]: f for f in run_all(ctx)}


class TestParse(unittest.TestCase):
    def test_clean_netlist_shapes(self) -> None:
        nl = load_netlist(CLEAN)
        self.assertEqual(len(nl.comps), 6)
        self.assertEqual(len(nl.nets), 4)
        self.assertEqual(nl.comps_by_ref["U1"].value, "NE555")
        self.assertEqual(nl.net_of("U1", "8"), ["+3V3"])
        self.assertEqual(nl.net_of("U1", "3"), ["OUT"])
        self.assertEqual(nl.net_of("TP1", "1"), ["OUT"])
        self.assertEqual(nl.unconnected_comps(), [])

    def test_broken_netlist_facts(self) -> None:
        nl = load_netlist(BROKEN)
        self.assertEqual(nl.duplicated_refs(), {"R1": 2})
        self.assertEqual(nl.unconnected_comps(), ["D1"])
        self.assertEqual([n.name for n in nl.single_pin_nets()], ["Net-(U2-Pad5)"])

    def test_escaped_and_unicode_strings(self) -> None:
        text = '(export (components (comp (ref "R1") (value "10k\\"5%"))))'
        nl = parse_netlist_text(text)
        self.assertEqual(nl.comps[0].value, '10k"5%')

    def test_non_kicad_netlist_is_rejected(self) -> None:
        with self.assertRaises(NetlistError) as cm:
            parse_netlist_text('<?xml version="1.0"?><eagle></eagle>')
        self.assertIn("KiCad", str(cm.exception))

    def test_empty_file_is_rejected(self) -> None:
        with self.assertRaises(NetlistError):
            parse_netlist_text("   \n  ")

    def test_unbalanced_parens_is_rejected(self) -> None:
        with self.assertRaises(NetlistError):
            parse_netlist_text('(export (components (comp (ref "R1"))')


class TestChecks(unittest.TestCase):
    def test_clean_netlist_passes_all_four(self) -> None:
        got = _run(CLEAN)
        self.assertEqual(len(got), 4)
        for code, f in got.items():
            self.assertEqual(f["status"], "PASS", f"{code}: {f['detail']}")
        self.assertEqual(sorted(got), ["N101", "N102", "N103", "N104"])

    def test_broken_netlist_findings(self) -> None:
        got = _run(BROKEN)
        self.assertEqual(got["N101"]["status"], "WARN")
        self.assertIn("1 条网络", got["N101"]["detail"])
        self.assertIn("Net-(U2-Pad5)", str(got["N101"]["evidence"]))
        self.assertEqual(got["N102"]["status"], "WARN")
        self.assertIn("+5V", str(got["N102"]["evidence"]))
        self.assertEqual(got["N103"]["status"], "WARN")
        self.assertIn("D1", str(got["N103"]["evidence"]))
        self.assertEqual(got["N104"]["status"], "FAIL")
        self.assertIn("R1", str(got["N104"]["evidence"]))

    def test_warn_only_defaults_to_pass_with_warnings(self) -> None:
        from fai.report import verdict

        got = _run(WARN_ONLY)
        self.assertEqual(got["N101"]["status"], "WARN")
        for code in ("N102", "N103", "N104"):
            self.assertEqual(got[code]["status"], "PASS", code)
        self.assertEqual(verdict(list(got.values())), "PASS_WITH_WARNINGS")
        self.assertEqual(verdict(list(_run(WARN_ONLY, strict=True).values())), "BLOCK")

    def test_strict_escalates_heuristics(self) -> None:
        got = _run(BROKEN, strict=True)
        self.assertEqual(got["N101"]["status"], "FAIL")
        self.assertEqual(got["N102"]["status"], "FAIL")
        self.assertEqual(got["N103"]["status"], "FAIL")

    def test_no_caps_means_unknown_not_pass(self) -> None:
        text = (
            '(export (components (comp (ref "U1") (value "X"))) '
            '(nets (net (code "1") (name "+5V") (node (ref "U1") (pin "1")) '
            '(node (ref "U2") (pin "1")))))'
        )
        nl = parse_netlist_text(text)
        ctx = RunContext(project=None, netlist=nl)
        got = {f["code"]: f for f in run_all(ctx)}
        self.assertEqual(got["N102"]["status"], "UNKNOWN")

    def test_project_checks_do_not_run_in_netlist_mode(self) -> None:
        nl = load_netlist(CLEAN)
        ctx = RunContext(project=None, netlist=nl)
        codes = {f["code"] for f in run_all(ctx)}
        self.assertFalse(codes & {"X001", "A101", "B201", "C301", "D301"})
        self.assertTrue(all(c in {"N101", "N102", "N103", "N104"} for c in codes))

    def test_check_declares_input_kind(self) -> None:
        by_code = {c.code: c for c in CHECKS}
        self.assertEqual(by_code["N101"].needs, "netlist")
        self.assertEqual(by_code["A101"].needs, "project")
        self.assertTrue(by_code["N101"].heuristic)
        self.assertFalse(by_code["N104"].heuristic)


class TestCli(unittest.TestCase):
    def _cli(self, *argv: str) -> subprocess.CompletedProcess[str]:
        env = {"PYTHONPATH": str(ROOT / "src"), "PYTHONIOENCODING": "utf-8"}
        import os
        env = dict(os.environ, **env)
        return subprocess.run(
            [sys.executable, "-m", "fai", "netlist", *argv],
            capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, cwd=str(ROOT),
        )

    def test_clean_exit_zero_and_report_written(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            proc = self._cli(str(CLEAN), "--out", d)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("PASS", proc.stdout)
            md = (Path(d) / "GATE.md").read_text(encoding="utf-8")
            self.assertIn("网表判据说明", md)
            self.assertIn("N104", md)

    def test_broken_exit_one(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            proc = self._cli(str(BROKEN), "--out", d)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertIn("BLOCK", proc.stdout)

    def test_missing_file_is_input_error(self) -> None:
        proc = self._cli(str(CASES / "nope.net"))
        self.assertEqual(proc.returncode, 3)
        self.assertIn("无法读取网表", proc.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
