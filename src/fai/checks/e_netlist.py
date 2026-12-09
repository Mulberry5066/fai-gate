"""FAI — 网表判据（N 组）。

这一组只在 `fai netlist` 模式下跑：它读的是**连接意图**，不是设计文件。
四条判据都对应「DRC 不会告诉你、但设计确实有问题」的那类事实：

  N101 单引脚网络   —— 一根线只连了一个引脚 = 这个引脚悬空
  N102 电源轨去掉耦 —— 电源网络上一个电容跨到 GND 都没有
  N103 悬空元件     —— 器件放上去了，一个引脚都没接
  N104 位号重复     —— 同一个位号出现两次，BOM/贴片必错

单引脚网络和电源轨去耦是启发式（存在故意的测试点 / 纯数字电源），
默认只出 WARN；`--strict` 才升级为不通过。
"""

from __future__ import annotations

import re

from .base import (
    SEVERITY_FATAL,
    SEVERITY_MAJOR,
    SEVERITY_MINOR,
    Check,
    Result,
    RunContext,
    take,
)
from ..netname import RAIL_WORDS

RAIL_RE = re.compile(
    r"(?i)(?:^|[/+\-_.])(?:\d+V\d*|\d+V\d+|\d+V\d+_\d+|" + "|".join(RAIL_WORDS) + r")(?:$|[/+\-_.])"
)


def is_rail(name: str) -> bool:
    if not name:
        return False
    if name.startswith("Net-("):
        return False
    return bool(RAIL_RE.search(name))


def _nl(ctx: RunContext):
    if ctx.netlist is None:
        raise RuntimeError("netlist 判据在没有网表的上下文里被调用了")
    return ctx.netlist


def _check_n101(ctx: RunContext) -> Result:
    nl = _nl(ctx)
    singles = nl.single_pin_nets()
    if not singles:
        return Result.ok(f"{len(nl.nets)} 条网络都有至少 2 个引脚")
    rows, omitted = take(
        [{"网络": n.name, "引脚": k} for n in singles for k, pins in n.nodes.items() for _ in pins],
        ctx.max_evidence,
    )
    detail = f"{len(singles)} 条网络只连了 1 个引脚：这些引脚没有接到任何别的器件"
    hint = "在原理图里检查这些网络：要么没画完，要么有元件没真正接上去"
    res = Result.warn(detail, rows, hint=hint)
    res.samples_omitted = omitted
    return res


def _check_n102(ctx: RunContext) -> Result:
    nl = _nl(ctx)
    caps = [c for c in nl.comps if c.ref.upper().startswith("C")]
    rails = [n for n in nl.nets if is_rail(n.name)]
    if not rails:
        return Result.ok("网表里没有识别到电源网络")
    if not caps:
        return Result.unknown("网表里一个电容都没有 —— 无法判断电源轨有没有去耦")

    gnd_names = {n.name for n in nl.nets if n.name.upper() in ("GND", "AGND", "DGND", "PGND", "0", "VSS")}
    bare: list[dict] = []
    for rail in rails:
        if rail.name in gnd_names:
            continue
        refs_on_rail = set(rail.nodes)
        has_cap = False
        for c in caps:
            if c.ref not in refs_on_rail:
                continue
            # 电容的另一端必须落在 GND 上，才算「去耦」而不是「隔直」
            for gname in gnd_names:
                if gname == rail.name:
                    continue
                gnet = next((n for n in nl.nets if n.name == gname), None)
                if gnet and c.ref in gnet.nodes:
                    has_cap = True
                    break
            if has_cap:
                break
        if not has_cap:
            bare.append({"电源轨": rail.name, "引脚数": rail.pin_count})

    if not bare:
        return Result.ok(f"{len(rails)} 条电源轨都能找到跨到 GND 的电容")
    rows, omitted = take(bare, ctx.max_evidence)
    detail = f"{len(bare)} 条电源轨上看不到跨到 GND 的电容"
    hint = "电源脚就近放 100nF 去耦电容；只有大电容或完全没有，回流路径会很长"
    res = Result.warn(detail, rows, hint=hint)
    res.samples_omitted = omitted
    return res


def _check_n103(ctx: RunContext) -> Result:
    nl = _nl(ctx)
    total = len(nl.comps_by_ref)
    if total == 0:
        return Result.unknown("网表里没有器件")
    dead = nl.unconnected_comps()
    if not dead:
        return Result.ok(f"{total} 个器件都至少接了一个引脚")
    rows, omitted = take([{"位号": r} for r in dead], ctx.max_evidence)
    if len(dead) == total:
        res = Result.bad(
            f"全部 {total} 个器件都没有接任何网络 —— 这不像设计，更像导错了网表",
            rows,
            hint="确认导出的是原理图网表，而不是空工程",
        )
        res.samples_omitted = omitted
        return res
    status = Result.warn(
        f"{len(dead)}/{total} 个器件一个引脚都没接",
        rows,
        hint="删除多余器件，或把它们真正接进电路",
    )
    status.samples_omitted = omitted
    if ctx.strict:
        status.status = "FAIL"
    return status


def _check_n104(ctx: RunContext) -> Result:
    nl = _nl(ctx)
    dups = nl.duplicated_refs()
    if not dups:
        return Result.ok(f"{len(nl.comps_by_ref)} 个位号没有重复")
    rows = [{"位号": r, "出现次数": n} for r, n in sorted(dups.items())]
    return Result.bad(
        f"{len(dups)} 个位号在网表里出现了不止一次",
        rows,
        hint="位号必须唯一，否则 BOM 合并、贴片坐标都会错位",
    )


N101 = Check(
    code="N101",
    title="单引脚网络",
    group="网表",
    judge="一条网络只连了一个引脚，等于该引脚悬空（除非它是有意的测试点）",
    source="KiCad 网表语义：net 的 node 列表即该网络的引脚清单",
    why_not_drc="DRC 校验铜皮间距与连接，不会判断「这个引脚本该连到别处」；连接意图只在网表里",
    fn=_check_n101,
    severity=SEVERITY_MAJOR,
    heuristic=True,
    needs="netlist",
)

N102 = Check(
    code="N102",
    title="电源轨缺少去耦",
    group="网表",
    judge="电源网络上应至少有一个电容跨接到 GND；纯数字电源或远端稳压除外",
    source="器件手册与通用高速设计实践：每电源脚就近 100nF",
    why_not_drc="DRC 只查连通性与间距，不查「电源脚附近有没有去耦」；去耦是设计意图",
    fn=_check_n102,
    severity=SEVERITY_MINOR,
    heuristic=True,
    needs="netlist",
)

N103 = Check(
    code="N103",
    title="悬空元件",
    group="网表",
    judge="器件在网表里没有任何引脚连接，说明它是孤立的",
    source="网表语义：comp 若不在任何 net 的 node 里，即未被接线",
    why_not_drc="DRC 不报未接线的器件；它看起来「合法」，实际不参与电路",
    fn=_check_n103,
    severity=SEVERITY_MAJOR,
    needs="netlist",
)

N104 = Check(
    code="N104",
    title="位号重复",
    group="网表",
    judge="同一位号在网表中出现多次，会导致 BOM 与贴片坐标错位",
    source="IPC-7351 / 通用 BOM 规范：位号唯一",
    why_not_drc="DRC 按坐标检查，不按位号；重复位号在版图上可能完全看不出来",
    fn=_check_n104,
    severity=SEVERITY_FATAL,
    needs="netlist",
)


__all__ = ["N101", "N102", "N103", "N104"]
