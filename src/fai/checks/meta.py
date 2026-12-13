"""X 组：元判据 —— 工具自己先自证。

一份报告如果连「我解析到了什么」都说不清，它的通过结论就不值钱。
X001 永远先跑，把解析覆盖率和未被使用的记录类型摊开给评审看。
"""

from __future__ import annotations

import re

from .base import SEVERITY_MAJOR, Check, Result, RunContext, take

GROUP = "X"

# EDA 给未命名网络自动起的编号，如 $41N1526
_AUTO_NET = re.compile(r"^\$\d*N\d+$")


def _parse_coverage(ctx: RunContext) -> Result:
    p = ctx.project
    if not p.files:
        return Result.bad("工程目录里没有找到 .eprj3 / .esch2 / .epcb2 文件")
    if not p.records:
        return Result.bad(f"找到 {len(p.files)} 个文件，但没有解析出任何记录（记录信封格式可能已变）")
    if not p.components and not p.all_net_names and p.outline is None:
        return Result.bad(
            f"解析到 {len(p.records)} 条记录，但没有识别出任何器件、网络或板框（空工程或字段名不匹配）",
            [{"文件": f} for f in p.files[: ctx.max_evidence]],
            "空工程不该被判为通过；请确认工程里确实有原理图/PCB 内容",
        )
    ev, omitted = take([{"文件": f} for f in p.files], ctx.max_evidence)
    detail = (
        f"解析 {len(p.files)} 个源文件，{len(p.records)} 条记录，"
        f"{len(p.components)} 个器件（原理图 {len(p.comps('sch'))} / PCB {len(p.comps('pcb'))}），"
        f"{len(p.all_net_names)} 个网名"
    )
    if p.has_pcb and p.pcb_net_names:
        empty = [n for n in p.pcb_net_names if n not in p.pad_net_components]
        if empty:
            auto = sum(1 for n in empty if _AUTO_NET.match(n))
            detail += (
                f"；工程卫生：{len(empty)} 个网名在 PCB 上没有焊盘"
                f"（其中 {auto} 个是 EDA 自动命名，如 {empty[0]}），多为改名/删铜后的残留，"
                "不影响连通性，可删"
            )
    unmapped = p.coverage.get("unmapped_record_types") or []
    res = Result.ok(detail, ev)
    res.samples_omitted = omitted
    if unmapped:
        res = Result.warn(
            detail + f"；{len(unmapped)} 种记录类型未被任何判据使用：" + "、".join(unmapped[:8]),
            ev,
            "这些类型里的信息目前不参与验收；如需覆盖，请提 issue 并附 `fai types` 输出",
        )
        res.samples_omitted = omitted
    return res


X001 = Check(
    code="X001",
    title="工程可解析性",
    group=GROUP,
    judge="至少解析出一个源文件与一条记录；未被判据使用的记录类型必须显式披露。",
    source="本工具自证：任何结论都只能建立在实际读到的数据上",
    why_not_drc="DRC 由 EDA 自己执行，不需要向用户披露读到了什么。",
    fn=_parse_coverage,
    severity=SEVERITY_MAJOR,
)
