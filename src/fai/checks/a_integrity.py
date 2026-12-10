"""A 组：完整性 —— 该有的东西有没有。

这组判据的共同点：证据都在工程里，不需要外部数据，也不会误判。
凡是「解析不到数据」的情形，一律 UNKNOWN，不许猜。
"""

from __future__ import annotations

import re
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


_REFDES_RE = re.compile(r"^[A-Za-z]{1,4}\d{1,4}$")
_HEX_ID_RE = re.compile(r"^[0-9a-f]{32}$")


def _nice_name(c) -> str:
    """器件名：v4 常把器件名写成 32 位 device uuid，评审看这种东西没有意义。"""
    n = (c.name or "").strip()
    if not n or _HEX_ID_RE.match(n.lower()):
        return "（未填型号）"
    return n


_GENERIC_PART_IDS = frozenset({"pid8a0e77bacb214e"})
"""v4 内置的通用符号件（电源/地/网络标签）。实测两块真实板都出现：
51 单片机板 35 个（带 Symbol/Global Net Name），泰山派 4M 896 个（属性未同步，全靠 partId 认）。
它们不是 BOM 器件。"""


def _is_power_symbol(c) -> bool:
    """电源口 / 网络标签：v4 用 ATTR 的 `Global Net Name` 标注。

    它们挂在原理图上，是「网名载体」不是器件，天然没有位号、没有封装，
    也不进 BOM。真实工程包里这类对象占原理图 COMPONENT 的一半以上。
    """
    if str(getattr(c, "part_id", "") or "") in _GENERIC_PART_IDS:
        return True
    return bool(str((c.attrs or {}).get("Global Net Name") or "").strip())


def _bom_components(project) -> list:
    return [c for c in project.components if not _is_power_symbol(c)]


def _missing_footprint(ctx: RunContext) -> Result:
    p = ctx.project
    comps = _bom_components(p)
    if not comps:
        return Result.unknown("没有解析到器件（只找到电源口/网络标签），无法判断封装")
    # v4 的封装归属在 PCB 侧：器件实例通过 Device → (Device docs) 的 Footprint 引用落地，
    # 原理图实例本身普遍不带 Footprint（真实工程 66 个原理图器件全部为空）。
    # 所以有 PCB 侧器件时只判 PCB 侧；纯原理图工程才退回判原理图侧。
    pcb = [c for c in comps if c.side == "pcb"]
    sch = [c for c in comps if c.side == "sch"]
    pcb_cov = sum(1 for c in pcb if c.footprint) / len(pcb) if pcb else 0.0
    sch_cov = sum(1 for c in sch if c.footprint) / len(sch) if sch else 0.0
    # 封装归属侧 = 覆盖率更高的一侧（v4 通常在 PCB 侧，老格式/合成夹具写在原理图侧）。
    # 覆盖率一并写进结论，判据不靠猜。
    if pcb and pcb_cov >= sch_cov:
        pool, where, cov = pcb, "PCB 侧", pcb_cov
    else:
        pool, where, cov = sch, "原理图侧", sch_cov
    missing = [c for c in pool if not c.footprint]
    if not missing:
        return Result.ok(f"{len(pool)} 个{where}器件都有封装")
    # v4 实测（泰山派官方板 1497 个 PCB 器件）：绝大多数器件带 Footprint 属性，
    # 少数器件（如从器件库直接放的连接器）文件里不写这条属性，封装由器件库在
    # 打开时解析「接上」——这种读不到 ≠ 真缺，只能判待复核。
    # 反之，若整个工程一个封装文档都没有，就是封装数据压根没进工程，判不通过。
    has_fp_docs = any(
        r.type == "DOCHEAD" and isinstance(r.payload, dict) and r.payload.get("docType") == "FOOTPRINT"
        for r in p.records
    )
    dangling = [c for c in missing if "Footprint" in (c.attrs or {})]
    silent = [c for c in missing if c not in dangling]
    ev, omitted = take(
        [{"位号": c.designator or "（无位号）", "器件": _nice_name(c), "位置": c.where} for c in missing],
        ctx.max_evidence,
    )
    cov_note = f"该侧封装引用覆盖率 {cov:.0%}"
    if has_fp_docs and not dangling:
        res = Result.unknown(
            f"{len(silent)}/{len(pool)} 个{where}器件没有封装引用（{cov_note}；工程里有封装文档，属器件库继承）",
            ev,
        )
        res.detail += (
            "这些器件在文件里没有 Footprint 属性，但工程内存在封装文档：v4 会把从器件库放的器件按库内封装"
            "在打开时接上，FAI 读不到就报待复核，不判死。要让它可验：在 EDA 里对该器件执行"
            "「更新封装/替换封装」再另存一次。"
        )
        res.samples_omitted = omitted
        return res
    res = Result.bad(
        f"{len(missing)}/{len(pool)} 个{where}器件没有指定封装（{cov_note}）",
        ev,
        f"补齐封装后再出生产文件：无封装器件在转板/出 Gerber 时会被静默丢弃，普通 DRC 抓不到「少了一个器件」（判定范围：{where}）",
    )
    res.samples_omitted = omitted
    return res


def _designator(ctx: RunContext) -> Result:
    p = ctx.project
    comps = _bom_components(p)
    if not comps:
        return Result.unknown("没有解析到任何器件")
    problems: list[dict] = []
    warns: list[dict] = []
    total = 0
    for side, label in (("sch", "原理图"), ("pcb", "PCB")):
        side_comps = [c for c in comps if c.side == side]
        total += len(side_comps)
        for c in side_comps:
            d = (c.designator or "").strip()
            if not d:
                problems.append({"板侧": label, "问题": "位号缺失", "位置": c.where, "器件": _nice_name(c)})
            elif not _REFDES_RE.match(d):
                warns.append(
                    {
                        "板侧": label,
                        "问题": "位号不是标准位号",
                        "位号": d,
                        "位置": c.where,
                    }
                )
        valid = [c.designator.strip() for c in side_comps if c.designator and _REFDES_RE.match(c.designator.strip())]
        # 同名位号要先分辨「多单元符号」和「复制件」：v4 给同一颗物理器件切出的
        # 多个符号单元共用同一个 Unique ID（泰山派 RK3588 拆成 26 个单元，Unique ID
        # 都是 UNIQUEU139）；复制出来的错件 Unique ID 各不相同。2026-12-10 实测：
        # 不看 Unique ID 会把官方板判成「位号重复 26 次」。
        by_des: dict[str, list] = {}
        for c in side_comps:
            d = (c.designator or "").strip()
            if d and _REFDES_RE.match(d):
                by_des.setdefault(d, []).append(c)
        for d, group in sorted(by_des.items()):
            if len(group) < 2:
                continue
            uids = {(c.attrs or {}).get("Unique ID") or "" for c in group}
            unit_ids = {u for u in uids if u}
            if len(unit_ids) <= 1 and unit_ids:
                continue  # 多单元符号：同一 Unique ID 的多件，合法
            problems.append({"板侧": label, "问题": f"位号重复 ×{len(group)}", "位号": d, "位置": "同侧多处"})
    if problems:
        rows = problems + warns
        ev, omitted = take(rows, ctx.max_evidence)
        extra = f"，另有 {len(warns)} 个器件位号不是标准格式" if warns else ""
        res = Result.bad(
            f"{len(problems)} 处位号问题（缺失或重复）{extra}",
            ev,
            "位号是生产、贴片、调试的唯一索引；缺失或重复会导致贴片错件、BOM 对不上",
        )
        res.samples_omitted = omitted
        return res
    if warns:
        ev, omitted = take(warns, ctx.max_evidence)
        res = Result.warn(
            f"{len(warns)} 个器件的位号不是标准格式（如被值覆盖），未计入阻断",
            ev,
            "位号字段不是 `字母+数字` 时，多数是「器件值被写进了位号」；"
            "它不影响几何，但会让 BOM/坐标文件对不上，建议核对后再出生产文件",
        )
        res.samples_omitted = omitted
        return res
    return Result.ok(f"{total} 个器件位号齐全且唯一")


def _cross_side(ctx: RunContext) -> Result:
    p = ctx.project

    def _valid(side: str) -> set[str]:
        return {
            c.designator.strip()
            for c in p.comps(side)
            if c.designator and _REFDES_RE.match(c.designator.strip()) and not c.is_mechanical
        }

    sch, pcb = _valid("sch"), _valid("pcb")
    if len(sch) < 3 or len(pcb) < 3:
        return Result.unknown(
            f"两侧可用的标准位号太少，无法可靠比对（原理图 {len(sch)} 个 / PCB {len(pcb)} 个）；"
            "位号缺失或格式异常时，位号比对没有意义"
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
    # 单侧缺失（原理图侧一个都不多）是「改版只动了 PCB」的典型特征：
    # 双向漂移说明两侧各改各的，单侧漂移更像 PCB 上直接加了件。
    one_way = "" if only_sch else "；原理图里没有多出的位号，不是双向漂移，更像改版只动了 PCB、或保存的工程包不完整"
    res = Result.bad(
        f"两侧位号不一致：{len(only_sch)} 个只在原理图，{len(only_pcb)} 个只在 PCB{one_way}",
        ev[: ctx.max_evidence],
        "原理图是「应该画什么」，PCB 是「实际画了什么」；两者不一致说明改版漏同步",
    )
    res.samples_omitted = max(0, len(only_sch) + len(only_pcb) - len(ev))
    return res


A101 = Check(
    code="A101",
    title="器件封装缺失",
    group=GROUP,
    judge="BOM 器件必须能落到封装：有 PCB 侧器件时判 PCB 侧封装，纯原理图工程判原理图侧；电源口/网络标签不参与。",
    source="嘉立创EDA V4 数据语义（封装为 PCB 侧 Device→Footprint 引用，原理图实例普遍不带）；IPC-2221 器件清单完整性要求",
    why_not_drc="DRC 只检查已放置的几何对象。被丢弃的器件在 PCB 上根本不存在，没有对象可查。",
    fn=_missing_footprint,
    severity=SEVERITY_FATAL,
)

A102 = Check(
    code="A102",
    title="位号缺失或重复",
    group=GROUP,
    judge="同一板层内每个 BOM 器件必须有唯一位号且不重复；电源口/网络标签不参与；位号不是「字母+数字」时只告警不阻断。",
    source="IPC-2221 / IPC-7351 位号（Reference Designator）唯一性要求；贴片厂 BOM 与坐标文件的索引前提",
    why_not_drc="DRC 没有「位号唯一性」这条规则，重复位号的器件在几何上完全合法。",
    fn=_designator,
    severity=SEVERITY_FATAL,
)

A103 = Check(
    code="A103",
    title="原理图与 PCB 位号不一致",
    group=GROUP,
    judge="排除机械件、只取标准格式位号后，两侧位号集合应完全一致；可用位号过少时判 UNKNOWN 而不是硬比。",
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


_OPAQUE_FOOTPRINT = re.compile(r"^[0-9A-F]{8,}$")


def _footprint_family(footprint: str | None) -> str | None:
    f = (footprint or "").strip().upper()
    if not f:
        return None
    if _OPAQUE_FOOTPRINT.match(f):
        # v4 工程包里封装常常只是内部 id（如 db6739e844fb56cb），
        # 拿首字母猜族会把它误判成 D 类，这里直接放弃判断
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


def _has_part_number(c) -> bool:
    pid = str(getattr(c, "part_id", "") or "").strip()
    return bool(pid) and pid not in _GENERIC_PART_IDS


def _placeholder_value(ctx: RunContext) -> Result:
    sch = [c for c in _bom_components(ctx.project) if c.side == "sch" and not c.is_mechanical]
    if not sch:
        return Result.unknown("工程里没有解析到原理图器件，无法检查器件值")
    # 立创工程里器件常只带商城料号（partId 如 CL10A226MQ8NRNC.1），值由料号决定，
    # 这种不算「没有值」——采购按料号下单，不存在「按封装猜料」。
    bad = [
        c
        for c in sch
        if (c.value or "").strip().upper() in _PLACEHOLDER_VALUES
        and not _has_part_number(c)
    ]
    if not bad:
        return Result.ok(f"{len(sch)} 个原理图器件都有非空器件值")
    ev, omitted = take(
        [{"位号": c.designator or "（无位号）", "器件": _nice_name(c), "值": c.value or "", "位置": c.where} for c in bad],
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
