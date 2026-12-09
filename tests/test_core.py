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
