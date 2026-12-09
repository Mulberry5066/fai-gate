"""工程包（.epro2 / .epru）读入的测试。

真实场景来自 2026-12-09 嘉立创 EDA 4.1.126 导出的空板工程：
zip 内 `project2.json` + 一个 `<工程名>.epru`（78 KB、95 条记录）。
所以这里只要守住三件事：
  1. 能读，且不把「一个工程包」误当成「一个目录」；
  2. 读不了的老格式（.eprj2 / SQLite）必须明确失败，不返回半截数据；
  3. 记录流仍然是严格信封，坏字节流要报错。
"""

from __future__ import annotations

import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fai.eprj3.model import load_project  # noqa: E402
from fai.eprj3.reader import FormatError, read_bundle  # noqa: E402


def _rec(header: str, payload: str) -> str:
    return f"{header}||{payload}|\n"


UNIT_TEXT = "".join(
    [
        _rec('{"type":"DOCHEAD","doc_type":"SCH"}', '{"ticket":0}'),
        _rec('{"type":"COMPONENT","ticket":1,"id":"e1"}', '{"designator":"U1","name":"555"}'),
        _rec('{"type":"DOCHEAD","doc_type":"PCB"}', '{"ticket":0}'),
        _rec('{"type":"COMPONENT","ticket":1,"id":"e9"}', '{"designator":"U1","name":"555"}'),
        _rec('{"type":"META","ticket":2,"id":"m1"}', '{"board":"board1"}'),
    ]
)


def _make_bundle(tmp: Path, text: str = UNIT_TEXT, unit_name: str = "demo.epru") -> Path:
    p = tmp / "demo.epro2"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("project2.json", '{"title":"demo","editorVersion":"4.1.126"}')
        z.writestr(unit_name, text)
    return p


class TestBundle(unittest.TestCase):
    def test_epro2_reads_single_unit_as_one_project(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            bundle = _make_bundle(tmp)
            records, warns = read_bundle(bundle)
            self.assertEqual(warns, [])
            self.assertEqual(len(records), 5)
            # 出处标成「包名/单元名」，方便报告里指位置
            self.assertEqual(records[0].file, "demo.epro2/demo.epru")

            proj = load_project(bundle)
            self.assertEqual(proj.files, ["demo.epro2"])
            self.assertEqual(len(proj.records), 5)
            self.assertEqual(proj.record_counts["DOCHEAD"], 2)
            # DOCHEAD 继承到段内：PCB 段的 COMPONENT 应属于 pcb 侧
            types = [r.type for r in proj.records]
            self.assertIn("COMPONENT", types)
            self.assertEqual(proj.root, bundle.parent.resolve())

    def test_epru_single_unit_accepted(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            unit = tmp / "demo.epru"
            unit.write_text(UNIT_TEXT, encoding="utf-8")
            proj = load_project(unit)
            self.assertEqual(len(proj.records), 5)

    def test_sqlite_old_project_is_rejected_clearly(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            old = tmp / "old.eprj2"
            old.write_bytes(b"SQLite format 3\x00" + b"\x00" * 128)
            with self.assertRaises(FormatError) as ctx:
                read_bundle(old)
            msg = str(ctx.exception)
            self.assertIn("SQLite", msg)
            self.assertIn(".epro2", msg)

    def test_bundle_without_unit_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "empty.epro2"
            with zipfile.ZipFile(p, "w") as z:
                z.writestr("project2.json", "{}")
            with self.assertRaises(FormatError):
                read_bundle(p)

    def test_broken_record_stream_still_raises(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            p = _make_bundle(Path(d), text='{"type":"COMPONENT"}{"oops":1}\n')
            with self.assertRaises(FormatError):
                read_bundle(p)


if __name__ == "__main__":
    unittest.main(verbosity=2)
