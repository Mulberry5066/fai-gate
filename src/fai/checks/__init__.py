"""FAI 判据注册表。

顺序即报告顺序：X（自证）-> A（完整性）-> B（一致性）-> C（电气）-> D（可制造）。
新增判据只需在对应分组模块里定义 Check 并加到这里。
"""

from __future__ import annotations

from typing import Any

from .a_integrity import A101, A102, A103, A104, A105
from .b_consistency import B201, B202
from .base import (
    FAIL,
    PASS,
    SEVERITY_FATAL,
    SEVERITY_MAJOR,
    SEVERITY_MINOR,
    STATUS_LABEL_ZH,
    STATUS_ORDER,
    UNKNOWN,
    WARN,
    Check,
    Result,
    RunContext,
    take,
)
from .c_electrical import C301, C302
from .d_manufacture import D301, D302, D303, D304
from .e_netlist import N101, N102, N103, N104
from .meta import X001

CHECKS: list[Check] = [
    X001, A101, A102, A103, A104, A105, B201, B202, C301, C302, D301, D302, D303, D304,  # 工程包输入
    N101, N102, N103, N104,                                       # 网表输入
]

CHECK_BY_CODE = {c.code: c for c in CHECKS}


def run_all(ctx: RunContext) -> list[dict[str, Any]]:
    """只跑「吃这种输入」的判据 —— 拿工程包去跑网表判据只会得到一堆假警告。"""
    return [c.run(ctx) for c in CHECKS if c.needs == ctx.kind]


__all__ = [
    "CHECKS",
    "CHECK_BY_CODE",
    "run_all",
    "Check",
    "Result",
    "RunContext",
    "take",
    "PASS",
    "FAIL",
    "WARN",
    "UNKNOWN",
    "STATUS_ORDER",
    "STATUS_LABEL_ZH",
    "SEVERITY_FATAL",
    "SEVERITY_MAJOR",
    "SEVERITY_MINOR",
]
