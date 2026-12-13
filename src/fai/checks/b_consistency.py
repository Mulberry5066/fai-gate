"""B 组：一致性 —— 两侧/多次生成之间对不对得上。

本组的 B201 是全项目最关键的一条判据：
AI 生成原理图时，最容易把同一个电源网写成 VCC_3V3 / VCC3V3 / +3V3 三种名字。
EDA 会把它们当成三个独立的网；PCB 上三片铜皮互不相连；DRC 全部通过；板子不通电。
"""

from __future__ import annotations

from collections import Counter, defaultdict

from .base import SEVERITY_FATAL, SEVERITY_MAJOR, Check, Result, RunContext, take
from ..netname import alias_key, is_comparable

GROUP = "B"


def _bridged(group: list[str], comps: dict[str, set[str]]) -> bool:
    """这一组近名网是不是被器件连起来了（串联/耦合）：连通即视为设计意图。"""
    if len(group) < 2:
        return False
    parent = {n: n for n in group}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for i, a in enumerate(group):
        for b in group[i + 1:]:
            if comps.get(a, set()) & comps.get(b, set()):
                union(a, b)
    roots = {find(n) for n in group}
    return len(roots) == 1


def _net_split(ctx: RunContext) -> Result:
    p = ctx.project
    comps = p.pad_net_components
    # 只比"真的在板子上"的网名：PCB 上有焊盘的，或原理图网络标签里出现过的。
    # 剩下的空壳 NET 对象（0 焊盘、原理图也没引用）是改名/删除留下的残影，
    # EDA 的「网络」面板里同样看不到它们，拿来比对只会制造误报。
    live = set(comps) | set(p.sch_net_names)
    names = [n for n in p.all_net_names if n in live]
    ignored = len(p.all_net_names) - len(names)
    if not names or (len(names) < 2 and not ignored):
        return Result.unknown(f"只解析到 {len(names)} 个可用网名，不足以检查同义网名")
    buckets: dict[tuple[str, str], list[str]] = defaultdict(list)
    for n in names:
        if is_comparable(n):
            buckets[alias_key(n)].append(n)
    conflicts = {k: sorted(v) for k, v in buckets.items() if len(v) > 1}
    if not conflicts:
        checked = sum(1 for n in names if is_comparable(n))
        note = f"（另有 {ignored} 个 0 焊盘的残留网名，不参与比对）" if ignored else ""
        return Result.ok(f"{checked} 个含电压数字的网名之间没有发现同义拆分{note}")

    # 被器件桥接的「拆网」是设计意图：串联电阻、AC 耦合电容会把一根线拆成两个网名，
    # Type-C 的 SSTX 差分对就是典型。桥接的组不报，其余仍报，并写清是哪一种。
    ev: list[dict] = []
    skipped = 0
    for k, group in sorted(conflicts.items()):
        if _bridged(group, comps):
            skipped += 1
            continue
        padless = [n for n in group if n not in comps]
        note = (
            f"`{padless[0]}` 在 PCB 上没有焊盘；若 PCB 里也没有走线引用它，就是改名残留，删掉这个网络即可"
            if padless
            else "两者在 PCB 上各自独立布线，没有器件把它们连起来"
        )
        ev.append(
            {"疑似同一电源网": " | ".join(group), "数字": k[0], "残余核": k[1] or "（空）", "说明": note}
        )
    if not ev:
        note = f"；另有 {ignored} 个 0 焊盘的残留网名，不参与比对" if ignored else ""
        return Result.ok(
            f"{len(conflicts)} 组含电压数字的近名网均被器件串联桥接，属设计意图（拆网），不计问题{note}"
        )
    ev, omitted = take(ev, ctx.max_evidence)
    detail = f"{len(ev)} 组网名疑似指同一个电源网，但 EDA 会把它们当成彼此独立的网"
    if skipped:
        detail += f"（另有 {skipped} 组经器件串联，属设计意图，已排除）"
    res = Result.warn(
        detail,
        ev,
        "统一成同一个网名，或用网络标签/端口显式短接；否则 PCB 上两段铜皮不相连，"
        "上电不工作而 DRC 一条都不报",
    )
    res.samples_omitted = omitted
    return res


def _duplicate_net(ctx: RunContext) -> Result:
    p = ctx.project
    if not p.pcb_net_names:
        return Result.unknown("没有解析到 PCB 网络定义，无法检查重复网名")
    counts = Counter(p.pcb_net_names)
    dup = {n: c for n, c in counts.items() if c > 1}
    if not dup:
        return Result.ok(f"PCB 里 {len(counts)} 个网名均只定义一次")
    ev = [{"网名": n, "定义次数": c} for n, c in sorted(dup.items())]
    ev, omitted = take(ev, ctx.max_evidence)
    res = Result.bad(
        f"PCB 里有 {len(dup)} 个网名被重复定义",
        ev,
        "通常是多次生成/合并留下的残影；先确认哪一份是准的，再重建网络表",
    )
    res.samples_omitted = omitted
    return res


B201 = Check(
    code="B201",
    title="同义网名疑似拆分",
    group=GROUP,
    judge=(
        "两个网名若数字串相同（3.3V 与 3V3 都归一为 33）且去掉数字与电源通用词后残余相同，"
        "则疑似指同一电源网，应统一命名。"
    ),
    source="网表命名一致性惯例；AI 生成原理图的高频失败模式（本项目 02 号用例即为该缺陷）",
    why_not_drc="DRC 不检查命名语义：两个名字不同的网在物理上就是两个网，几何完全合法。",
    fn=_net_split,
    severity=SEVERITY_FATAL,
    heuristic=True,
)

B202 = Check(
    code="B202",
    title="网名重复定义",
    group=GROUP,
    judge="同一个 PCB 工程里，每个网名只应有一条网络定义记录。",
    source="工程数据完整性（唯一性）；重复定义会导致网表合并结果不确定",
    why_not_drc="DRC 按网表运行，重复定义在进入 DRC 前就被合并或覆盖，规则层看不到。",
    fn=_duplicate_net,
    severity=SEVERITY_FATAL,
)
