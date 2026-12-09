"""canonical 文件的回归测试。

这份 `examples/canonical/mini.epcb` 是**能通过官方 `lceda-pro format validate`
（0 error / 0 warning）**的最小 PCB 文件，所以它同时是三件事的证据：

1. 我们「官方格式长什么样」的理解是对的（口径来自实测，不是猜的）；
2. 我们的解析器读得懂官方承认的合法文件；
3. 格式里的几个坑（记录终止符、扁平 path、数字 groupId）被测试钉住了。

CI 不装嘉立创 EDA，所以这里**不**调官方校验器——官方校验在本地手动跑：
    lceda-pro format validate --file examples/canonical/mini.epcb
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from fai.eprj3 import parse_file  # noqa: E402

import gen_canonical  # noqa: E402

CANON = REPO_ROOT / "examples" / "canonical" / "mini.epcb"
MIL_TO_MM = 0.0254


def bbox_mil(path: list) -> tuple[float, float]:
    """从一个单多边形的扁平 path 里取包围盒（起点 + L 指令的坐标全算进去）。"""
    xs, ys, i = [], [], 0
    while i < len(path):
        if isinstance(path[i], str):
            cmd = path[i]
            if cmd == "L":
                xs.append(float(path[i + 1]))
                ys.append(float(path[i + 2]))
                i += 3
            elif cmd in ("ARC", "CARC"):
                xs.append(float(path[i + 4]))
                ys.append(float(path[i + 5]))
                i += 6
            else:  # 未知指令，停下，别硬猜
                break
        else:  # 每个子路径的前两个数字是起点坐标
            xs.append(float(path[i]))
            ys.append(float(path[i + 1]))
            i += 2
    return max(xs) - min(xs), max(ys) - min(ys)


class CanonicalFileTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = CANON.read_bytes().decode("utf-8")  # 按字节读，避免任何换行转换
        cls.records, cls.findings = parse_file(CANON)

    def test_parser_reads_it_without_complaint(self):
        self.assertEqual(len(self.records), 4)
        self.assertEqual(self.findings, [])

    def test_record_order_matches_official_expectation(self):
        # 官方要求 DOCHEAD → CANVAS → 其他图元
        self.assertEqual([r.type for r in self.records], ["DOCHEAD", "CANVAS", "META", "POLY"])

    def test_poly_payload_shapes_are_what_official_schema_says(self):
        poly = self.records[-1].payload
        # 未分组写**数字** 0，不是字符串 "0"
        self.assertEqual(poly["groupId"], 0)
        self.assertIsInstance(poly["groupId"], int)
        # 11 = OUTLINE 层；未设 zIndex 写 -1
        self.assertEqual(poly["layerId"], 11)
        self.assertEqual(poly["zIndex"], -1)
        self.assertEqual(poly["polyType"], "BOARD_OUTLINE")
        # path 是扁平数组：[x, y, "L", x, y, ...]，不是坐标对数组
        self.assertIsInstance(poly["path"], list)
        self.assertEqual(poly["path"][:3], [0, 0, "L"])
        # 起点 2 个数 + 3 条 L 指令 × 3 个数 = 11
        self.assertEqual(len(poly["path"]), 11)

    def test_board_is_the_expected_size(self):
        poly = self.records[-1].payload
        w, h = bbox_mil(poly["path"])
        self.assertAlmostEqual(w * MIL_TO_MM, 50.0, delta=0.05)
        self.assertAlmostEqual(h * MIL_TO_MM, 30.0, delta=0.05)

    def test_committed_file_matches_generator(self):
        self.assertEqual(gen_canonical.build(), self.text,
                         "examples/canonical/mini.epcb 被手改过，跑 py -3 scripts/gen_canonical.py 重新生成")

    def test_missing_final_newline_is_tolerated(self):
        """记录终止符是 `|` + 换行，**最后一行也要**；官方校验器缺了会误报 DATA_NOT_JSON。

        我们的读端不依赖最后那个换行，也要能读——宽容读、严格写。
        """
        probe = REPO_ROOT / "_tmp_canonical_probe.epcb"
        probe.write_text(self.text.rstrip("\n"), encoding="utf-8", newline="")
        try:
            records, findings = parse_file(probe)
            self.assertEqual(len(records), 4)
            self.assertEqual(findings, [])
        finally:
            probe.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
