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
    return records, warnings
