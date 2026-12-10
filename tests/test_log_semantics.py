"""真实工程包带来的三条格式语义（依据客户端 `doc format` / `easyeda-format.md`）。

2026-12-09 拿 4.1.126 导出的真实工程包跑了一遍，暴露出解析层三处偏差，这里各钉一条：
  1. 记录流是**追加日志**：同 type/id 只认 ticket 最大的，删除记录载荷是空字符串；
  2. 网络记录的 id 可能是数组（`["NET","GND"]`），名字要取出来而不是字符串化；
  3. PCB 板框是 `POLY` + `path:["R",x,y,w,h,rot,r]`（矩形指令），不是 BOARD/OUTLINE 记录类型。
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fai.eprj3.model import decode_path, load_project  # noqa: E402
from fai.eprj3.reader import compact, parse_records  # noqa: E402


class CompactTest(unittest.TestCase):
    def test_keeps_latest_ticket_and_drops_deleted(self):
        text = "".join(
            [
                '{"type":"COMPONENT","ticket":1,"id":"e1"}||{"designator":"U?"}|\n',
                '{"type":"COMPONENT","ticket":5,"id":"e1"}||{"designator":"U1"}|\n',
                '{"type":"COMPONENT","ticket":2,"id":"e2"}||""|\n',
                '{"type":"ATTR","ticket":1,"id":"a1"}||{"key":"Designator","value":"U1"}|\n',
            ]
        )
        records, deleted, old = compact(parse_records(text, "unit.esch2"))
        kept = {(r.type, str(r.oid)): r.payload for r in records}
        self.assertEqual(deleted, 1)
        self.assertEqual(old, 1)
        self.assertEqual(kept[("COMPONENT", "e1")]["designator"], "U1")
        self.assertNotIn(("COMPONENT", "e2"), kept)
        self.assertIn(("ATTR", "a1"), kept)


class DocScopeTest(unittest.TestCase):
    """v4 的 id 是**文档内**短 id（e54 在 FOOTPRINT/SYMBOL/PCB 里都重复出现）。

    只按 (file, type, id) 收敛会把后一份文档的同 id 记录当成前一份的新版本丢掉；
    ATTR 又靠 parentId 指回 id，一旦丢记录，器件就在原理图里"消失"。
    """

    @staticmethod
    def _doc(kind: str, ticket: int, uuid: str) -> str:
        return '{"type":"DOCHEAD","ticket":%d}||{"docType":"%s","uuid":"%s"}|\n' % (
            ticket, kind, uuid)

    @staticmethod
    def _comp(ticket: int, oid: str, designator: str) -> str:
        return '{"type":"COMPONENT","ticket":%d,"id":"%s"}||{"designator":"%s"}|\n' % (
            ticket, oid, designator)

    def _two_docs(self) -> str:
        return "".join([
            self._doc("SCH_PAGE", 1, "s1"),
            self._comp(3, "e54", "U6"),
            '{"type":"ATTR","ticket":4,"id":"a1"}||{"key":"Designator","value":"U6","parentId":"e54"}|\n',
            self._doc("PCB", 5, "p1"),
            self._comp(6, "e54", "U6"),
        ])

    def test_same_id_in_two_documents_survives_compaction(self):
        records, _, old = compact(parse_records(self._two_docs(), "unit.epru"))
        comps = [r for r in records if r.type == "COMPONENT"]
        self.assertEqual(len(comps), 2, "两份文档里的同 id 器件必须都保留")
        self.assertEqual(old, 0)
        self.assertNotEqual(comps[0].doc, comps[1].doc)

    def test_attr_is_scoped_to_its_own_document(self):
        """ATTR 的 parentId 只在同一份文档内指回器件，不能串到另一份文档。"""
        text = "".join([
            self._doc("SCH_PAGE", 1, "s1"),
            self._comp(2, "e9", "U?"),
            self._doc("PCB", 3, "p1"),
            self._comp(4, "e9", "R3"),
            '{"type":"ATTR","ticket":5,"id":"a2"}||{"key":"Designator","value":"R3","parentId":"e9"}|\n',
        ])
        records, _, _ = compact(parse_records(text, "unit.epru"))
        sch = next(r for r in records if r.type == "COMPONENT" and r.doc_type == "SCH_PAGE")
        pcb = next(r for r in records if r.type == "COMPONENT" and r.doc_type == "PCB")
        self.assertEqual(sch.doc, 0)
        self.assertEqual(pcb.doc, 2)


class NetNameTest(unittest.TestCase):
    def test_array_id_yields_plain_net_name(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pcb = root / "board.epcb2"
            pcb.write_text(
                '{"type":"DOCHEAD","ticket":1}||{"docType":"PCB"}|\n'
                '{"type":"NET","ticket":1,"id":["NET","GND"]}||{"netType":"GROUND"}|\n'
                '{"type":"NET","ticket":1,"id":["NET","VCC_3V3"]}||{"netType":"POWER"}|\n',
                encoding="utf-8",
            )
            proj = load_project(root)
            self.assertEqual(sorted(proj.pcb_net_names), ["GND", "VCC_3V3"])


class RectPathTest(unittest.TestCase):
    def test_rectangle_command(self):
        pts = decode_path(["R", -5, 0, 2755.9055, 1574.8031, 0, 19.685])
        self.assertEqual(len(pts), 4)
        self.assertEqual(pts[0], (-5.0, 0.0))
        self.assertEqual(pts[2], (2750.9055, 1574.8031))

    def test_flat_line_command(self):
        pts = decode_path([0, 0, "L", 100, 0, 100, 50, 0, 50])
        self.assertEqual(pts, [(0.0, 0.0), (100.0, 0.0), (100.0, 50.0), (0.0, 50.0)])


if __name__ == "__main__":
    unittest.main()


class TestV4JudgementScope(unittest.TestCase):
    """A101/A102 的判定域：电源口不参与、封装归属侧按覆盖率选。"""

    def _project(self, comps):
        from fai.eprj3.model import Component, Project

        proj = Project(root=Path("."))
        proj.components = list(comps)
        return proj

    def test_power_symbol_is_not_a_bom_part(self) -> None:
        from fai.checks.a_integrity import A101, A102
        from fai.checks.base import RunContext
        from fai.eprj3.model import Component

        proj = self._project(
            [
                Component(side="sch", oid="g1", designator=None, attrs={"Global Net Name": "GND"}),
                Component(side="sch", oid="c1", designator="C1", footprint="0603", value="100nF"),
            ]
        )
        ctx = RunContext(project=proj)
        self.assertEqual(A101.fn(ctx).status, "PASS")  # GND 口没有封装也不算缺失
        self.assertEqual(A102.fn(ctx).status, "PASS")  # GND 口没有位号也不算缺失

    def test_footprint_side_is_the_covered_side(self) -> None:
        from fai.checks.a_integrity import A101
        from fai.checks.base import RunContext
        from fai.eprj3.model import Component

        # 合成夹具形态：PCB 侧没有封装、原理图侧有 → 判原理图侧
        proj = self._project(
            [
                Component(side="sch", oid="s1", designator="R1", footprint="0603"),
                Component(side="pcb", oid="p1", designator="R1", footprint=None),
            ]
        )
        self.assertEqual(A101.fn(RunContext(project=proj)).status, "PASS")

        # 真实工程包形态：PCB 侧有封装、原理图侧没有 → 判 PCB 侧，缺的就是真缺
        proj = self._project(
            [
                Component(side="sch", oid="s1", designator="R1"),
                Component(side="pcb", oid="p1", designator="R1", footprint="0603"),
                Component(side="pcb", oid="p2", designator="R2"),
            ]
        )
        res = A101.fn(RunContext(project=proj))
        self.assertEqual(res.status, "FAIL")
        self.assertIn("1/2", res.detail)

    def test_nonstandard_designator_warns_but_std_blocks(self) -> None:
        from fai.checks.a_integrity import A102
        from fai.checks.base import RunContext
        from fai.eprj3.model import Component

        proj = self._project([Component(side="pcb", oid="p1", designator="10U")])
        res = A102.fn(RunContext(project=proj))
        self.assertEqual(res.status, "WARN")
        self.assertIn("标准格式", res.detail)

    def test_opaque_footprint_id_not_treated_as_family(self) -> None:
        """封装只是内部 id 时不猜族：实测 'db6739e844fb56cb' 曾被当成 D 类封装误报 A104。"""
        from fai.checks.a_integrity import _footprint_family

        self.assertIsNone(_footprint_family("db6739e844fb56cb"))
        self.assertIsNone(_footprint_family("c07ce5c4aedee2c3"))
        self.assertEqual(_footprint_family("R0603"), "R")
        self.assertIsNone(_footprint_family("SOT-23_L"))  # 只认无源件族，不猜所有封装

    def test_footprint_inherited_from_library_is_unknown(self) -> None:
        """真机实测：工程里带封装文档、器件却无 Footprint 属性 → 器件库继承，判待复核。

        泰山派官方板 1497 个 PCB 器件里 FPC7/FPC8/U30 就是这样，EDA 界面看得到封装。
        """
        from fai.checks.a_integrity import A101
        from fai.checks.base import RunContext
        from fai.eprj3.model import Component

        keep_fp = [
            Component(side="pcb", oid="p1", designator="R1", footprint="fp_0603"),
            Component(side="pcb", oid="p2", designator="R2", footprint=None,
                      attrs={"Designator": "R2", "Device": "d1"}),
        ]
        proj = self._project(keep_fp)
        proj.records = [type("R", (), {"type": "DOCHEAD", "payload": {"docType": "FOOTPRINT"}})()]
        res = A101.fn(RunContext(project=proj))
        self.assertEqual(res.status, "UNKNOWN")
        self.assertIn("器件库继承", res.detail)

    def test_footprint_never_in_package_still_blocks(self) -> None:
        """工程里连一份封装文档都没有 → 封装数据没进工程，维持不通过。"""
        from fai.checks.a_integrity import A101
        from fai.checks.base import RunContext
        from fai.eprj3.model import Component

        proj = self._project([Component(side="pcb", oid="p1", designator="U1")])
        res = A101.fn(RunContext(project=proj))
        self.assertEqual(res.status, "FAIL")

    def test_multi_unit_symbol_shares_designator(self) -> None:
        """多单元符号（同 Unique ID）共用位号是合法的；复制件（不同 Unique ID）才算重复。

        泰山派 RK3588 在原理图里拆成 26 个单元，Unique ID 全是 UNIQUEU139。
        """
        from fai.checks.a_integrity import A102
        from fai.checks.base import RunContext
        from fai.eprj3.model import Component

        units = [
            Component(side="sch", oid=f"u{i}", designator="U139",
                      attrs={"Designator": "U139", "Unique ID": "UNIQUEU139"})
            for i in range(3)
        ]
        res = A102.fn(RunContext(project=self._project(units)))
        self.assertEqual(res.status, "PASS")

    def test_copied_symbol_with_new_unique_id_blocks(self) -> None:
        from fai.checks.a_integrity import A102
        from fai.checks.base import RunContext
        from fai.eprj3.model import Component

        comps = [
            Component(side="sch", oid="a", designator="R1", attrs={"Unique ID": "UNIQUEA"}),
            Component(side="sch", oid="b", designator="R1", attrs={"Unique ID": "UNIQUEB"}),
        ]
        res = A102.fn(RunContext(project=self._project(comps)))
        self.assertEqual(res.status, "FAIL")
