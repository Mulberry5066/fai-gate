"""中文需求 → req.json 的测试。

它只做翻译：拆不准只会让报告多一条「待复核」，不会让坏设计通过。
但这几件事必须钉住：
  1. 常见写法要拆对（3V3 / 3.3V 归一，容差、电流跟着最近的句子走）；
  2. 器件参数不能误当成电源轨（LED 压降 2V 不是一条轨）；
  3. 拆出来的需求真的能拿去跑判据（跟 01_clean_555 端到端对上）。
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fai import report as rpt  # noqa: E402
from fai.checks import RunContext, run_all  # noqa: E402
from fai.cli import main as cli_main  # noqa: E402
from fai.eprj3.model import load_project  # noqa: E402
from fai.req import load_requirement  # noqa: E402
from fai.reqtext import parse_requirement_text  # noqa: E402

CASES = ROOT / "cases"


def by_code(results):
    return {f["code"]: f for f in results}


class TestParse(unittest.TestCase):
    def test_two_rails_share_current_with_warning(self) -> None:
        parsed = parse_requirement_text("系统由 5V 电源供电，容差 ±5%，最大 2A；另需 3.3V 轨，最大 300mA。")
        rails = parsed.data["power_rails"]
        self.assertEqual([r["name"] for r in rails], ["5V", "3.3V"])
        self.assertEqual(rails[0]["current_ma"], 2000)
        self.assertEqual(rails[0]["tolerance_pct"], 5.0)
        self.assertEqual(rails[1]["current_ma"], 300)
        # 容差未纳入判据，必须留痕
        self.assertTrue(any("容差" in w for w in parsed.warnings))

    def test_3v3_normalized(self) -> None:
        parsed = parse_requirement_text("3V3 电源轨，最大电流 500mA。")
        rail = parsed.data["power_rails"][0]
        self.assertEqual(rail["name"], "3.3V")
        self.assertEqual(rail["voltage"], 3.3)
        self.assertEqual(rail["current_ma"], 500)

    def test_component_spec_is_not_a_rail(self) -> None:
        parsed = parse_requirement_text("LED 正向压降 2V，限流电阻 330 欧。")
        self.assertEqual(parsed.data["power_rails"], [])
        self.assertTrue(any("器件参数" in w for w in parsed.warnings))

    def test_other_requirements_keep_text_and_bind_check(self) -> None:
        parsed = parse_requirement_text("至少 1 个 M3 安装孔。板子要好看。")
        items = parsed.data["must_have"]
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["check"], "D301")
        self.assertNotIn("check", items[1])

    def test_no_rail_is_warned_not_silently_passed(self) -> None:
        parsed = parse_requirement_text("板子要好看。")
        self.assertTrue(any("没有识别出任何电源轨" in w for w in parsed.warnings))


class TestReportTraceability(unittest.TestCase):
    def test_report_shows_requirement_traceability(self) -> None:
        parsed = parse_requirement_text("3.3V 供电，最大 100mA。至少 1 个 M3 安装孔。")
        req = parsed.to_requirement()
        proj = load_project(CASES / "01_clean_555")
        gate = rpt.build_gate(
            proj.summary(), run_all(RunContext(project=proj, req=req)), requirement=req.to_dict()
        )
        rows = rpt.traceability_rows(gate)
        self.assertEqual([r["绑定判据"] for r in rows], ["C301", "D301"])
        self.assertTrue(all(r["结论"] == "已核对通过" for r in rows), rows)
        self.assertIn("需求对照", rpt.render_markdown(gate))
        self.assertIn("需求对照", rpt.render_html(gate))

    def test_unbound_requirement_is_visible_but_not_in_verdict(self) -> None:
        parsed = parse_requirement_text("板子要好看。")
        req = parsed.to_requirement()
        proj = load_project(CASES / "01_clean_555")
        gate = rpt.build_gate(
            proj.summary(), run_all(RunContext(project=proj, req=req)), requirement=req.to_dict()
        )
        rows = rpt.traceability_rows(gate)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["绑定判据"], "（未绑定）")
        self.assertIn("不进结论", rows[0]["结论"])


class TestEndToEnd(unittest.TestCase):
    def test_parsed_req_drives_c301_pass(self) -> None:
        parsed = parse_requirement_text("3.3V 单电源供电，最大 100mA。")
        req = parsed.to_requirement()
        proj = load_project(CASES / "01_clean_555")
        got = by_code(run_all(RunContext(project=proj, req=req)))
        self.assertEqual(got["C301"]["status"], "PASS", got["C301"]["detail"])

    def test_parsed_req_missing_rail_drives_c301_fail(self) -> None:
        parsed = parse_requirement_text("5V 电源轨，最大 1A；3.3V 电源轨，最大 100mA。")
        req = parsed.to_requirement()
        proj = load_project(CASES / "01_clean_555")
        got = by_code(run_all(RunContext(project=proj, req=req)))
        self.assertEqual(got["C301"]["status"], "FAIL")
        self.assertIn("5V", str(got["C301"]))

    def test_cli_writes_loadable_req_json(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "req.json"
            code = cli_main(["req", "--text", "3.3V 供电，容差 ±3%，最大 80mA。", "--out", str(out)])
            self.assertEqual(code, 0)
            req = load_requirement(out)
            self.assertEqual(len(req.power_rails), 1)
            self.assertEqual(req.power_rails[0]["name"], "3.3V")
            self.assertEqual(req.power_rails[0]["tolerance_pct"], 3.0)

    def test_check_accepts_chinese_req_text(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            code = cli_main(
                [
                    "check",
                    str(CASES / "01_clean_555"),
                    "--req-text",
                    "3.3V 单电源供电，最大 100mA。",
                    "--out",
                    d,
                    "--quiet",
                ]
            )
            self.assertEqual(code, 0)

    def test_check_rejects_both_req_forms(self) -> None:
        code = cli_main(
            [
                "check",
                str(CASES / "01_clean_555"),
                "--req",
                str(CASES / "01_clean_555" / "req.json"),
                "--req-text",
                "3.3V 供电。",
            ]
        )
        self.assertEqual(code, 3)

    def test_cli_rejects_two_inputs(self) -> None:
        self.assertEqual(cli_main(["req"]), 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
