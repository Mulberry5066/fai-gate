"""C 组：电气合理性 —— 电路能不能按需求工作。

本组必须是「需求 -> 证据」的单向核验：只检查需求里声明过的东西，
需求没声明的一律不判（而不是默认它应该有）。
这是 FAI 与「一堆固定规则」的区别：同一条判据，换个需求就换个结论。
"""

from __future__ import annotations

import re

from .base import SEVERITY_FATAL, SEVERITY_MAJOR, Check, Result, RunContext, take
from ..netname import alias_key

GROUP = "C"


def _declared_voltage(net_name: str) -> float | None:
    """从网名里读「这个网自称几伏」：3V3 -> 3.3，5V -> 5.0。读不出就返回 None。"""
    n = net_name.replace("_", " ").replace("-", " ")
    m = re.search(r"(\d+)V(\d)", n, re.IGNORECASE)
    if m:
        return float(f"{m.group(1)}.{m.group(2)}")
    m = re.search(r"(\d+(?:\.\d+)?)V", n, re.IGNORECASE)
    if m:
        return float(m.group(1))
    return None



_RAIL_TOKEN = re.compile(r"(VCC|VDD|VBUS|VSYS|VIN|VOUT|PWR|BAT|VDDA|VCCIO)")
_NOT_RAIL = re.compile(r"(PWREN|_EN$|EN_H|_PG|DET|FAULT|GOOD|SENSE|FB|_RST|RESET)")


def _rail_net_rank(name: str) -> int:
    """网名像不像一根「供电轨」而不是控制信号：用于在多个候选里挑代表。"""
    up = name.upper()
    score = 0
    if _RAIL_TOKEN.search(up):
        score += 2
    if re.match(r"^(VCC|VDD|VBUS|VSYS|3V3|5V|12V|1V8|1V2)", up):
        score += 1
    if _NOT_RAIL.search(up):
        score -= 3
    return score


def _rail_matches(rail: dict, names: list[str]) -> list[str]:
    """一条需求电源轨在设计里对应哪些网：先认网名归一化，再认「网名自称的电压」。"""
    rv = rail.get("voltage")
    rk = alias_key(rail["name"])
    hits: list[str] = []
    for n in names:
        if alias_key(n) == rk:
            hits.append(n)
            continue
        if rv is not None:
            declared = _declared_voltage(n)
            if declared is not None and abs(declared - float(rv)) <= 0.05:
                hits.append(n)
    hits.sort(key=_rail_net_rank, reverse=True)
    return hits


def _rails_present(ctx: RunContext) -> Result:
    req = ctx.req
    p = ctx.project
    if req is None:
        return Result.unknown("未提供需求文件（--req），无法核对设计是否覆盖需求")
    rails = req.power_rails
    if not rails:
        return Result.ok("需求未声明电源轨，本项不适用")
    names = p.all_net_names
    if not names:
        return Result.unknown("设计里没有解析到任何网络名，无法核对电源轨")
    missing: list[dict] = []
    hit: list[str] = []
    for rail in rails:
        matches = _rail_matches(rail, names)
        if matches:
            hit.append(f"{rail['name']}→{matches[0]}")
        else:
            missing.append({"需求电源轨": rail["name"], "电压": rail.get("voltage"), "电流(mA)": rail.get("current_ma")})
    if not missing:
        return Result.ok(f"需求声明的 {len(rails)} 条电源轨在设计中都有对应网络（{'、'.join(hit)}）")
    ev, omitted = take(missing, ctx.max_evidence)
    res = Result.bad(
        f"需求声明的 {len(rails)} 条电源轨中，有 {len(missing)} 条在设计里找不到对应网络",
        ev,
        "要么设计漏了这条供电，要么网名与需求不一致；两种都必须人工确认后才能下单",
    )
    res.samples_omitted = omitted
    return res


C301 = Check(
    code="C301",
    title="需求电源轨未在设计中实现",
    group=GROUP,
    judge="需求中列出的每一条电源轨，设计里都必须存在同名（或归一化后等价）的网络。",
    source="需求追溯（requirement traceability）；本项目 req.json 的 power_rails 字段",
    why_not_drc="DRC 不知道「需求」是什么。它只校验给定网表内部是否自洽，不问这张网表是不是要的东西。",
    fn=_rails_present,
    severity=SEVERITY_FATAL,
)



def _rail_voltage_mismatch(ctx: RunContext) -> Result:
    req = ctx.req
    p = ctx.project
    if req is None:
        return Result.unknown("未提供需求文件（--req），无法核对网名声明的电压")
    rails = [r for r in req.power_rails if r.get("voltage") is not None]
    if not rails:
        return Result.ok("需求未声明带电压的电源轨，本项不适用")
    names = p.all_net_names
    if not names:
        return Result.unknown("设计里没有解析到任何网络名，无法核对电压")
    known = {round(float(r["voltage"]), 2) for r in rails}
    groups: dict[float, list[str]] = {}
    for n in names:
        declared = _declared_voltage(n)
        if declared is None:
            continue
        if any(abs(declared - rv) <= 0.05 for rv in known):
            continue
        groups.setdefault(round(declared, 2), []).append(n)
    if not groups:
        return Result.ok(f"设计里自称电压的网名，都落在需求声明的 {len(known)} 种电源电压内")
    rows = [
        {
            "需求里没有的电压": f"{v:g}V",
            "涉及网络数": len(nets),
            "例子": "、".join(nets[:3]) + ("…" if len(nets) > 3 else ""),
        }
        for v, nets in sorted(groups.items())
    ]
    total = sum(len(v) for v in groups.values())
    ev, omitted = take(rows, ctx.max_evidence)
    res = Result.warn(
        f"设计里出现 {len(groups)} 种需求未声明的电源电压（共 {total} 个网名）",
        ev,
        "派生轨（1.8V、0.9V 这类由芯片或 LDO 产生的）通常正常，但需求里应当写明；若是主供电漏写，这里能提前拦下来",
    )
    res.samples_omitted = omitted
    return res


C302 = Check(
    code="C302",
    title="网名声明的电压与需求不一致",
    group=GROUP,
    judge="若网名里带有电压（如 VCC_5V / +3V3），该电压须与需求中同一电源轨的电压一致。",
    source="需求追溯；电源命名惯例（网名自带电压时必须与供电一致）",
    why_not_drc="DRC 只校验连接关系，不解析网名的语义；名字写错电压它完全无感。",
    fn=_rail_voltage_mismatch,
    severity=SEVERITY_MAJOR,
    heuristic=True,
)
