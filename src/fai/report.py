"""FAI — 报告渲染。

三种产物，面向三种读者：
  gate.json  —— 给 CI / MCP / 别的工具读（机器判据，含全部证据与判据元信息）
  GATE.md    —— 给人读（评审、同事、自己回头看）
  GATE.html  —— 给演示视频和网页读（单文件，不依赖外部资源）

结论四档，不允许「未知」混进「通过」：
  BLOCK          存在不通过项
  NEEDS_REVIEW   没有不通过项，但存在无法判定项（信息不足 ≠ 合格）
  PASS_WITH_WARNINGS  只有告警
  PASS           全部通过
"""

from __future__ import annotations

import html
import json
import re
from datetime import datetime, timezone
from typing import Any

SCHEMA = "fai.gate/1"

VERDICT_BLOCK = "BLOCK"
VERDICT_REVIEW = "NEEDS_REVIEW"
VERDICT_WARN = "PASS_WITH_WARNINGS"
VERDICT_PASS = "PASS"

_VERDICT_ZH = {
    VERDICT_BLOCK: "不通过（禁止下单）",
    VERDICT_REVIEW: "待复核（信息不足，不能算合格）",
    VERDICT_WARN: "通过，但有告警",
    VERDICT_PASS: "通过",
}

_SYMBOL = {"PASS": "✓", "FAIL": "✗", "WARN": "!", "UNKNOWN": "?"}
_ORDER = {"FAIL": 0, "UNKNOWN": 1, "WARN": 2, "PASS": 3}
_COLOR = {"PASS": "#1a7f37", "FAIL": "#cf222e", "WARN": "#9a6700", "UNKNOWN": "#6e7781"}


def verdict(findings: list[dict[str, Any]]) -> str:
    statuses = {f["status"] for f in findings}
    if "FAIL" in statuses:
        return VERDICT_BLOCK
    if "UNKNOWN" in statuses:
        return VERDICT_REVIEW
    if "WARN" in statuses:
        return VERDICT_WARN
    return VERDICT_PASS


def tally(findings: list[dict[str, Any]]) -> dict[str, int]:
    out = {"PASS": 0, "FAIL": 0, "WARN": 0, "UNKNOWN": 0}
    for f in findings:
        out[f["status"]] = out.get(f["status"], 0) + 1
    return out


_TRACE_ZH = {
    "PASS": "已核对通过",
    "FAIL": "被拦截",
    "UNKNOWN": "信息不足，人工确认",
    "WARN": "有告警，人工确认",
}


def traceability_rows(gate: dict[str, Any]) -> list[dict[str, Any]]:
    """需求 -> 判据 -> 状态的对照表。

    只做映射，不做好坏判断：没绑判据的需求条目就是「没进结论」，
    报告里要看得见，而不是被悄悄丢掉。
    """
    req = gate.get("requirement") or {}
    rails = req.get("power_rails") or []
    items = req.get("must_have") or []
    if not rails and not items:
        return []
    by_code = {f["code"]: f for f in gate.get("findings") or []}
    rows: list[dict[str, Any]] = []
    if rails:
        names = "、".join(str(r.get("name") or "?") for r in rails)
        f = by_code.get("C301")
        rows.append(
            {
                "需求": f"电源轨 {len(rails)} 条（{names}）",
                "绑定判据": "C301",
                "判据状态": f["label"] if f else "未运行",
                "结论": _TRACE_ZH.get(f["status"], "—") if f else "—",
            }
        )
    for it in items:
        code = it.get("check")
        f = by_code.get(code) if code else None
        rows.append(
            {
                "需求": str(it.get("text") or ""),
                "绑定判据": code or "（未绑定）",
                "判据状态": f["label"] if f else "—",
                "结论": _TRACE_ZH.get(f["status"], "—") if f else "没绑判据，不进结论",
            }
        )
    return rows


def build_gate(
    project_summary: dict[str, Any],
    findings: list[dict[str, Any]],
    *,
    requirement: dict[str, Any] | None = None,
    version: str = "0.0.0",
    strict: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    ordered = sorted(findings, key=lambda f: (_ORDER.get(f["status"], 9), f["code"]))
    for f in ordered:
        f["evidence"] = [_readable_row(r) for r in (f.get("evidence") or [])]
    v = verdict(ordered)
    return {
        "schema": SCHEMA,
        "tool": {"name": "fai", "version": version},
        "generated_at": now.astimezone().isoformat(timespec="seconds"),
        "strict": strict,
        "project": project_summary,
        "requirement": requirement,
        "verdict": v,
        "verdict_zh": _VERDICT_ZH[v],
        "tally": tally(ordered),
        "findings": ordered,
    }


# ---------------------------------------------------------------- 文本工具

_HEX_ID = re.compile(r"^[0-9a-f]{32}$")


def _readable(v: Any) -> Any:
    """证据里的 32 位 v4 内部 id 截短：评审不是来读设备 uuid 的。"""
    if isinstance(v, str) and _HEX_ID.match(v.lower()):
        return f"{v[:8]}…"
    return v


def _readable_row(row: dict[str, Any]) -> dict[str, Any]:
    return {k: _readable(v) for k, v in row.items()}


def _cell(v: Any) -> str:
    if v is None:
        return "—"
    if isinstance(v, str):
        return v.replace("|", "\\|").replace("\n", " ")
    return str(v)


def _evidence_table(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "_（无证据条目）_"
    keys: list[str] = []
    for row in rows:
        for k in row:
            if k not in keys:
                keys.append(k)
    head = "| " + " | ".join(keys) + " |"
    sep = "| " + " | ".join(["---"] * len(keys)) + " |"
    body = "\n".join("| " + " | ".join(_cell(row.get(k)) for k in keys) + " |" for row in rows)
    return "\n".join([head, sep, body])


def render_markdown(gate: dict[str, Any]) -> str:
    pj = gate["project"]
    is_netlist = pj.get("kind") == "netlist"
    t = gate["tally"]
    v = gate["verdict"]
    lines: list[str] = []
    title = (gate.get("requirement") or {}).get("title") or "（未提供需求文件）"
    lines.append(f"# FAI 验收报告 · {title}")
    lines.append("")
    lines.append(f"- **结论：{v} —— {gate['verdict_zh']}**")
    lines.append(f"- 来源：`{pj.get('root', '?')}`")
    if is_netlist:
        lines.append(
            f"- 网表：`{pj.get('file', '?')}`"
            f"（器件 {pj.get('components', 0)} · 网络 {pj.get('nets', 0)} · 引脚 {pj.get('pins', 0)}）"
        )
    lines.append(f"- 生成时间：{gate['generated_at']}")
    lines.append(f"- 工具：fai {gate['tool']['version']}（schema {gate['schema']}）")
    lines.append("")
    lines.append(
        f"总计 {len(gate['findings'])} 条判据："
        f"不通过 {t.get('FAIL', 0)} · 待复核 {t.get('UNKNOWN', 0)} · "
        f"告警 {t.get('WARN', 0)} · 通过 {t.get('PASS', 0)}"
    )
    lines.append("")

    trace = traceability_rows(gate)
    if trace:
        lines.append("## 需求对照（每条需求去了哪条判据）")
        lines.append("")
        lines.append(_evidence_table(trace))
        lines.append("")

    lines.append("## 判据结果")
    lines.append("")
    lines.append("| 编号 | 判据 | 组 | 严重度 | 状态 | 说明 |")
    lines.append("| --- | --- | --- | --- | --- | --- |")
    for f in gate["findings"]:
        lines.append(
            f"| {f['code']} | {_cell(f['title'])} | {f['group']} | {f['severity']} | "
            f"{_SYMBOL.get(f['status'], '?')} {f['label']} | {_cell(f['detail'])} |"
        )
    lines.append("")

    lines.append("## 逐条证据")
    lines.append("")
    for f in gate["findings"]:
        if f["status"] == "PASS":
            continue
        lines.append(f"### {_SYMBOL.get(f['status'], '?')} {f['code']} {f['title']} —— {f['label']}")
        lines.append("")
        if f.get("detail"):
            lines.append(f"**实情**：{f['detail']}")
            lines.append("")
        if f.get("judge"):
            lines.append(f"- 判据：{f['judge']}")
        if f.get("source"):
            lines.append(f"- 依据：{f['source']}")
        if f.get("why_not_drc"):
            lines.append(f"- 为什么 DRC 抓不到：{f['why_not_drc']}")
        if f.get("hint"):
            lines.append(f"- 建议：{f['hint']}")
        lines.append("")
        if f.get("evidence"):
            lines.append(_evidence_table(f["evidence"]))
            lines.append("")

    if is_netlist:
        lines.append("## 网表判据说明")
        lines.append("")
        lines.append("这四条判据读的是**连接意图**（谁接到谁），不是设计文件：")
        lines.append("")
        lines.append("- N101 单引脚网络：一根线只连一个引脚 = 该引脚悬空（测试点除外，故只告警）")
        lines.append("- N102 电源轨去掉耦：电源网络上看不到跨到 GND 的电容（纯数字电源除外，故只告警）")
        lines.append("- N103 悬空元件：器件放上去了但一个引脚都没接")
        lines.append("- N104 位号重复：同位号出现多次，BOM/贴片必错")
        lines.append("")
        for w in pj.get("warnings") or []:
            lines.append(f"- 网表告警：{w}")
        lines.append("")
        req = gate.get("requirement")
        if req:
            lines.append("## 需求条目")
            lines.append("")
            for r in req.get("power_rails") or []:
                lines.append(f"- 电源轨 {r.get('name')}：{r.get('voltage')}V / {r.get('current_ma')}mA")
            lines.append("")
        lines.append("> 网表判据只覆盖连接关系；封装、坐标、板框这类「画得对不对」不在网表里，需要工程包（fai check）。")
        lines.append("")
        return "\n".join(lines)

    cov = pj.get("coverage") or {}
    lines.append("## 解析覆盖与局限")
    lines.append("")
    lines.append("这份报告只对**实际解析到的数据**负责。本次读到的内容如下：")
    lines.append("")
    lines.append(f"- 源文件 {gate['project'].get('files', 0)} 个，记录 {gate['project'].get('records', 0)} 条")
    comp = gate["project"].get("components") or {}
    net = gate["project"].get("nets") or {}
    lines.append(f"- 器件：原理图 {comp.get('sch', 0)} / PCB {comp.get('pcb', 0)}")
    lines.append(f"- 网名：原理图 {net.get('sch', 0)} / PCB {net.get('pcb', 0)}")
    lines.append(f"- 带封装信息的器件 {cov.get('components_with_footprint', 0)} 个，"
                 f"带坐标的器件 {cov.get('components_with_position', 0)} 个")
    lines.append(f"- 板框：{'已识别' if cov.get('board_outline') else '未识别'}")
    unmapped = cov.get("unmapped_record_types") or []
    if unmapped:
        lines.append(f"- 未被判据使用的记录类型（{len(unmapped)}）：" + "、".join(unmapped))
    warns = gate["project"].get("warnings") or []
    if warns:
        lines.append("- 解析告警：")
        for w in warns:
            lines.append(f"  - {w}")
    lines.append("")
    lines.append(
        "> 未提供网表（netlist）时，涉及连接关系的电气判据会返回「无法判定」而不是「通过」。"
    )
    lines.append("")
    req = gate.get("requirement")
    if req:
        lines.append("## 需求条目")
        lines.append("")
        if req.get("power_rails"):
            lines.append("| 电源轨 | 电压 | 电流(mA) |")
            lines.append("| --- | --- | --- |")
            for r in req["power_rails"]:
                lines.append(f"| {_cell(r.get('name'))} | {_cell(r.get('voltage'))} | {_cell(r.get('current_ma'))} |")
            lines.append("")
        if req.get("must_have"):
            lines.append("| 编号 | 要求 | 优先级 | 关联判据 |")
            lines.append("| --- | --- | --- | --- |")
            for m in req["must_have"]:
                lines.append(
                    f"| {_cell(m.get('id'))} | {_cell(m.get('text'))} | {_cell(m.get('kind'))} | {_cell(m.get('check'))} |"
                )
            lines.append("")
    return "\n".join(lines)


def render_html(gate: dict[str, Any]) -> str:
    t = gate["tally"]
    v = gate["verdict"]
    title = (gate.get("requirement") or {}).get("title") or "未提供需求文件"
    esc = html.escape
    rows = []
    for f in gate["findings"]:
        color = _COLOR.get(f["status"], "#333")
        rows.append(
            "<tr>"
            f"<td class='c'>{esc(f['code'])}</td>"
            f"<td>{esc(f['title'])}</td>"
            f"<td class='c'>{esc(f['group'])}</td>"
            f"<td class='c'>{esc(f['severity'])}</td>"
            f"<td class='c' style='color:{color};font-weight:600'>"
            f"{_SYMBOL.get(f['status'], '?')} {esc(f['label'])}</td>"
            f"<td>{esc(f['detail'])}</td>"
            "</tr>"
        )
    detail_blocks = []
    for f in gate["findings"]:
        if f["status"] == "PASS":
            continue
        color = _COLOR.get(f["status"], "#333")
        ev = ""
        if f.get("evidence"):
            keys: list[str] = []
            for row in f["evidence"]:
                for k in row:
                    if k not in keys:
                        keys.append(k)
            th = "".join(f"<th>{esc(k)}</th>" for k in keys)
            tb = "".join(
                "<tr>" + "".join(f"<td>{esc(str(r.get(k, '—')))}</td>" for k in keys) + "</tr>"
                for r in f["evidence"]
            )
            ev = f"<table class='ev'><tr>{th}</tr>{tb}</table>"
        detail_blocks.append(
            f"<section class='f' style='border-left-color:{color}'>"
            f"<h3 style='color:{color}'>{_SYMBOL.get(f['status'], '?')} {esc(f['code'])} {esc(f['title'])} —— {esc(f['label'])}</h3>"
            f"<p class='d'>{esc(f['detail'])}</p>"
            f"<ul><li><b>判据</b>：{esc(f.get('judge') or '')}</li>"
            f"<li><b>依据</b>：{esc(f.get('source') or '')}</li>"
            f"<li><b>为什么 DRC 抓不到</b>：{esc(f.get('why_not_drc') or '')}</li>"
            + (f"<li><b>建议</b>：{esc(f.get('hint') or '')}</li>" if f.get("hint") else "")
            + f"</ul>{ev}</section>"
        )
    trace = traceability_rows(gate)
    trace_html = ""
    if trace:
        keys = ["需求", "绑定判据", "判据状态", "结论"]
        th = "".join(f"<th>{esc(k)}</th>" for k in keys)
        tb = "".join(
            "<tr>" + "".join(f"<td>{esc(str(r.get(k, '—')))}</td>" for k in keys) + "</tr>" for r in trace
        )
        trace_html = f"<h2>需求对照</h2><table class='ev'><tr>{th}</tr>{tb}</table>"
    cov = gate["project"].get("coverage") or {}
    comp = gate["project"].get("components") or {}
    net = gate["project"].get("nets") or {}
    pj2 = gate["project"]
    if pj2.get("kind") == "netlist":
        cov_rows = (
            f"<tr><td>器件</td><td>{pj2.get('components', 0)}</td></tr>"
            f"<tr><td>网络</td><td>{pj2.get('nets', 0)}</td></tr>"
            f"<tr><td>引脚</td><td>{pj2.get('pins', 0)}</td></tr>"
        )
    else:
        cov_rows = (
            f"<tr><td>器件（原理图 / PCB）</td><td>{comp.get('sch',0)} / {comp.get('pcb',0)}</td></tr>"
            f"<tr><td>网名（原理图 / PCB）</td><td>{net.get('sch',0)} / {net.get('pcb',0)}</td></tr>"
            f"<tr><td>带封装 / 带坐标的器件</td><td>{cov.get('components_with_footprint',0)} / {cov.get('components_with_position',0)}</td></tr>"
            f"<tr><td>板框</td><td>{'已识别' if cov.get('board_outline') else '未识别'}</td></tr>"
            f"<tr><td>未使用的记录类型</td><td>{esc('、'.join(cov.get('unmapped_record_types') or []) or '无')}</td></tr>"
        )
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>FAI 验收报告 · {esc(title)}</title>
<style>
body{{font:15px/1.6 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif;margin:0;padding:32px;background:#f6f8fa;color:#1f2328}}
.wrap{{max-width:960px;margin:0 auto}}
h1{{font-size:22px;margin:0 0 4px}} h2{{font-size:17px;margin:28px 0 10px}}
.meta{{color:#59636e;font-size:13px}}
.badge{{display:inline-block;padding:6px 14px;border-radius:6px;color:#fff;font-weight:700;font-size:15px;margin:14px 0}}
table{{border-collapse:collapse;width:100%;background:#fff;font-size:13.5px}}
th,td{{border:1px solid #d1d9e0;padding:6px 9px;text-align:left;vertical-align:top}}
th{{background:#eef1f4}} td.c{{text-align:center;white-space:nowrap}}
section.f{{background:#fff;border:1px solid #d1d9e0;border-left:4px solid #cf222e;border-radius:6px;padding:12px 16px;margin:12px 0}}
section.f h3{{margin:0 0 6px;font-size:15px}} .d{{margin:0 0 8px;font-weight:600}}
ul{{margin:6px 0;padding-left:20px}} table.ev{{margin-top:8px;font-size:12.5px}}
code{{background:#eef1f4;padding:1px 5px;border-radius:4px}}
</style></head><body><div class="wrap">
<h1>FAI 验收报告 · {esc(title)}</h1>
<div class="meta">{'网表' if gate['project'].get('kind')=='netlist' else '工程'} <code>{esc(gate['project'].get('root', '?'))}</code> · {esc(gate['generated_at'])} · fai {esc(gate['tool']['version'])}</div>
<div class="badge" style="background:{_COLOR.get('FAIL' if v=='BLOCK' else ('UNKNOWN' if v=='NEEDS_REVIEW' else ('WARN' if v=='PASS_WITH_WARNINGS' else 'PASS')), '#333')}">{esc(v)} · {esc(gate['verdict_zh'])}</div>
<div class="meta">不通过 {t.get('FAIL',0)} · 待复核 {t.get('UNKNOWN',0)} · 告警 {t.get('WARN',0)} · 通过 {t.get('PASS',0)}</div>
{trace_html}
<h2>判据结果</h2>
<table><tr><th>编号</th><th>判据</th><th>组</th><th>严重度</th><th>状态</th><th>说明</th></tr>
{''.join(rows)}</table>
<h2>逐条证据</h2>
{''.join(detail_blocks) or '<p>全部通过，无问题项。</p>'}
<h2>{'网表统计' if gate['project'].get('kind')=='netlist' else '解析覆盖与局限'}</h2>
<table>
<tr><th>项</th><th>值</th></tr>
<tr><td>{'网表文件' if gate['project'].get('kind')=='netlist' else '源文件 / 记录'}</td><td>{esc(str(gate['project'].get('file',''))) if gate['project'].get('kind')=='netlist' else str(gate['project'].get('files',0)) + ' / ' + str(gate['project'].get('records',0))}</td></tr>
{cov_rows}
</table>
<p class="meta">{'网表判据只覆盖连接关系；封装、坐标、板框需要工程包（fai check）。' if gate['project'].get('kind')=='netlist' else '未提供网表时，涉及连接关系的电气判据返回「无法判定」而非「通过」。'}</p>
</div></body></html>
"""


def dump_json(gate: dict[str, Any]) -> str:
    return json.dumps(gate, ensure_ascii=False, indent=2)
