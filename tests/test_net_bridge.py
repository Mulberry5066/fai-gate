"""B201 的「拆网」语义：近名网被器件串联桥接时不算命名事故。

2026-12-10 在泰山派官方板上踩出来：`TYPEC1_SSTX1N` 与 `TYPEC1_SSTX_1N` 是 Type-C
差分对串联 AC 耦合电容后拆出的两段网，网名相近、数字串相同，旧版 B201 全报。
真正的信号是「两条网没有任何器件把它们连起来」——那才会出现两片不相连的铜皮。
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fai.checks.b_consistency import B201  # noqa: E402
from fai.checks.base import RunContext  # noqa: E402
from fai.eprj3.model import Project  # noqa: E402


def _ctx(
    names: list[str], comps: dict[str, set[str]], sch: list[str] | None = None
) -> RunContext:
    proj = Project(root=Path("."))
    proj.pcb_net_names = list(names)
    proj.sch_net_names = list(sch or [])
    proj.__dict__["pad_net_components"] = comps  # cached_property 的缓存槽
    return RunContext(project=proj)


class BridgedSplitTest(unittest.TestCase):
    def test_series_part_makes_split_intentional(self):
        res = B201.fn(_ctx(["TYPEC1_SSTX1N", "TYPEC1_SSTX_1N"], {
            "TYPEC1_SSTX1N": {"c1", "j1"}, "TYPEC1_SSTX_1N": {"c1", "u1"},
        }))
        self.assertEqual(res.status, "PASS")
        self.assertIn("设计意图", res.detail)

    def test_unbridged_still_warns(self):
        res = B201.fn(_ctx(["VCC_3V3", "VCC3V3"], {"VCC_3V3": {"u1"}, "VCC3V3": {"u2"}}))
        self.assertEqual(res.status, "WARN")
        self.assertIn("VCC_3V3", str(res.evidence))

    def test_schematic_only_net_still_warns(self):
        """原理图里有标签、PCB 上没有焊盘：网络没落到板子上，要写明原因。"""
        res = B201.fn(
            _ctx(
                ["USB30_2_SSTXN", "USB30_2_SSTX_N"],
                {"USB30_2_SSTX_N": {"j1", "u2"}},
                sch=["USB30_2_SSTXN"],
            )
        )
        self.assertEqual(res.status, "WARN")
        self.assertIn("没有焊盘", str(res.evidence))

    def test_orphan_netname_is_ignored(self):
        """0 焊盘、原理图也没引用 = 改名残留（EDA 网络面板同样看不到），不参与比对。"""
        res = B201.fn(_ctx(["USB30_2_SSTXN", "USB30_2_SSTX_N"], {"USB30_2_SSTX_N": {"j1", "u2"}}))
        self.assertEqual(res.status, "PASS")
        self.assertIn("残留", res.detail)


if __name__ == "__main__":
    unittest.main()
