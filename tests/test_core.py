"""记录流 + 网名归一化 + 语义模型的单元测试。

运行：
    python -m unittest discover -s tests -t .
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fai.eprj3.model import load_project  # noqa: E402
from fai.eprj3.reader import FormatError, parse_records  # noqa: E402
from fai.netname import alias_key, digit_key, is_comparable  # noqa: E402

CASES = ROOT / "cases"


class TestReader(unittest.TestCase):
    def test_two_records(self):
        text = '{"type":"COMPONENT","ticket":1,"id":"e1"}||{"designator":"U1"}|\n' \
               '{"type":"NET","ticket":2,"id":"GND"}||{}|'
        recs = parse_records(text)
        self.assertEqual(len(recs), 2)
        self.assertEqual(recs[0].type, "COMPONENT")
        self.assertEqual(recs[0].oid, "e1")
        self.assertEqual(recs[0].payload["designator"], "U1")
        self.assertEqual(recs[1].ticket, 2)

    def test_dochead_sets_doc_type(self):
        text = '{"type":"DOCHEAD"}||{"docType":"PCB"}|' \
               '{"type":"NET","id":"GND"}||{}|'
        recs = parse_records(text)
        self.assertEqual(recs[1].doc_type, "PCB")

    def test_missing_double_pipe_raises(self):
        with self.assertRaises(FormatError):
            parse_records('{"type":"NET"} {"id":"GND"}')

    def test_trailing_newlines_and_no_terminator(self):
        recs = parse_records('\n\n{"type":"NET","id":"A"}||{}\n\n{"type":"NET","id":"B"}||{}')
        self.assertEqual([r.oid for r in recs], ["A", "B"])


class TestNetName(unittest.TestCase):
    def test_same_rail_aliases(self):
        keys = {alias_key(n) for n in ("VCC_3V3", "VCC3V3", "+3V3", "3.3V", "3V3")}
        self.assertEqual(len(keys), 1, keys)
        self.assertEqual(next(iter(keys))[0], "33")

    def test_different_rails_differ(self):
        self.assertNotEqual(alias_key("VCC5V"), alias_key("VCC_3V3"))
        self.assertEqual(digit_key("VCC5V"), "5")

    def test_ground_not_comparable(self):
        self.assertFalse(is_comparable("GND"))
        self.assertTrue(is_comparable("VCC_3V3"))
        self.assertFalse(is_comparable("UART_TX"))
        # 非数字名一律不比较：GND 子串出现在普通信号名里也不会被误判（如 GND_AUDIO、AGND、PGND）
        for name in ("GND_AUDIO", "AGND", "PGND", "SIGNAL_GND_REF"):
            self.assertFalse(is_comparable(name), name)

    def test_no_false_merge_across_voltages(self):
        """真阴性对照：不同电压的电源网不能被合并，否则 B201 会天天误报。"""
        self.assertNotEqual(alias_key("3V3"), alias_key("3V6"))
        self.assertNotEqual(alias_key("5V"), alias_key("12V"))
        # 同名但带后缀的局部网，不应当被当成同一电源网
        self.assertNotEqual(alias_key("3V3"), alias_key("3V3_ADC"))

    def test_digit_ground_is_compared(self):
        """带数字的地网会进比较：GND1 / GND2 数字不同→不同组，不会互相误报。"""
        self.assertTrue(is_comparable("GND2"))
        self.assertNotEqual(alias_key("GND1"), alias_key("GND2"))
        self.assertEqual(digit_key("GND12"), "12")

    def test_differential_pair_not_merged(self):
        """真阴性对照：差分对 HDMI0_EARC+ / HDMI0_EARC- 是两个网，不能报同义误拆。
        实测泰山派 4M 工程里 8 组 B201 告警全是这类差分对，属于误报。"""
        self.assertNotEqual(alias_key("HDMI0_EARC+"), alias_key("HDMI0_EARC-"))
        self.assertNotEqual(alias_key("MIPI_LED+_0"), alias_key("MIPI_LED-_0"))
        self.assertEqual(alias_key("VCC_3V3"), alias_key("VCC3V3"))


class TestModel(unittest.TestCase):
    def test_case01_counts(self):
        p = load_project(CASES / "01_clean_555")
        self.assertEqual(len(p.comps("sch")), 3)
        self.assertEqual(len(p.comps("pcb")), 4)   # U1 R1 C1 + 安装孔 H1
        self.assertIn("VCC_3V3", p.all_net_names)
        self.assertIsNotNone(p.outline)
        self.assertGreater(len(p.records), 10)

    def test_mechanical_classification(self):
        p = load_project(CASES / "01_clean_555")
        holes = [c for c in p.comps("pcb") if c.is_mechanical]
        self.assertEqual([c.designator for c in holes], ["H1"])

    def test_component_fields(self):
        p = load_project(CASES / "01_clean_555")
        u1 = next(c for c in p.comps("sch") if c.designator == "U1")
        self.assertEqual(u1.footprint, "SOIC-8")
        self.assertEqual(u1.name, "NE555")
        self.assertEqual(u1.keys.get("footprint"), "footprint")

    def test_missing_project_raises(self):
        with self.assertRaises(FileNotFoundError):
            load_project(CASES / "does_not_exist_zzz")


if __name__ == "__main__":
    unittest.main()
