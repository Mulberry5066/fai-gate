"""A 组：完整性 —— 该有的东西有没有。

这组判据的共同点：证据都在工程里，不需要外部数据，也不会误判。
凡是「解析不到数据」的情形，一律 UNKNOWN，不许猜。
"""

from __future__ import annotations

from collections import Counter

from .base import (
    SEVERITY_FATAL,
    SEVERITY_MAJOR,
    Check,
    Result,
    RunContext,
    take,
)

GROUP = "A"


def _missing_footprint(ctx: RunContext) -> Result:
    p = ctx.project
    sch = p.comps("sch")
    if not sch:
        return Result.unknown("工程里没有解析到原理图器件，无法判断封装是否齐全")
    missing = [c for c in sch if not c.footprint]
    if not missing:
        return Result.ok(f"{len(sch)} 个原理图器件都有封装")
    ev, omitted = take(
        [{"位号": c.designator or "（无位号）", "器件": c.name or "?", "位置": c.where} for c in missing],
        ctx.max_evidence,
    )
    res = Result.bad(
        f"{len(missing)}/{len(sch)} 个原理图器件没有指定封装",
        ev,
        "补齐封装后再转 PCB：无封装器件在转板时会被静默丢弃，普通 DRC 抓不到「少了一个器件」",
    )
    res.samples_omitted = omitted
    return res


def _designator(ctx: RunContext) -> Result:
    p = ctx.project
    if not p.components:
        return Result.unknown("没有解析到任何器件")
    problems: list[dict] = []
    total = 0
    for side, label in (("sch", "原理图"), ("pcb", "PCB")):
        comps = p.comps(side)
        total += len(comps)
        no_des = [c for c in comps if not c.designator]
        for c in no_des:
            problems.append({"板侧": label, "问题": "位号缺失", "位置": c.where, "器件": c.name or "?"})
        dup = {d: n for d, n in Counter(c.designator for c in comps if c.designator).items() if n > 1}
        for d, n in sorted(dup.items()):
            problems.append({"板侧": label, "问题": f"位号重复 ×{n}", "位号": d, "位置": "同侧多处"})
    if not problems:
        return Result.ok(f"{total} 个器件位号齐全且唯一")
    ev, omitted = take(problems, ctx.max_evidence)
    res = Result.bad(
        f"{len(problems)} 处位号问题（缺失或重复）",
        ev,
        "位号是生产、贴片、调试的唯一索引；缺失或重复会导致贴片错件、BOM 对不上",
    )
    res.samples_omitted = omitted
    return res


def _cross_side(ctx: RunContext) -> Result:
    p = ctx.project
    sch = {c.designator for c in p.comps("sch") if c.designator and not c.is_mechanical}
    pcb = {c.designator for c in p.comps("pcb") if c.designator and not c.is_mechanical}
    if not sch or not pcb:
        return Result.unknown(
            f"需要原理图与 PCB 两侧都有位号才能比对（原理图 {len(sch)} 个 / PCB {len(pcb)} 个）"
        )
    only_sch = sorted(sch - pcb)
    only_pcb = sorted(pcb - sch)
    if not only_sch and not only_pcb:
        return Result.ok(f"两侧 {len(sch)} 个位号一一对应（已排除安装孔/测试点等机械件）")
    ev: list[dict] = []
    for d in only_sch[: ctx.max_evidence]:
        ev.append({"位号": d, "情况": "只在原理图，PCB 上没有"})
    for d in only_pcb[: ctx.max_evidence]:
        ev.append({"位号": d, "情况": "只在 PCB，原理图上没有"})
    res = Result.bad(
        f"两侧位号不一致：{len(only_sch)} 个只在原理图，{len(only_pcb)} 个只在 PCB",
        ev[: ctx.max_evidence],
        "原理图是「应该画什么」，PCB 是「实际画了什么」；两者不一致说明改版漏同步",
    )
    res.samples_omitted = max(0, len(only_sch) + len(only_pcb) - len(ev))
    return res


A101 = Check(
    code="A101",
    title="器件封装缺失",
    group=GROUP,
    judge="原理图中的每个器件都必须指定封装；封装为空的器件在转 PCB 时会被丢弃。",
    source="嘉立创EDA 转 PCB 行为说明（无封装器件不生成封装）；IPC-2221 器件清单完整性要求",
    why_not_drc="DRC 只检查已放置的几何对象。被丢弃的器件在 PCB 上根本不存在，没有对象可查。",
    fn=_missing_footprint,
    severity=SEVERITY_FATAL,
)

A102 = Check(
    code="A102",
    title="位号缺失或重复",
    group=GROUP,
    judge="同一板层内每个器件必须有唯一位号；位号不得为空，也不得重复。",
    source="IPC-2221 / IPC-7351 位号（Reference Designator）唯一性要求；贴片厂 BOM 与坐标文件的索引前提",
    why_not_drc="DRC 没有「位号唯一性」这条规则，重复位号的器件在几何上完全合法。",
    fn=_designator,
    severity=SEVERITY_FATAL,
)

A103 = Check(
    code="A103",
    title="原理图与 PCB 位号不一致",
    group=GROUP,
    judge="排除安装孔、测试点等机械件后，原理图与 PCB 的位号集合应完全一致。",
    source="IPC-2221 设计-制造数据一致性；改版管理惯例（工程变更须双向同步）",
    why_not_drc="DRC 在单板内运行，看不到另一侧文档；两侧差异属于跨文档一致性问题。",
    fn=_cross_side,
    severity=SEVERITY_MAJOR,
)
