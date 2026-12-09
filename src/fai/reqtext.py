"""把一句中文需求拆成 req.json 的结构 —— 只做翻译，不做裁判。

铁律：这里**不判决**任何东西。它只把「人说的话」换成 `Requirement` 结构，
拆不准的地方全部写进 warnings，交给 `fai check` 去核对、给人去看。
所以它可以是启发式的、会漏的；漏了不会让一个坏设计通过，只会让报告里多一条「待复核」。

为什么要它：手写 req.json 是这道闸最反人性的环节。让人写一句中文，比让人写 JSON 现实。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

RAIL_HINT = re.compile(r"电源|供电|轨|VCC|VBUS|VDD|VSYS", re.I)
# 器件参数，不是电源轨：命中这些词的句子里的电压不当成轨
SPEC_HINT = re.compile(r"压降|耐压|阈值|门限|内阻|导通压降|反向击穿|容值|容差级|结温")
TOL_RE = re.compile(r"(?:±|正负|\+/-|\+-)\s*(\d{1,2}(?:\.\d+)?)\s*%|容差\s*[:：]?\s*(?:±\s*)?(\d{1,2}(?:\.\d+)?)\s*%")
CUR_RE = re.compile(
    r"(?:最大|不超过|至少|不小于|供电能力|电流)\s*[:：]?\s*(\d{1,5}(?:\.\d+)?)\s*(m?A)(?![A-Za-z])",
    re.I,
)
VOLT_RE = re.compile(r"(?<![A-Za-z0-9_.])(\d{1,2}(?:\.\d{1,2})?)\s*[Vv](?![A-Za-z])")
VOLT_CODE_RE = re.compile(r"(?<![A-Za-z0-9_.])(\d{1,2})[Vv](\d{1,2})(?![0-9A-Za-z])")
HINT_CHECK = (
    ("安装孔", "D301"),
    ("板框", "D302"),
    ("外形", "D302"),
    ("封装", "A101"),
    ("位号", "A102"),
    ("电源", "C301"),
    ("供电", "C301"),
)

SEP_RE = re.compile(r"[。；;\n]+")


def _canon_name(v: float) -> str:
    return f"{int(v)}V" if float(v).is_integer() else f"{v:g}V"


def _voltages(sentence: str) -> list[tuple[float, str]]:
    """按出现顺序取出电压，3V3 这种写法归一成 3.3。"""
    found: list[tuple[int, float, str]] = []
    for m in VOLT_CODE_RE.finditer(sentence):
        found.append((m.start(), float(f"{m.group(1)}.{m.group(2)}"), m.group(0)))
    for m in VOLT_RE.finditer(sentence):
        if any(s <= m.start() < e for s, e, _ in found):
            continue
        try:
            v = float(m.group(1))
        except ValueError:
            continue
        found.append((m.start(), v, m.group(0)))
    found.sort(key=lambda x: x[0])
    out: list[tuple[float, str]] = []
    seen: set[float] = set()
    for _, v, text in found:
        if v in seen:
            continue
        seen.add(v)
        out.append((v, text))
    return out


@dataclass
class ParsedRequirement:
    data: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    sentences: int = 0

    def to_requirement(self):
        from .req import from_dict  # 延迟导入，避免循环

        return from_dict(self.data, source="<中文需求>")


def parse_requirement_text(text: str, title: str = "") -> ParsedRequirement:
    rls: list[dict] = []
    must: list[dict] = []
    warns: list[str] = []
    sentences = [s.strip() for s in SEP_RE.split(text) if s.strip()]

    for sent in sentences:
        vols = _voltages(sent)
        if not vols:
            item = {"id": f"R{len(must) + 1:03d}", "text": sent}
            for kw, code in HINT_CHECK:
                if kw in sent:
                    item["check"] = code
                    break
            must.append(item)
            continue

        if SPEC_HINT.search(sent) and not RAIL_HINT.search(sent):
            warns.append(f"「{sent}」里的电压像是器件参数而不是电源轨，未记为电源轨")
            must.append({"id": f"R{len(must) + 1:03d}", "text": sent})
            continue

        tol = None
        mt = TOL_RE.search(sent)
        if mt:
            tol = float(mt.group(1) or mt.group(2))
        cur_ma = None
        mc = CUR_RE.search(sent)
        if mc:
            cur = float(mc.group(1))
            cur_ma = int(round(cur * 1000)) if mc.group(2).lower() == "a" else int(round(cur))
        if len(vols) > 1 and cur_ma is not None:
            warns.append(f"「{sent}」一句话里写了多条轨却只给了一个电流，已按条共享；各轨不同请分句写")
        for v, raw in vols:
            rail = {"name": _canon_name(v), "voltage": v}
            if cur_ma is not None:
                rail["current_ma"] = cur_ma
            if tol is not None:
                rail["tolerance_pct"] = tol
            rls.append(rail)
        if tol is not None:
            warns.append(f"「{sent}」的容差 ±{tol:g}% 已记录，但当前判据不核对容差，需要人工确认")

    if not rls:
        warns.append("没有识别出任何电源轨：C301 会报「需求未声明电源轨」而不是假装通过")
    auto_title = title
    if not auto_title:
        first = sentences[0] if sentences else ""
        auto_title = first if first and len(first) <= 30 else "从中文需求生成"

    return ParsedRequirement(
        data={"title": auto_title, "power_rails": rls, "must_have": must},
        warnings=warns,
        sentences=len(sentences),
    )
