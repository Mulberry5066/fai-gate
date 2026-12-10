"""FAI — .eprj3 源文件「记录流」解析器。

格式依据（以已安装客户端的 `doc format` 输出为准，本文件只实现信封层）：
    每条记录 = 头部 JSON + "||" + 载荷 JSON + "|"
    例：{"type":"COMPONENT","ticket":2,"id":"e1"}||{"designator":"U1"}|
    DOCHEAD 记录开始一个新的文档段，段内后续记录的 doc_type 继承它。

本模块只做两件事：
  1. 把字节流切成 (header, payload) 对 —— 这一层格式稳定，出错要报警；
  2. 原样保留每条记录的载荷，不做任何字段解释（解释在 model.py，且允许失败）。

原则：信封层必须严格，语义层必须宽容。
"""

from __future__ import annotations

import json
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_WS = " \t\r\n"


class FormatError(ValueError):
    """记录流不符合 .eprj3 信封格式。"""


@dataclass
class Record:
    type: str
    payload: dict[str, Any]
    file: str
    index: int
    ticket: int | None = None
    oid: str | None = None
    doc_type: str | None = None
    doc: int | None = None          # 所属文档：最近一个 DOCHEAD 的下标（同 id 在不同文档里是不同对象）
    extra: dict[str, Any] = field(default_factory=dict)  # 头部里除 type/ticket/id 之外的字段

    def where(self) -> str:
        return f"{self.file}#{self.index}"

    def __repr__(self) -> str:  # 便于测试与日志
        return f"<Record {self.type} @{self.where()}>"


def parse_records(text: str, file: str = "<mem>") -> list[Record]:
    """把一段 .esch2 / .epcb2 / .epan2 文本解析成记录列表。"""
    dec = json.JSONDecoder()
    out: list[Record] = []
    i, n = 0, len(text)
    current_doc: str | None = None
    current_doc_index: int | None = None

    while True:
        while i < n and text[i] in _WS:
            i += 1
        if i >= n:
            break
        if text[i] != "{":
            raise FormatError(
                f"{file}: 第 {len(out)} 条记录处期望 '{{'，实际读到 {text[i:i+12]!r}（偏移 {i}）"
            )
        try:
            header, i = dec.raw_decode(text, i)
        except json.JSONDecodeError as exc:
            raise FormatError(f"{file}: 第 {len(out)} 条记录的头部不是合法 JSON：{exc}") from exc

        while i < n and text[i] in _WS:
            i += 1
        if not text.startswith("||", i):
            raise FormatError(f"{file}: 第 {len(out)} 条记录头部之后缺少 '||'（偏移 {i}）")
        i += 2
        while i < n and text[i] in _WS:
            i += 1

        if i >= n or text[i] == "|":
            # 空载荷记录：头部之后直接是 "|"（实测 RULE_SELECTOR 等记录如此），
            # 不是损坏，按「无数据」处理。
            payload = {}
            if i < n:
                i += 1
        else:
            try:
                payload, i = dec.raw_decode(text, i)
            except json.JSONDecodeError as exc:
                raise FormatError(f"{file}: 第 {len(out)} 条记录的载荷不是合法 JSON：{exc}") from exc

        while i < n and text[i] in _WS:
            i += 1
        if i < n and text[i] == "|":
            i += 1

        if not isinstance(header, dict):
            raise FormatError(f"{file}: 第 {len(out)} 条记录的头部不是 JSON 对象")
        if not isinstance(payload, dict):
            payload = {"_value": payload}

        rtype = str(header.get("type", "")).strip()
        if rtype == "DOCHEAD":
            current_doc = payload.get("docType") or payload.get("doc_type")
            current_doc_index = len(out)
        extra = {k: v for k, v in header.items() if k not in ("type", "ticket", "id")}
        out.append(
            Record(
                type=rtype,
                payload=payload,
                file=file,
                index=len(out),
                ticket=header.get("ticket"),
                oid=header.get("id"),
                doc_type=current_doc,
                doc=current_doc_index,
                extra=extra,
            )
        )
    return out


def _try_plain_json(text: str) -> list[Record] | None:
    """有的索引文件是纯 JSON 而不是记录流，容忍它。"""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if isinstance(data, dict):
        return [Record(type="__INDEX__", payload=data, file="<index>", index=0)]
    return None


def _is_deleted(r: Record) -> bool:
    """日志里的删除记录：载荷被置为空字符串（解析时落成 {"_value": ""}）。"""
    return r.payload == {"_value": ""}


def compact(records: list[Record]) -> tuple[list[Record], int, int]:
    """按格式定义做「最终一致性」收敛：同文档同 type/id 只留 ticket 最大的一条，丢弃删除记录。

    官方格式文档（`easyeda-format.md`）：「type 和 id 相同时保留 ticket 更大的记录；
    ticket 也相同时保留文档头 client 更小的记录。删除是把内层数据置为空字符串」。

    文件里的记录是**追加日志**，不对它做这一步就会读到已经被改掉/删掉的旧版本
    （真实工程包里这类旧记录很多）。返回 (收敛后的记录, 删除丢弃数, 旧版本丢弃数)。
    """
    dropped_deleted = 0
    latest: dict[tuple[str, int | None, str, str], Record] = {}
    passthrough: list[Record] = []
    for r in records:
        if _is_deleted(r):
            dropped_deleted += 1
            continue
        if r.oid is None:
            passthrough.append(r)
            continue
        # 文档必须进 key：立创 v4 的 id 是**文档内**短 id（e54、e520 在多份文档里重复），
        # 只按 (file, type, id) 收敛会把 PCB 的同 id 记录当成原理图记录的新版本而丢掉。
        key = (r.file, r.doc, r.type, str(r.oid))
        prev = latest.get(key)
        if prev is None or (r.ticket or -1) > (prev.ticket or -1):
            latest[key] = r
        # 旧版本在下面的合并循环里统一计数
    dropped_old = 0
    merged = list(passthrough)
    for r in records:
        if _is_deleted(r) or r.oid is None:
            continue
        if latest[(r.file, r.doc, r.type, str(r.oid))] is r:
            merged.append(r)
        else:
            dropped_old += 1
    merged.sort(key=lambda r: (r.file, r.index))
    return merged, dropped_deleted, dropped_old


BUNDLE_EXT = (".epro2",)          # 嘉立创 EDA 导出的「工程包」= zip，内含 .epru 单元
UNIT_EXT = (".epru",)             # 工程包里的设计单元（与 .eprj3 同一种记录流）
_SQLITE_MAGIC = b"SQLite format 3\x00"


def read_bundle(path: Path) -> tuple[list[Record], list[str]]:
    """读一个工程包/设计单元文件，返回 (记录, 警告)。

    - `.epro2`：zip 内可能不止一个 `.epru`（新工程通常一个），逐个解析并保留 `包名/单元名` 作为出处；
    - `.epru`：直接按记录流解析；
    - 命中 SQLite（v2 老工程 `.eprj2`）：明确报错，不返回半截数据。
    """
    head = path.read_bytes()[:16]
    if head.startswith(_SQLITE_MAGIC):
        raise FormatError(
            f"{path.name} 是 SQLite 格式的老工程（v2），FAI 只读新版记录流；"
            "请在嘉立创 EDA 里另存为 .epro2 工程包后再检查"
        )
    if path.suffix.lower() in BUNDLE_EXT:
        warnings: list[str] = []
        records: list[Record] = []
        with zipfile.ZipFile(path) as z:
            units = [n for n in z.namelist() if n.lower().endswith(UNIT_EXT)]
            if not units:
                raise FormatError(f"{path.name} 里没有 .epru 设计单元，不是可识别的工程包")
            for name in units:
                text = z.read(name).decode("utf-8", "replace")
                for r in parse_records(text, name):
                    r.file = f"{path.name}/{name}"
                    records.append(r)
        records, deleted, old = compact(records)
        if deleted or old:
            warnings.append(
                f"日志收敛：丢弃删除记录 {deleted} 条、旧版本记录 {old} 条"
                "（同 type/id 只保留 ticket 最大的一条）"
            )
        return records, warnings
    return parse_file(path)


def parse_file(path: Path, strict: bool = True) -> tuple[list[Record], list[str]]:
    """解析一个源文件。返回 (记录, 警告)。strict=False 时解析失败只记警告。"""
    text = path.read_text(encoding="utf-8", errors="replace")
    warnings: list[str] = []
    try:
        records = parse_records(text, str(path))
    except FormatError as exc:
        fallback = _try_plain_json(text)
        if fallback is not None:
            for r in fallback:
                r.file = str(path)
            return fallback, warnings
        if strict:
            raise
        warnings.append(f"跳过无法解析的文件 {path}: {exc}")
        return [], warnings
    for r in records:
        r.file = str(path)
    records, deleted, old = compact(records)
    if deleted or old:
        warnings.append(
            f"日志收敛：丢弃删除记录 {deleted} 条、旧版本记录 {old} 条"
            "（同 type/id 只保留 ticket 最大的一条）"
        )
    return records, warnings
