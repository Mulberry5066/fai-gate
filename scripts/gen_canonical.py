"""生成一个**能通过官方校验器**的最小 PCB 文件。

用途：证明 FAI 的解析口径和官方写出格式一致——这份文件不是凭空编的，
它能通过 `lceda-pro format validate`（0 error / 0 warning），
所以「我们读得懂官方格式」这件事有据可查。

跑法：
    py -3 scripts/gen_canonical.py          # 重写 examples/canonical/mini.epcb
    py -3 scripts/gen_canonical.py --check  # 只比对，不落盘（CI 用）

确定性：没有时间戳、没有随机数，同样的代码永远生成同样的字节。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TARGET = REPO_ROOT / "examples" / "canonical" / "mini.epcb"

# 板框 1969 × 1181 mil ≈ 50 × 30 mm（PCB 域 1 单位 = 1 mil）
WIDTH_MIL, HEIGHT_MIL = 1969, 1181


def _record(atom_type: str, payload: dict, oid=None) -> str:
    """一条记录：外壳（可带 id）+ `||` + 载荷 + 行终止符 `|`。

    终止符后面必须跟换行——**最后一行也要**，否则官方校验器会把载荷判成
    「不是合法 JSON」（错误信息有误导性，实测确认）。
    """
    head = {"type": atom_type}
    if oid is not None:
        head["id"] = oid
    return "%s||%s|" % (
        json.dumps(head, ensure_ascii=False, separators=(",", ":")),
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
    )


def build() -> str:
    """返回文件的完整文本（含末尾换行）。"""
    records = [
        # DOCHEAD 是文档头，不参与 id 校验
        _record(
            "DOCHEAD",
            {"docType": "PCB", "uuid": "fai-canon-pcb", "client": "fai 0.1", "title": "CANON"},
        ),
        # CANVAS 必填 11 个字段，缺一个官方校验器就报 SCHEMA_REQUIRED
        _record(
            "CANVAS",
            {
                "originX": 0,
                "originY": 0,
                "unit": "mm",
                "gridXSize": 1,
                "gridYSize": 1,
                "snapXSize": 1,
                "snapYSize": 1,
                "gridType": 0,
                "multiGridType": 0,
                "highlightValue": True,
                "layerBrightness": 1,
            },
            oid="canvas1",
        ),
        # META 的 board / parent 是必填项，空串表示不属于哪个板/父文档
        _record("META", {"board": "", "parent": "", "title": "CANON", "source": "fai", "zIndex": 0}, oid="meta1"),
        # POLY：layerId 11 = OUTLINE；groupId 未分组写数字 0；zIndex 未设置写 -1；
        # path 是**扁平数组**（起点 x,y 后跟 "L" x y 指令序列），不是坐标对数组
        _record(
            "POLY",
            {
                "groupId": 0,
                "layerId": 11,
                "locked": False,
                "zIndex": -1,
                "netName": "",
                "width": 10,
                "path": [0, 0, "L", WIDTH_MIL, 0, "L", WIDTH_MIL, HEIGHT_MIL, "L", 0, HEIGHT_MIL],
                "polyType": "BOARD_OUTLINE",
            },
            oid="e79b342e010515f9e",
        ),
    ]
    return "\n".join(records) + "\n"


def main(argv: list[str]) -> int:
    text = build()
    if "--check" in argv:
        current = TARGET.read_bytes().decode("utf-8") if TARGET.exists() else ""
        if current != text:
            print(f"{TARGET} 与生成结果不一致，跑 py -3 scripts/gen_canonical.py 重新生成")
            return 1
        print("canonical 文件与生成器一致")
        return 0
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    with TARGET.open("w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    print(f"已写入 {TARGET}（{len(text)} 字符）")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
