"""需求电源轨 vs 设计网名的核对语义（2026-12-10 在泰山派官方板上踩出来的）。

两条规矩必须钉住：
  1. 需求写「5V」，设计里叫 `VCC5V0_SYS` 也算覆盖 —— 靠网名里自称的电压认，
     不能只做字符串归一化（`5V` 的数字串是 `5`、`5V0` 是 `50`，永远对不上）；
  2. 「设计里出现需求没写的电压」按**电压种类**汇总告警，不是每个网名报一条
     （官方板 53 个网名、11 种电压，逐条报就是噪音）。
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fai.checks.base import RunContext  # noqa: E402
from fai.checks.c_electrical import C301, C302  # noqa: E402
from fai.eprj3.model import Project  # noqa: E402
from fai.req import Requirement  # noqa: E402


def _ctx(nets: list[str], rails: list[dict]) -> RunContext:
    proj = Project(root=Path("."))
    proj.pcb_net_names = list(nets)
    return RunContext(project=proj, req=Requirement(power_rails=rails))


class RailCoverageTest(unittest.TestCase):
    def test_declared_voltage_counts_as_coverage(self):
        """需求 5V，设计里是 `VCC5V0_SYS` —— 名不同、电压一致，算覆盖。"""
        res = C301.fn(_ctx(["GND", "VCC5V0_SYS"], [{"name": "5V", "voltage": 5.0}]))
        self.assertEqual(res.status, "PASS")
        self.assertIn("VCC5V0_SYS", res.detail)

    def test_missing_rail_still_blocks(self):
        res = C301.fn(_ctx(["GND", "VCC_3V3"], [{"name": "5V", "voltage": 5.0}]))
        self.assertEqual(res.status, "FAIL")
        self.assertIn("5V", str(res.evidence))

    def test_detail_prefers_power_rail_over_control_signal(self):
        """`VCC_5V0_PWREN_H` 名字里也有 5V0，但它是使能信号，代表应当选 VCC5V0_SYS。"""
        res = C301.fn(
            _ctx(["VCC_5V0_PWREN_H", "VCC5V0_SYS"], [{"name": "5V", "voltage": 5.0}])
        )
        self.assertEqual(res.status, "PASS")
        self.assertIn("VCC5V0_SYS", res.detail)
        self.assertNotIn("PWREN", res.detail)


class UndeclaredVoltageTest(unittest.TestCase):
    def test_groups_by_voltage_instead_of_per_net(self):
        res = C302.fn(
            _ctx(
                ["VCC_3V3", "VCC_1V8", "VDD_1V8", "VDDA_0V75"],
                [{"name": "3.3V", "voltage": 3.3}],
            )
        )
        self.assertEqual(res.status, "WARN")
        self.assertEqual(len(res.evidence), 2, "1.8V 与 0.75V 各一行")
        first = res.evidence[0]
        self.assertEqual(first["需求里没有的电压"], "0.7V")  # 0.75 四舍五入到两位
        self.assertEqual(first["涉及网络数"], 1)

    def test_all_declared_voltages_pass(self):
        res = C302.fn(
            _ctx(["VCC_3V3", "VCC5V0_SYS"], [{"name": "3.3V", "voltage": 3.3}, {"name": "5V", "voltage": 5.0}])
        )
        self.assertEqual(res.status, "PASS")

    def test_no_declared_voltage_in_names_passes(self):
        res = C302.fn(_ctx(["GND", "I2C_SCL"], [{"name": "3.3V", "voltage": 3.3}]))
        self.assertEqual(res.status, "PASS")


if __name__ == "__main__":
    unittest.main()
