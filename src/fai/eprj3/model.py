"""FAI — 把 .eprj3 目录解释成可核验的工程语义模型。

关键设计：**语义层允许失败**。
真实 .epcb2/.esch2 的字段名以客户端 `doc format` 为准，可能比本文档新的多、也可能被改过。
所以每个字段都用「候选键集合」去猜，并记录：
  - 命中了哪个键（keys）
  - 哪些东西没解析出来（coverage / unmapped）
所有依赖缺失字段的判据，必须返回 UNKNOWN 而不是猜 —— 这是 FAI 的可信度来源。
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any, Iterable

from .reader import Record, parse_file, read_bundle

SCH_EXT = ".esch2"
PCB_EXT = ".epcb2"
PANEL_EXT = ".epan2"

# 每个语义字段的候选键（全部小写比较）。顺序即优先级。
CAND_DESIGNATOR = ("designator", "refdes", "ref", "reference", "位号")
CAND_NAME = ("name", "device", "partname", "part", "comment", "器件名")
CAND_VALUE = ("value", "val", "comment", "值")
CAND_FOOTPRINT = ("footprint", "package", "footprintname", "封装", "封装名")
CAND_LAYER = ("layer", "layername", "layerid", "层")
CAND_X = ("x", "cx", "centerx")
CAND_Y = ("y", "cy", "centery")

# 纯机械件 / 非电气件：原理图里通常不出现，不能算「原理图缺件」。
# 只收真正无电气引脚的前缀：H/MH 安装孔、TP 测试点、FID 光学定位点。
# 刻意不收 M（电机/麦克风）、S（开关）—— 它们是有电气连接的正常器件。
MECHANICAL_PREFIX = ("MH", "H", "TP", "FID")


def _pick(payload: dict[str, Any], candidates: Iterable[str]) -> tuple[Any, str | None]:
    low = {str(k).lower(): v for k, v in payload.items()}
    for cand in candidates:
        if cand in low:
            return low[cand], cand
    return None, None


def _num(v: Any) -> float | None:
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v)
        except ValueError:
            return None
    return None


@dataclass
class Component:
    side: str                      # "sch" | "pcb"
    oid: str | None
    designator: str | None = None
    name: str | None = None
    value: str | None = None
    footprint: str | None = None
    layer: str | None = None
    x: float | None = None
    y: float | None = None
    keys: dict[str, str] = field(default_factory=dict)
    attrs: dict[str, Any] = field(default_factory=dict)
    part_id: str | None = None     # v4 载荷里的 partId（立创商城料号或内置符号 id）
    where: str = ""

    @property
    def is_mechanical(self) -> bool:
        d = (self.designator or "").upper()
        if not d:
            return False
        for pref in MECHANICAL_PREFIX:
            if d.startswith(pref):
                return True
        blob = f"{self.name or ''} {self.footprint or ''}".lower()
        return any(k in blob for k in ("mounting", "hole", "fiducial", "testpoint", "测试点"))


@dataclass
class Project:
    root: Path
    files: list[str] = field(default_factory=list)
    record_counts: Counter = field(default_factory=Counter)
    components: list[Component] = field(default_factory=list)
    sch_net_names: list[str] = field(default_factory=list)
    pcb_net_names: list[str] = field(default_factory=list)
    outline: list[tuple[float, float]] | None = None
    coverage: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    records: list[Record] = field(default_factory=list)

    # ---- 便捷视图 -------------------------------------------------
    def comps(self, side: str | None = None) -> list[Component]:
        return [c for c in self.components if side is None or c.side == side]

    def designators(self, side: str) -> list[str]:
        return [c.designator for c in self.comps(side) if c.designator]

    @property
    def all_net_names(self) -> list[str]:
        seen: dict[str, None] = {}
        for n in list(self.pcb_net_names) + list(self.sch_net_names):
            if n and n not in seen:
                seen[n] = None
        return list(seen)

    @cached_property
    def pad_net_components(self) -> dict[str, set[str]]:
        """网名 -> 在这条网上有焊盘的器件 id 集合（来自 PCB 的 `PAD_NET` 记录）。

        用来判断「两个网名是不是被某个器件（串联电阻、AC 耦合电容）桥接」：
        桥接说明拆网是设计意图（如 Type-C 的 SSTX 差分对串联电容），不是命名事故。
        """
        out: dict[str, set[str]] = {}
        for r in self.records:
            if r.type != "PAD_NET":
                continue
            net = (r.payload or {}).get("padNet")
            if not net:
                continue
            parts = _oid_parts(r.oid)
            comp = parts[1] if len(parts) >= 2 else ""
            if comp:
                out.setdefault(str(net), set()).add(comp)
        return out

    @property
    def has_pcb(self) -> bool:
        return bool(self.comps("pcb")) or bool(self.pcb_net_names)

    def summary(self) -> dict[str, Any]:
        return {
            "root": str(self.root),
            "files": len(self.files),
            "records": sum(self.record_counts.values()),
            "record_types": dict(self.record_counts.most_common(20)),
            "components": {"sch": len(self.comps("sch")), "pcb": len(self.comps("pcb"))},
            "nets": {"sch": len(self.sch_net_names), "pcb": len(self.pcb_net_names)},
            "coverage": self.coverage,
            "warnings": self.warnings,
        }


# ---------------------------------------------------------------- 加载

def find_project_roots(path: Path) -> list[Path]:
    """接受工程根目录、*.eprj3 索引文件，或 EDA 导出的工程包（*.epro2 / *.epru）。"""
    p = path.resolve()
    if p.is_dir():
        return [p]
    if p.is_file() and p.suffix.lower() in (".eprj3", ".epro2", ".epru"):
        return [p]
    raise FileNotFoundError(f"不是 .eprj3 工程目录，也不是 .epro2/.epru 工程包：{path}")


def load_project(path: str | Path) -> Project:
    roots = find_project_roots(Path(path))
    root = roots[0]

    raw_by_file: dict[str, list[Record]] = {}
    if root.is_file():
        # 单个文件就是整个工程（通常是 .epro2 工程包）：报告目录落在它旁边。
        proj = Project(root=root.parent)
        records, warns = read_bundle(root)
        proj.warnings.extend(warns)
        rel = root.name
        for r in records:
            r.file = rel
        raw_by_file[rel] = records
        proj.files.append(rel)
        for r in records:
            proj.record_counts[r.type] += 1
        proj.records.extend(records)
        if not records:
            proj.warnings.append(f"{rel} 里没有解析出任何记录")
    else:
        proj = Project(root=root)
        src_files: list[Path] = []
        for pattern in (f"**/*{SCH_EXT}", f"**/*{PCB_EXT}", f"**/*{PANEL_EXT}", "*.eprj3"):
            src_files.extend(sorted(root.glob(pattern)))

        for f in src_files:
            records, warns = parse_file(f, strict=False)
            if not records and warns:
                proj.warnings.extend(warns)
                continue
            for r in records:
                r.file = str(f.relative_to(root)).replace("\\", "/")
            raw_by_file[str(f)] = records
            proj.files.append(str(f.relative_to(root)).replace("\\", "/"))
            for r in records:
                proj.record_counts[r.type] += 1
            proj.records.extend(records)

        if not proj.files:
            proj.warnings.append("工程目录里没有找到 .eprj3 / .esch2 / .epcb2 文件")

    _build_components(proj, raw_by_file)
    _build_nets(proj, raw_by_file)
    _build_outline(proj, raw_by_file)
    _build_coverage(proj)
    return proj


def _side_of(record: Record, file: str) -> str:
    f = file.replace("\\", "/").lower()
    if PCB_EXT in f:
        return "pcb"
    if SCH_EXT in f:
        return "sch"
    dt = (record.doc_type or "").upper()
    if "PCB" in dt:
        return "pcb"
    if "SCH" in dt:
        return "sch"
    return "other"


def _resolve_attrs(
    records: list[Record],
) -> tuple[dict[int, int | None], dict[tuple[int | None, str], dict[str, Any]], dict[str, dict[str, Any]]]:
    """ATTR 记录按 (文档, 父对象) 归并。

    真实工程里 **不同文档会复用同一批短 id**（例如原理图#54 与 PCB#54 都是 `e54`），
    只按 `parentId` 归并会让后出现的文档覆盖先出现的文档，位号/封装整体错位。
    因此按每条记录所属文档（最近一个 DOCHEAD 的下标）分域归并；
    父 id 在全文件内只出现在一个文档时，再提供一份全局回退，兼容单文档夹具。
    """
    scope_of: dict[int, int | None] = {}
    cur: int | None = None
    for r in records:
        if r.type == "DOCHEAD":
            cur = r.index
        scope_of[r.index] = r.doc if r.doc is not None else cur

    scoped: dict[tuple[int | None, str], dict[str, Any]] = defaultdict(dict)
    scopes_of: dict[str, set[int | None]] = defaultdict(set)
    for r in records:
        if r.type != "ATTR":
            continue
        pid, _ = _pick(r.payload, ("parent", "parentid", "owner", "objectid", "attach", "target"))
        key, _ = _pick(r.payload, ("key", "name", "attrkey", "k"))
        val, _ = _pick(r.payload, ("value", "val", "v", "text"))
        if pid and key:
            sc = scope_of.get(r.index)
            scoped[(sc, str(pid))][str(key)] = val
            scopes_of[str(pid)].add(sc)

    unique: dict[str, dict[str, Any]] = {
        pid: scoped[(next(iter(scs)), pid)] for pid, scs in scopes_of.items() if len(scs) == 1
    }
    return scope_of, scoped, unique




def _build_components(proj: Project, raw_by_file: dict[str, list[Record]]) -> None:
    for fname, records in raw_by_file.items():
        scope_of, scoped, unique = _resolve_attrs(records)
        for r in records:
            if r.type != "COMPONENT":
                continue
            side = _side_of(r, fname)
            payload: dict[str, Any] = dict(r.payload)
            att: dict[str, Any] = {}
            if r.oid:
                att = scoped.get((scope_of.get(r.index), str(r.oid)), {}) or unique.get(str(r.oid), {})
            merged = {**{str(k).lower(): v for k, v in att.items()}, **payload}
            pid = payload.get("partId")
            c = Component(
                side=side,
                oid=r.oid,
                where=r.where(),
                attrs=dict(att),
                part_id=str(pid) if pid else None,
            )
            for attr_name, cands in (
                ("designator", CAND_DESIGNATOR),
                ("name", CAND_NAME),
                ("value", CAND_VALUE),
                ("footprint", CAND_FOOTPRINT),
                ("layer", CAND_LAYER),
            ):
                val, hit = _pick(merged, [c.lower() for c in cands])
                if val is None and attr_name == "designator" and att:
                    val, hit = _pick(att, ("Designator", "位号", "RefDes"))
                setattr(c, attr_name, str(val) if val is not None else None)
                if hit:
                    c.keys[attr_name] = hit
            cx, _ = _pick(merged, CAND_X)
            cy, _ = _pick(merged, CAND_Y)
            center, _ = _pick(merged, ("center", "pos", "position"))
            if isinstance(center, (list, tuple)) and len(center) >= 2:
                cx, cy = center[0], center[1]
            c.x, c.y = _num(cx), _num(cy)
            proj.components.append(c)


def _oid_parts(oid) -> list[str]:
    """`id` 可能是真数组、也可能是被序列化成字符串的数组；两种都拆成纯文本列表。"""
    if isinstance(oid, (list, tuple)):
        return [str(x) for x in oid]
    text = str(oid)
    if text[:1] == "[":
        try:
            value = json.loads(text)
        except json.JSONDecodeError:
            value = None
        if isinstance(value, list):
            return [str(x) for x in value]
    return [part for part in text.split(",") if part]


def _net_name(r: Record) -> str:
    """网络名：优先载荷里的 name/netName；否则从 id 取。

    真实 v4 工程包里 `NET` 的 `id` 是**数组**（`["NET","GND"]`），既可能是真数组，
    也可能是被序列化成的字符串 `'["NET","GND"]'`，两种都要能拆。
    """
    name, _ = _pick(r.payload, ("name", "netName", "net"))
    if isinstance(name, (list, tuple)) and name:
        return str(name[-1]) if name[-1] else ""
    if name:
        return str(name)
    oid = r.oid
    if isinstance(oid, str) and oid[:1] == "[":
        try:
            arr = json.loads(oid)
        except (ValueError, TypeError):
            arr = None
        if isinstance(arr, list) and arr:
            return str(arr[-1]) if arr[-1] else ""
    if isinstance(oid, (list, tuple)):
        for part in reversed(oid):
            if isinstance(part, str) and part:
                return part
        return ""
    return "" if oid is None else str(oid)


def _build_nets(proj: Project, raw_by_file: dict[str, list[Record]]) -> None:
    for fname, records in raw_by_file.items():
        for r in records:
            if r.type == "NET" and r.oid:
                name = _net_name(r)
                if not name:
                    continue
                if _side_of(r, fname) == "pcb":
                    proj.pcb_net_names.append(name)
                else:
                    proj.sch_net_names.append(name)
            elif r.type in ("NETLABEL", "NET_LABEL"):
                name, _ = _pick(r.payload, ("net", "name", "text", "label"))
                if name:
                    proj.sch_net_names.append(str(name))
            elif r.type == "PORT":
                name, _ = _pick(r.payload, ("net", "name", "text"))
                if name:
                    proj.sch_net_names.append(str(name))


# PCB 域板框层编号（官方 `ELayerCode`：11 = 外形层 / OUTLINE）
_OUTLINE_LAYER = 11


def decode_path(path: Any) -> list[tuple[float, float]] | None:
    """解 PCB 域 `path` 字段（`TPcbSinglePolygon`，见客户端 `doc format`）。

    坐标单位：PCB 文档是 **mil**（实测 4.1.126 的矩形指令也直接写 mil）。
    支持：
      ["R", x, y, w, h, rot, radius]  矩形（x/y 左上角）
      ["CIRCLE", cx, cy, r]          整圆
      扁平指令流：x y [L x y ...] [ARC angle x y] [CARC angle x y] [C x1 y1 ...]
    """
    if not isinstance(path, (list, tuple)) or not path:
        return None
    if isinstance(path[0], (list, tuple, dict)):
        return _as_points(path)  # 合成夹具/老格式：直接是 [[x, y], ...]
    head = path[0]
    nums = [v for v in path[1:] if isinstance(v, (int, float))]
    if isinstance(head, str):
        cmd = head.upper()
        if cmd == "R" and len(nums) >= 4:
            # 官方 `doc format` 说矩形写盘时坐标 ×10，但实测 4.1.126 的工程包里
            # 直接就是 mil（器件坐标与板框同一量纲，除以 10 会让所有器件跑到板外）。
            # 这里按实测取原值；量纲/原点不一致的情况交给 D303 做合理性判断。
            x, y, w, h = (float(nums[i]) for i in range(4))
            if len(nums) >= 5:
                rot = float(nums[4])
                # 实测：泰⼭派 4M 的板框写成 rot=180，矩形实际向 -x 方向展开
                # （器件坐标全部落在 [x-w, x] × [y, y+h] 内）；rot=0 时向 +x。
                # y 方向两种 rot 都是 [y, y+h]。
                if abs(rot % 360 - 180) < 1:
                    return [(x - w, y), (x, y), (x, y + h), (x - w, y + h)]
            return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
        if cmd == "CIRCLE" and len(nums) >= 3:
            cx, cy, r = nums[0], nums[1], nums[2]
            import math

            return [
                (cx + r * math.cos(2 * math.pi * i / 32), cy + r * math.sin(2 * math.pi * i / 32))
                for i in range(32)
            ]
        # 指令流：前两个数字是起点，其后是「指令 + 参数」；缺省指令按直线处理
        tokens = list(path)
    else:
        tokens = list(path)
    pts: list[tuple[float, float]] = []
    cmd = "L"
    k = 0
    while k < len(tokens):
        t = tokens[k]
        if isinstance(t, str):
            cmd = t.upper()
            k += 1
            continue
        if not isinstance(t, (int, float)):
            k += 1
            continue
        if cmd in ("ARC", "CARC"):
            # angle x y
            if k + 2 < len(tokens):
                pts.append((float(tokens[k + 1]), float(tokens[k + 2])))
                k += 3
            else:
                k += 1
        elif cmd == "C":
            if k + 1 < len(tokens):
                pts.append((float(t), float(tokens[k + 1])))
                k += 2
            else:
                k += 1
        else:  # L 或未标指令
            if k + 1 < len(tokens):
                pts.append((float(t), float(tokens[k + 1])))
                k += 2
            else:
                k += 1
    return pts or None


def _build_outline(proj: Project, raw_by_file: dict[str, list[Record]]) -> None:
    wanted = ("BOARD_OUTLINE", "OUTLINE", "EDGE")
    best: list[tuple[float, float]] | None = None
    for fname, records in raw_by_file.items():
        for r in records:
            is_poly = r.type.upper() == "POLY"
            marked = is_poly and str(r.payload.get("polyType") or "").upper() == "BOARD_OUTLINE"
            if not marked and not any(w in r.type.upper() for w in wanted):
                continue
            layer = _num(r.payload.get("layerId"))
            if not marked and layer is not None and layer != _OUTLINE_LAYER:
                continue
            pts, _ = _pick(r.payload, ("path", "points", "pts", "vertex", "outline"))
            parsed = decode_path(pts)
            if parsed and len(parsed) >= 3:
                proj.outline = parsed
                if marked:
                    return  # 明确标了板框的，最高优先级
                best = best or parsed
    if best is not None:
        proj.outline = best


def _as_points(v: Any) -> list[tuple[float, float]] | None:
    if not isinstance(v, (list, tuple)):
        return None
    out: list[tuple[float, float]] = []
    for item in v:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            x, y = _num(item[0]), _num(item[1])
            if x is not None and y is not None:
                out.append((x, y))
        elif isinstance(item, dict):
            x = _num(item.get("x"))
            y = _num(item.get("y"))
            if x is not None and y is not None:
                out.append((x, y))
    return out or None


def _build_coverage(proj: Project) -> None:
    sch = proj.comps("sch")
    pcb = proj.comps("pcb")
    proj.coverage = {
        "sch_components": len(sch),
        "pcb_components": len(pcb),
        "components_with_designator": sum(1 for c in proj.components if c.designator),
        "components_with_footprint": sum(1 for c in proj.components if c.footprint),
        "components_with_position": sum(1 for c in proj.components if c.x is not None),
        "board_outline": bool(proj.outline),
        "net_names": len(proj.all_net_names),
        "record_types_seen": sorted(proj.record_counts),
        "unmapped_record_types": sorted(
            t for t in proj.record_counts
            if t
            not in {
                "DOCHEAD", "META", "COMPONENT", "ATTR", "NET", "NETLABEL", "NET_LABEL",
                "PORT", "WIRE", "TEXT", "OBJ", "__INDEX__",
            }
            and not any(w in t.upper() for w in ("BOARD", "OUTLINE", "EDGE"))
        ),
    }
