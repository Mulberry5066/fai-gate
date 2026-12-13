"""判据与端到端验收的测试。

三件事必须被守住：
  1. 每个用例的预期结论（这是 README 里承诺给评审的）；
  2. 缺数据时必须是 UNKNOWN，绝不许悄悄变成 PASS；
  3. CLI 退出码稳定（CI 靠它）。
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fai.checks import CHECKS, RunContext, run_all  # noqa: E402
from fai.checks.meta import _parse_coverage  # noqa: E402
from fai.eprj3.model import load_project  # noqa: E402
from fai.req import load_requirement  # noqa: E402
from fai.cli import main as cli_main  # noqa: E402

CASES = ROOT / "cases"

# 用例 -> {判据代码: 预期状态}
EXPECTED: dict[str, dict[str, str]] = {
    "01_clean_555": {
        "X001": "PASS", "A101": "PASS", "A102": "PASS", "A103": "PASS",
        "A104": "PASS", "A105": "PASS",
        "B201": "PASS", "B202": "PASS", "C301": "PASS", "C302": "PASS",
        "D301": "PASS", "D302": "PASS", "D303": "PASS", "D304": "PASS",
    },
    "02_net_split": {
        "X001": "PASS", "A101": "PASS", "A102": "PASS", "A103": "PASS",
        "A104": "PASS", "A105": "PASS",
        "B201": "WARN", "B202": "PASS", "C301": "PASS", "C302": "PASS",
        "D301": "PASS", "D302": "PASS", "D303": "PASS", "D304": "PASS",
    },
    "03_broken_batch": {
        "X001": "PASS", "A101": "FAIL", "A102": "FAIL", "A103": "FAIL",
        "A104": "PASS", "A105": "PASS",
        "B201": "PASS", "B202": "FAIL", "C301": "FAIL", "C302": "PASS",
        "D301": "WARN", "D302": "PASS", "D303": "FAIL", "D304": "PASS",
    },
    "04_defects_extra": {
        "X001": "PASS", "A101": "PASS", "A102": "PASS", "A103": "PASS",
        "A104": "WARN", "A105": "WARN",
        "B201": "PASS", "B202": "PASS", "C301": "PASS", "C302": "WARN",
        "D301": "PASS", "D302": "PASS", "D303": "PASS", "D304": "WARN",
    },
}

EXPECTED_VERDICT = {
    "01_clean_555": "PASS",
    "02_net_split": "PASS_WITH_WARNINGS",
    "03_broken_batch": "BLOCK",
    "04_defects_extra": "PASS_WITH_WARNINGS",
}

EXPECTED_EXIT = {"01_clean_555": 0, "02_net_split": 0, "03_broken_batch": 1, "04_defects_extra": 0}


EXPECTED_EXIT = {"01_clean_555": 0, "02_net_split": 0, "03_broken_batch": 1}


def run_case(name: str, strict: bool = False):
    proj = load_project(CASES / name)
    req = load_requirement(CASES / name / "req.json")
    ctx = RunContext(project=proj, req=req, strict=strict)
    return {f["code"]: f for f in run_all(ctx)}


class TestCaseExpectations(unittest.TestCase):
    def test_all_checks_registered(self):
        codes = [c.code for c in CHECKS]
        self.assertEqual(len(codes), len(set(codes)), "判据代码重复")
        project_codes = {c.code for c in CHECKS if c.needs == "project"}
        netlist_codes = {c.code for c in CHECKS if c.needs == "netlist"}
        self.assertEqual(netlist_codes, {"N101", "N102", "N103", "N104"})
        for name, table in EXPECTED.items():
            self.assertEqual(project_codes, set(table), f"{name} 的预期表与注册表不一致")


    def test_missing_req_makes_c301_unknown(self):
        """没给需求文件时，C301 必须是「无法判定」，不能悄悄算通过。"""
        proj = load_project(CASES / "01_clean_555")
        ctx = RunContext(project=proj, req=None)
        got = {f["code"]: f for f in run_all(ctx)}
        self.assertEqual(got["C301"]["status"], "UNKNOWN")


    def test_expected_statuses(self):
        for name, table in EXPECTED.items():
            got = run_case(name)
            for code, want in table.items():
                self.assertEqual(got[code]["status"], want, f"{name} / {code}: {got[code]['detail']}")

    def test_verdicts(self):
        from fai.report import verdict

        for name, want in EXPECTED_VERDICT.items():
            findings = list(run_case(name).values())
            self.assertEqual(verdict(findings), want, name)


class TestHonesty(unittest.TestCase):
    """缺数据时必须 UNKNOWN —— 这是 FAI 的底线。"""

    def test_no_requirement_means_unknown(self):
        proj = load_project(CASES / "01_clean_555")
        got = {f["code"]: f for f in run_all(RunContext(project=proj, req=None))}
        self.assertEqual(got["C301"]["status"], "UNKNOWN")
        self.assertIn("需求", got["C301"]["detail"])

    def test_missing_rail_blocks_the_gate(self):
        """反例：需求声明了 5V_USB，设计里只有 3.3V -> C301 FAIL，整份 BLOCK。"""
        from fai.report import verdict

        proj = load_project(CASES / "01_clean_555")
        req = load_requirement(CASES / "01_clean_555" / "req_missing_rail.json")
        got = {f["code"]: f for f in run_all(RunContext(project=proj, req=req))}
        self.assertEqual(got["C301"]["status"], "FAIL")
        self.assertIn("5V_USB", str(got["C301"]), "证据要点名是哪条轨缺了")
        self.assertEqual(verdict(list(got.values())), "BLOCK")

    def test_strict_escalates_heuristic(self):
        normal = run_case("02_net_split", strict=False)
        strict = run_case("02_net_split", strict=True)
        self.assertEqual(normal["B201"]["status"], "WARN")
        self.assertEqual(strict["B201"]["status"], "FAIL")
        # 非启发式判据不受 strict 影响
        self.assertEqual(strict["A101"]["status"], normal["A101"]["status"])

    def test_empty_project_is_not_pass(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "Empty.eprj3").write_text("{}", encoding="utf-8")
            proj = load_project(d)
            got = {f["code"]: f for f in run_all(RunContext(project=proj, req=None))}
            self.assertEqual(got["X001"]["status"], "FAIL")
            self.assertNotEqual(got["A101"]["status"], "PASS")
            self.assertNotEqual(got["D302"]["status"], "PASS")


class TestCli(unittest.TestCase):
    def test_exit_codes_and_artifacts(self):
        with tempfile.TemporaryDirectory() as d:
            for name, want_exit in EXPECTED_EXIT.items():
                out = Path(d) / name
                code = cli_main([
                    "check", str(CASES / name), "--req", str(CASES / name / "req.json"),
                    "--out", str(out), "--quiet",
                ])
                self.assertEqual(code, want_exit, name)
                for f in ("gate.json", "GATE.md", "GATE.html"):
                    self.assertTrue((out / f).exists(), f"{name} 缺 {f}")
                md = (out / "GATE.md").read_text(encoding="utf-8")
                self.assertIn("结论：", md)

    def test_unknown_requirement_path_is_error(self):
        code = cli_main(["check", str(CASES / "01_clean_555"), "--req", "no_such_req.json", "--quiet"])
        self.assertEqual(code, 3)

    def test_rules_command(self):
        import contextlib
        import io

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(cli_main(["rules"]), 0)
        out = buf.getvalue()
        self.assertIn("A101", out)
        self.assertIn("B201", out)


class TestEvidenceTruncation(unittest.TestCase):
    """证据超过阈值时必须主动披露省略数量 —— 不能假装只有这么多。"""

    def test_take_helper(self):
        from fai.checks.base import take

        shown, omitted = take(list(range(15)), 10)
        self.assertEqual(len(shown), 10)
        self.assertEqual(omitted, 5)

    def test_truncation_is_disclosed(self):
        import json

        from fai.checks.base import FAIL

        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "Many.eprj3").write_text("", encoding="utf-8")
            sch = Path(d) / "sch" / "MainSheet"
            sch.mkdir(parents=True)
            rows = []
            for i in range(12):  # 12 个器件全都没封装
                header = {"type": "COMPONENT", "ticket": i + 1, "id": f"c{i}"}
                payload = {"designator": f"R{i}", "name": "R"}
                rows.append(
                    json.dumps(header, ensure_ascii=False) + "||" + json.dumps(payload, ensure_ascii=False) + "|"
                )
            (sch / "SCH_1.esch2").write_text("\n".join(rows), encoding="utf-8")

            got = {f["code"]: f for f in run_all(RunContext(project=load_project(d), req=None))}
            a101 = got["A101"]
            self.assertEqual(a101["status"], FAIL)
            self.assertEqual(a101["samples_omitted"], 2)
            self.assertIn("另有 2 条未列出", a101["detail"])


class X001HygieneTest(unittest.TestCase):
    """X001 要把「0 焊盘的残留网名」摊出来——它是评审能看懂的工程卫生信号。"""

    def test_empty_net_names_are_disclosed(self) -> None:
        from types import SimpleNamespace

        p = SimpleNamespace(
            files=["board.epcb2"],
            records=[object()],
            components=[object()],
            has_pcb=True,
            outline=None,
            pcb_net_names=["GND", "$41N1526", "OLD_NAME"],
            pad_net_components={"GND": ("U1",)},
            all_net_names=["GND", "$41N1526", "OLD_NAME"],
            coverage={"unmapped_record_types": []},
            comps=lambda side: [object()] if side == "pcb" else [],
        )
        res = _parse_coverage(RunContext(project=p))
        self.assertEqual(res.status, "PASS")
        self.assertIn("2 个网名在 PCB 上没有焊盘", res.detail)
        self.assertIn("1 个是 EDA 自动命名", res.detail)


if __name__ == "__main__":
    unittest.main()
