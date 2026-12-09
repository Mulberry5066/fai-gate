"""D 组：可制造 · 可测试 —— 画得对不对之外，能不能真的做出来、装上去、调得动。

本组判据多数依赖几何坐标，字段解析失败的场合一律 UNKNOWN。
"""

from __future__ import annotations

import re

from .base import SEVERITY_FATAL, SEVERITY_MAJOR, SEVERITY_MINOR, Check, Result, RunContext, take

GROUP = "D"

_HOLE_RE = re.compile(r"^(M?H)\d", re.IGNORECASE)


def _mounting_holes(ctx: RunContext) -> Result:
    p = ctx.project
    if not p.has_pcb:
        return Result.unknown("工程里没有 PCB，无法检查安装孔")
    pcb = p.comps("pcb")
    if not pcb:
        return Result.unknown("PCB 侧没有解析到器件，无法判断是否放了安装孔")
    holes = []
    for c in pcb:
        d = (c.designator or "").upper()
        blob = f"{c.name or ''} {c.footprint or ''}".upper()
        if _HOLE_RE.match(d) or "HOLE" in blob or "MOUNTING" in blob:
            holes.append(c)
    if holes:
        return Result.ok(
            f"发现 {len(holes)} 个安装孔：" + "、".join((h.designator or h.name or "?") for h in holes[:8])
        )
    return Result.warn(
        "PCB 上没发现安装孔（位号 H*/MH* 或名称含 MountingHole）",
        hint="如果板子要用螺丝固定，补 M2/M3 安装孔；纯焊线小板可忽略本条",
    )


def _board_outline(ctx: RunContext) -> Result:
    p = ctx.project
    if not p.has_pcb:
        return Result.unknown("工程里没有 PCB，无法检查板框")
    if p.outline is not None:
        return Result.ok(f"板框已解析，共 {len(p.outline)} 个顶点")
    candidates = [r for r in p.records if any(w in r.type.upper() for w in ("BOARD", "OUTLINE", "EDGE"))]
    if not candidates:
        return Result.bad(
            "PCB 里没有任何板框/轮廓记录",
            hint="先画板框再导出生产文件，否则板厂无法确定外形",
        )
    return Result.unknown(
        f"找到 {len(candidates)} 条疑似板框记录，但没能解析出顶点（类型："
        + "、".join(sorted({r.type for r in candidates})[:5])
        + "）；可用 `fai types` 检查字段名"
    )


def _point_in_poly(x: float, y: float, poly: list[tuple[float, float]]) -> bool:
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            xt = (x2 - x1) * (y - y1) / (y2 - y1) + x1
            if x < xt:
                inside = not inside
    return inside


def _outside_outline(ctx: RunContext) -> Result:
    p = ctx.project
    if p.outline is None:
        return Result.unknown("没有可用的板框，无法判断器件是否在板框内")
    placed = [c for c in p.comps("pcb") if c.x is not None and c.y is not None and c.designator]
    if not placed:
        return Result.unknown("PCB 侧没有解析到器件坐标")
    outside = [c for c in placed if not _point_in_poly(c.x, c.y, p.outline)]
    rate = 1 - len(outside) / len(placed)
    flipped = [(x, -y) for x, y in p.outline]
    outside_flipped = [c for c in placed if not _point_in_poly(c.x, c.y, flipped)]
    rate_flipped = 1 - len(outside_flipped) / len(placed)
    if rate < 0.5 and rate_flipped > rate:
        outside, rate = outside_flipped, rate_flipped
    if rate < 0.5:
        return Result.unknown(
            f"板框与器件坐标对不上（只有 {rate:.0%} 的器件落在板框内，换 y 方向也只有 "
            f"{rate_flipped:.0%}）；先确认解析出的板框与坐标是不是同一量纲/原点，再判这条"
        )
    if not outside:
        return Result.ok(f"{len(placed)} 个已定位器件都在板框内")
    ev, omitted = take(
        [{"位号": c.designator, "x": c.x, "y": c.y, "位置": c.where} for c in outside], ctx.max_evidence
    )
    res = Result.bad(
        f"{len(outside)}/{len(placed)} 个器件落在板框之外",
        ev,
        "这些器件会被板厂直接裁掉；先挪回板框内再出 Gerber",
    )
    res.samples_omitted = omitted
    return res


D301 = Check(
    code="D301",
    title="缺失安装孔",
    group=GROUP,
    judge="需要螺接固定的板子应至少有一个安装孔（位号 H*/MH* 或名称含 MountingHole）。",
    source="装配工艺常识；嘉立创 SMT/结构件装配要求",
    why_not_drc="DRC 不判断结构意图：没有安装孔的板子在电气与几何上都合法。",
    fn=_mounting_holes,
    severity=SEVERITY_MINOR,
    heuristic=True,
)

D302 = Check(
    code="D302",
    title="板框缺失或无法识别",
    group=GROUP,
    judge="PCB 必须存在闭合板框轮廓记录，否则无法确定外形与拼板。",
    source="板厂生产文件要求（外形层必需）；IPC-2222 板外形定义",
    why_not_drc="DRC 可以「无板框也跑」；缺外形不会产生规则违例，只会在下单时出问题。",
    fn=_board_outline,
    severity=SEVERITY_FATAL,
)

D303 = Check(
    code="D303",
    title="器件落在板框外",
    group=GROUP,
    judge="所有已定位器件中心的坐标必须落在板框多边形内部。",
    source="IPC-2222 元件布局须在板内；板厂外形裁切会直接切掉板外器件",
    why_not_drc="DRC 的 board-outline clearance 只查焊盘到边线的距离，器件错位到轮廓外可能因坐标体系差异而不报。",
    fn=_outside_outline,
    severity=SEVERITY_FATAL,
)


def _overlap(ctx: RunContext) -> Result:
    p = ctx.project
    if not p.has_pcb:
        return Result.unknown("工程里没有 PCB，无法检查器件重叠")
    pcb = [c for c in p.comps("pcb") if c.x is not None and c.y is not None and not c.is_mechanical]
    if len(pcb) < 2:
        return Result.unknown("PCB 侧已定位器件不足两个，无法判断重叠")
    pairs: list[dict] = []
    for i, a in enumerate(pcb):
        for b in pcb[i + 1:]:
            if (a.layer or "") != (b.layer or ""):
                continue
            if abs(a.x - b.x) <= 0.2 and abs(a.y - b.y) <= 0.2:
                pairs.append(
                    {
                        "位号": f"{a.designator or '?'} / {b.designator or '?'}",
                        "层": a.layer or "?",
                        "坐标": f"({a.x:.2f},{a.y:.2f}) vs ({b.x:.2f},{b.y:.2f})",
                    }
                )
    if not pairs:
        return Result.ok(f"{len(pcb)} 个已定位器件没有坐标重叠")
    ev, omitted = take(pairs, ctx.max_evidence)
    res = Result.warn(
        f"{len(pairs)} 对器件坐标几乎重合（同位同层，间距 ≤0.2mm）",
        ev,
        "多半是复制粘贴没改坐标：两个器件贴在同一个位置，贴片机会把它们叠在一起",
    )
    res.samples_omitted = omitted
    return res


D304 = Check(
    code="D304",
    title="器件坐标重叠",
    group=GROUP,
    judge="同一层上两个器件的中心坐标不得重合或近重合（间距 ≤0.2mm 视为重叠）。",
    source="元件布局常识；贴片机按坐标贴装，同位元件必然叠件",
    why_not_drc="DRC 的 clearance 以焊盘为单位，两个器件若焊盘未交叠可能不报；坐标重合属于布局逻辑问题。",
    fn=_overlap,
    severity=SEVERITY_MAJOR,
    heuristic=True,
)
