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
    by_alias = {alias_key(n) for n in names}
    by_upper = {n.upper() for n in names}
    missing: list[dict] = []
    hit: list[str] = []
    for rail in rails:
        name = rail["name"]
        if alias_key(name) in by_alias or name.upper() in by_upper:
            hit.append(name)
        else:
            missing.append({"需求电源轨": name, "电压": rail.get("voltage"), "电流(mA)": rail.get("current_ma")})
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
    problems: list[dict] = []
    for rail in rails:
        _rdig, rcore = alias_key(rail["name"])
        rv = float(rail["voltage"])
        for n in names:
            _ndig, ncore = alias_key(n)
            if ncore != rcore:
                continue
            declared = _declared_voltage(n)
            if declared is None or abs(declared - rv) <= 0.05:
                continue
            problems.append(
                {"网络": n, "网名自称": f"{declared:g}V", "需求电源轨": rail["name"], "需求电压": f"{rv:g}V"}
            )
    if not problems:
        return Result.ok(f"{len(rails)} 条需求电源轨的网名电压与需求一致")
    ev, omitted = take(problems, ctx.max_evidence)
    res = Result.warn(
        f"{len(problems)} 个网名自称的电压与需求不符",
        ev,
        "网名是最便宜的文档，也是最容易骗人的：VCC_5V 供着 3.3V 器件，上电就烧",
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
