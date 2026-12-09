"""FAI — 需求文件。

MVP 阶段需求用 JSON 手写（`req.json`）。下一阶段接入 LLM，把一句中文需求拆成**同一个结构**；
但判据只认这个结构、不认自然语言 —— 这样 LLM 拆错了，错在需求条目上，人一眼能看见，
而不是悄悄影响最终结论。这是「LLM 只做翻译，不做裁判」的落地方式。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

KIND_MUST = "must_have"
KIND_SHOULD = "should_have"


@dataclass
class ReqItem:
    id: str
    text: str
    kind: str = KIND_MUST
    check: str | None = None      # 绑定的判据代码（可空）

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "text": self.text, "kind": self.kind, "check": self.check}


@dataclass
class Requirement:
    title: str = ""
    power_rails: list[dict[str, Any]] = field(default_factory=list)
    interfaces: list[str] = field(default_factory=list)
    must_have: list[ReqItem] = field(default_factory=list)
    constraints: dict[str, Any] = field(default_factory=dict)
    source: str = ""
    warnings: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "power_rails": self.power_rails,
            "interfaces": self.interfaces,
            "must_have": [m.to_dict() for m in self.must_have],
            "constraints": self.constraints,
            "source": self.source,
            "warnings": self.warnings,
        }


def from_dict(data: dict[str, Any], source: str = "<dict>") -> Requirement:
    warnings: list[str] = []
    req = Requirement(title=str(data.get("title") or ""), source=source, raw=data)

    rails = data.get("power_rails") or []
    if not isinstance(rails, list):
        warnings.append("power_rails 不是数组，已忽略")
        rails = []
    for i, rail in enumerate(rails):
        if not isinstance(rail, dict) or not rail.get("name"):
            warnings.append(f"power_rails[{i}] 缺少 name 字段，已忽略")
            continue
        item = {
            "name": str(rail["name"]),
            "voltage": rail.get("voltage"),
            "current_ma": rail.get("current_ma"),
        }
        if rail.get("tolerance_pct") is not None:
            item["tolerance_pct"] = rail["tolerance_pct"]
        req.power_rails.append(item)

    ifaces = data.get("interfaces") or []
    if isinstance(ifaces, list):
        req.interfaces = [str(x) for x in ifaces]
    elif ifaces:
        warnings.append("interfaces 不是数组，已忽略")

    items = data.get("must_have") or []
    if isinstance(items, list):
        for i, item in enumerate(items):
            if isinstance(item, str):
                req.must_have.append(ReqItem(id=f"R{i+1:03d}", text=item))
            elif isinstance(item, dict) and item.get("text"):
                req.must_have.append(
                    ReqItem(
                        id=str(item.get("id") or f"R{i+1:03d}"),
                        text=str(item["text"]),
                        kind=str(item.get("kind") or KIND_MUST),
                        check=item.get("check"),
                    )
                )
            else:
                warnings.append(f"must_have[{i}] 无 text 字段，已忽略")
    elif items:
        warnings.append("must_have 不是数组，已忽略")

    cons = data.get("constraints")
    if isinstance(cons, dict):
        req.constraints = cons
    elif cons:
        warnings.append("constraints 不是对象，已忽略")

    req.warnings = warnings
    return req


def load_requirement(path: str | Path) -> Requirement:
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ValueError(f"需求文件不是合法 JSON：{p}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"需求文件顶层必须是对象：{p}")
    return from_dict(data, source=str(p))
