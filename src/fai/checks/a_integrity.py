"""A 组：完整性 —— 该有的东西有没有。

这组判据的共同点：证据都在工程里，不需要外部数据，也不会误判。
凡是「解析不到数据」的情形，一律 UNKNOWN，不许猜。
"""

from __future__ import annotations

from collections import Counter

from .base import (
    SEVERITY_FATAL,
    SEVERITY_MAJOR,
    SEVERITY_MINOR,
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


# --- 无源件族对照 -------------------------------------------------------
# 只判 R/C/L/D 四种无源件：它们的封装名和位号前缀几乎一一对应，
# 误报率极低。U/Q/J/Y 这类器件封装名五花八门（SOIC/QFN/排针），
# 拿名字对不上号没有意义，宁可不判。
_PASSIVE_FAMILY = ("R", "C", "L", "D")


def _ref_family(c) -> str | None:
    d = (c.designator or "").upper()
    if len(d) < 2 or not d[1].isdigit():
        return None
    return d[0] if d[0] in _PASSIVE_FAMILY else None


def _footprint_family(footprint: str | None) -> str | None:
    f = (footprint or "").strip().upper()
    if not f:
        return None
    head = f.split("_")[0]
    for fam in ("LED", "D", "R", "C", "L"):
        if head.startswith(fam):
            return "D" if fam == "LED" else fam
    return None


def _footprint_family_mismatch(ctx: RunContext) -> Result:
    p = ctx.project
    comps = [c for c in p.comps("sch") + p.comps("pcb") if not c.is_mechanical and c.footprint]
    if not comps:
        return Result.unknown("没有可核对「位号-封装」关系的器件")
    problems: list[dict] = []
    for c in comps:
        ref_fam = _ref_family(c)
        fp_fam = _footprint_family(c.footprint)
        if ref_fam and fp_fam and ref_fam != fp_fam:
            problems.append(
                {"位号": c.designator, "封装": c.footprint, "判定": f"{ref_fam} 类位号配了 {fp_fam} 类封装", "位置": c.where}
            )
    if not problems:
        return Result.ok(f"{len(comps)} 个器件的位号前缀与封装族一致")
    ev, omitted = take(problems, ctx.max_evidence)
    res = Result.warn(
        f"{len(problems)} 个器件的位号前缀与封装族不一致",
        ev,
        "先确认是位号起错还是封装选错：R 配 C 封装最可能是手滑复制，转板后贴片会用错料",
    )
    res.samples_omitted = omitted
    return res


_PLACEHOLDER_VALUES = {"", "?", "??", "TBD", "TBD?", "TBC", "待定", "未知", "N/A", "NA", "NONE"}


def _placeholder_value(ctx: RunContext) -> Result:
    sch = [c for c in ctx.project.comps("sch") if not c.is_mechanical]
    if not sch:
        return Result.unknown("工程里没有解析到原理图器件，无法检查器件值")
    bad = [c for c in sch if (c.value or "").strip().upper() in _PLACEHOLDER_VALUES]
    if not bad:
        return Result.ok(f"{len(sch)} 个原理图器件都有非空器件值")
    ev, omitted = take(
        [{"位号": c.designator or "（无位号）", "器件": c.name or "?", "值": c.value or "", "位置": c.where} for c in bad],
        ctx.max_evidence,
    )
    res = Result.warn(
        f"{len(bad)}/{len(sch)} 个原理图器件没有有效值（空或占位符）",
        ev,
        "BOM 与贴片都依赖器件值：值是空的，采购只能按封装猜料",
    )
    res.samples_omitted = omitted
    return res


A104 = Check(
    code="A104",
    title="位号前缀与封装族不匹配",
    group=GROUP,
    judge="无源件（R/C/L/D）的位号前缀应与其封装族一致：R 位号配 R 类封装，C 配 C，L 配 L，D 配 D/LED。",
    source="贴片/BOM 常规：位号前缀与封装族对应关系由器件族定义",
    why_not_drc="DRC 按封装名找焊盘，只校验几何；它不知道 R1 该配哪种封装，也不会把「位号语义」当规则。",
    fn=_footprint_family_mismatch,
    severity=SEVERITY_MINOR,
    heuristic=True,
)

A105 = Check(
    code="A105",
    title="器件值是空值或占位符",
    group=GROUP,
    judge="原理图器件的值不能为空，也不能是 ? / TBD / 待定 这类占位符。",
    source="BOM 完整性惯例；采购与首件确认要求器件值明确",
    why_not_drc="DRC 不读器件值：值有没有、是不是占位符，与几何/连接完全无关。",
    fn=_placeholder_value,
    severity=SEVERITY_MINOR,
    heuristic=True,
)
