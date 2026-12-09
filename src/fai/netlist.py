"""FAI — 网表（netlist）读取。

网表和工程包回答的是两个不同问题：
  - 工程包：设计文件里有什么（用了哪些器件、画了哪些网络）；
  - 网表：**连接意图本身** —— 哪个引脚接到了哪条网络。

后者才是「这个设计到底通不通」最直接的证据：悬空引脚、只连一个头的网络、
电源轨上没有去耦 —— 这些在网表里一眼可见，却恰恰是 DRC 不管的事。

只认 KiCad 导出的 s-expression 网表（`.net`）。这是唯一一种「跨 EDA 都能拿到」
的连接意图文本格式；立创 EDA / AD / Eagle 都能导出（或转成）它。
其他格式明确报错并给转换提示 —— 悄悄猜格式然后判错，比不判更坏。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

# s-expression 词法：括号、双引号字符串（支持 \" 转义）、裸 token
_TOKEN_RE = re.compile(r'\s*(?:(\()|(\))|"((?:[^"\\]|\\.)*)"|([^\s()"]+))')


class NetlistError(ValueError):
    """网表读不了，或者不是 KiCad 网表格式。"""


@dataclass(frozen=True)
class Comp:
    ref: str
    value: str = ""
    footprint: str = ""


@dataclass
class Net:
    name: str
    code: str = ""
    nodes: dict[str, list[str]] = field(default_factory=dict)  # ref -> [pin, ...]

    @property
    def pin_count(self) -> int:
        return sum(len(p) for p in self.nodes.values())


@dataclass
class Netlist:
    path: Path
    comps: list[Comp] = field(default_factory=list)
    nets: list[Net] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    # ---- 查询 ----------------------------------------------------------
    @property
    def comps_by_ref(self) -> dict[str, Comp]:
        out: dict[str, Comp] = {}
        for c in self.comps:
            out.setdefault(c.ref, c)
        return out

    def net_of(self, ref: str, pin: str) -> list[str]:
        """某引脚接到哪些网络（正常应恰好一条；0 条 = 悬空，多条 = 短接）。"""
        return [n.name for n in self.nets if pin in n.nodes.get(ref, [])]

    def duplicated_refs(self) -> dict[str, int]:
        seen: dict[str, int] = {}
        for c in self.comps:
            seen[c.ref] = seen.get(c.ref, 0) + 1
        return {r: n for r, n in seen.items() if n > 1}

    def unconnected_comps(self) -> list[str]:
        """在网表里一个引脚都没有的器件（被放上去但从没接线）。"""
        wired = {ref for n in self.nets for ref in n.nodes}
        return sorted({c.ref for c in self.comps if c.ref not in wired})

    def single_pin_nets(self) -> list[Net]:
        return [n for n in self.nets if n.pin_count == 1]

    def summary(self) -> dict:
        return {
            "kind": "netlist",
            "root": str(self.path.parent),
            "file": str(self.path.name),
            "components": len(self.comps),
            "nets": len(self.nets),
            "pins": sum(n.pin_count for n in self.nets),
            "warnings": list(self.warnings),
        }


# ---------------------------------------------------------------- 解析

def _parse_sexpr(text: str) -> list:
    """把 s-expression 文本解析成嵌套 list（字符串节点保留为 str）。"""
    stack: list[list] = [[]]
    pos = 0
    n = len(text)
    while pos < n:
        m = _TOKEN_RE.match(text, pos)
        if not m:
            if text[pos:].strip() == "":
                break
            raise NetlistError(f"网表格式错误：第 {pos} 个字符附近无法解析")
        pos = m.end()
        if m.group(1):
            node: list = []
            stack[-1].append(node)
            stack.append(node)
        elif m.group(2):
            if len(stack) <= 1:
                raise NetlistError("网表格式错误：括号不配对（多余的右括号）")
            stack.pop()
        elif m.group(3) is not None:
            stack[-1].append(m.group(3).replace('\\"', '"').replace("\\\\", "\\"))
        elif m.group(4):
            stack[-1].append(m.group(4))
    if len(stack) != 1:
        raise NetlistError("网表格式错误：括号不配对（文件提前结束）")
    return stack[0]


def _head(node) -> str:
    return node[0] if isinstance(node, list) and node and isinstance(node[0], str) else ""


def _children(node: list, name: str) -> list[list]:
    return [c for c in node[1:] if isinstance(c, list) and _head(c) == name]


def _value_of(node: list, name: str) -> str:
    for c in _children(node, name):
        for item in c[1:]:
            if isinstance(item, str):
                return item
    return ""


def _looks_like_kicad(text: str) -> bool:
    head = text.lstrip()[:200]
    # KiCad 网表以 "(export" 开头；Eagle/AD 是 XML，立创是 JSON / 二进制
    return head.startswith("(export") or '"(export"' in head or head.startswith("(")


def parse_netlist_text(text: str, path: Path | None = None) -> Netlist:
    if not text.strip():
        raise NetlistError("网表是空文件")
    if not _looks_like_kicad(text):
        raise NetlistError(
            "这不是 KiCad 的 s-expression 网表。"
            "FAI 只解析 KiCad 网表格式（.net）；AD / Eagle 请先在各自 EDA 里导出 KiCad 网表。"
        )
    root = _parse_sexpr(text)
    export = next((node for node in root if isinstance(node, list) and _head(node) == "export"), None)
    if export is None and root and isinstance(root[0], list):
        export = root[0]
    if export is None:
        raise NetlistError("网表里找不到 (export ...) 根节点")

    nl = Netlist(path=path or Path("<memory>"))

    for comps in _children(export, "components"):
        for comp in _children(comps, "comp"):
            ref = _value_of(comp, "ref")
            if not ref:
                nl.warnings.append("有一个 (comp) 缺 ref，已跳过")
                continue
            nl.comps.append(Comp(ref, _value_of(comp, "value"), _value_of(comp, "footprint")))

    for nets in _children(export, "nets"):
        for net in _children(nets, "net"):
            name = _value_of(net, "name")
            code = _value_of(net, "code")
            n = Net(name=name, code=code)
            for node in _children(net, "node"):
                ref = _value_of(node, "ref")
                pin = _value_of(node, "pin")
                if not ref:
                    continue
                n.nodes.setdefault(ref, []).append(pin)
            if not n.nodes:
                nl.warnings.append(f"网络 {name or code} 没有任何节点，已忽略")
                continue
            nl.nets.append(n)

    if not nl.comps and not nl.nets:
        raise NetlistError("网表解析成功但没有器件也没有网络 —— 可能导出的是一份空网表")
    return nl


def load_netlist(path: str | Path) -> Netlist:
    p = Path(path)
    if p.is_dir():
        raise NetlistError(f"{p} 是目录；fai netlist 需要一份 .net 网表文件")
    if not p.is_file():
        raise FileNotFoundError(f"找不到网表文件：{p}")
    if p.suffix.lower() not in (".net", ".netlist", ".txt"):
        raise NetlistError(f"{p.name} 不是 .net 网表；请先导出 KiCad 网表")
    return parse_netlist_text(p.read_text(encoding="utf-8", errors="replace"), p)
