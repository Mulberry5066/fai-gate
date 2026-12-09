"""MCP（Model Context Protocol）stdio 服务：把 check / rules / report 交给 Agent 调。

协议（MCP 2024-11-05 的基础子集）：
- JSON-RPC 2.0，一行一条消息（UTF-8）；
- `initialize` → 协议版本 / 能力 / 服务器名；
- `tools/list` → 三个工具；
- `tools/call` → 返回 text 内容，失败时 `isError: true`；
- 通知（没有 id）不回；未知方法回 -32601。

设计原则跟 CLI 一致：**结论与证据来自同一套判据**，MCP 只是换了个入口，
不另写一套规则，也不在服务里做判决以外的推断。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, TextIO

from . import __version__
from . import report as rpt
from .checks import CHECKS, RunContext, run_all
from .eprj3.model import load_project
from .netlist import load_netlist
from .req import load_requirement
from .reqtext import parse_requirement_text

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "fai"

_PATH = {"type": "string", "description": "工程目录 / .eprj3 索引文件 / .net 网表文件"}
_REQ = {"type": "string", "description": "需求文件 req.json 的路径（可选）"}
_REQ_TEXT = {"type": "string", "description": "一句中文需求，如「5V 供电，必须包含 555 定时器」（可选）"}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "check",
        "description": "对嘉立创EDA 工程或 KiCad 网表跑全部判据，返回结论、计数与未通过项清单，并写出 GATE.md/GATE.html",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": _PATH,
                "req": _REQ,
                "req_text": _REQ_TEXT,
                "strict": {"type": "boolean", "description": "把启发式告警按不通过处理"},
                "out": {"type": "string", "description": "报告输出目录（默认 <工程>/fai-report）"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "rules",
        "description": "列出全部判据：编号、判据、依据、为什么 DRC 抓不到",
        "inputSchema": {
            "type": "object",
            "properties": {
                "group": {"type": "string", "description": "只看某一组：A/B/C/D/N（可选）"},
                "md": {"type": "boolean", "description": "输出 markdown 表格"},
            },
        },
    },
    {
        "name": "report",
        "description": "跑判据并只返回报告位置与结论摘要（适合已在 check 里看过明细的调用方）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": _PATH,
                "req": _REQ,
                "req_text": _REQ_TEXT,
                "strict": {"type": "boolean"},
                "out": {"type": "string"},
                "format": {"type": "string", "enum": ["md", "html", "json"], "description": "要回哪一份（默认 md）"},
            },
            "required": ["path"],
        },
    },
]


def _require_path(args: dict[str, Any]) -> Path:
    raw = args.get("path")
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("缺少参数 path")
    p = Path(raw).expanduser()
    if not p.exists():
        raise ValueError(f"路径不存在：{p}")
    return p


def _netlist_file(path: Path) -> Path | None:
    """判断这份输入是不是网表。目录里没有工程文件、但有一份 .net 时，按网表处理。"""
    if path.is_file():
        return path if path.suffix.lower() == ".net" else None
    if path.is_dir():
        has_project = any(path.glob("*.eprj3")) or any(path.glob("*.epro2"))
        if has_project:
            return None
        nets = sorted(path.glob("*.net"))
        if len(nets) == 1:
            return nets[0]
    return None


def _build_gate(args: dict[str, Any]) -> tuple[dict[str, Any], Path]:
    """跑判据，返回 (gate, 默认报告目录)。工程与网表共用这一份。"""
    path = _require_path(args)
    strict = bool(args.get("strict", False))
    req_path = args.get("req")
    req_text = args.get("req_text")
    if req_path and req_text:
        raise ValueError("req 与 req_text 只能给一个")

    net_file = _netlist_file(path)
    if net_file is not None:
        net = load_netlist(net_file)
        findings = run_all(RunContext(None, netlist=net, strict=strict))
        gate = rpt.build_gate(net.summary(), findings, version=__version__, strict=strict)
        default_out = net_file.parent / "fai-report"
    else:
        proj = load_project(path)
        req = None
        if req_text:
            parsed = parse_requirement_text(str(req_text))
            req = parsed.to_requirement()
        elif req_path:
            req = load_requirement(str(req_path))
        findings = run_all(RunContext(project=proj, req=req, strict=strict))
        gate = rpt.build_gate(
            proj.summary(), findings, requirement=req.to_dict() if req else None,
            version=__version__, strict=strict,
        )
        default_out = proj.root / "fai-report"

    out_dir = Path(args["out"]) if args.get("out") else default_out
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "gate.json").write_text(rpt.dump_json(gate), encoding="utf-8")
    (out_dir / "GATE.md").write_text(rpt.render_markdown(gate), encoding="utf-8")
    (out_dir / "GATE.html").write_text(rpt.render_html(gate), encoding="utf-8")
    return gate, out_dir


def _exit_code(gate: dict[str, Any]) -> int:
    return {"PASS": 0, "PASS_WITH_WARNINGS": 0, "BLOCK": 1, "NEEDS_REVIEW": 2}.get(gate["verdict"], 3)


def _summary_text(gate: dict[str, Any], out_dir: Path, *, verbose: bool = False) -> str:
    t = gate["tally"]
    lines = [
        f"结论：{gate['verdict']}（{gate['verdict_zh']}），CLI 退出码 {_exit_code(gate)}",
        f"计数：不通过 {t.get('FAIL', 0)} / 告警 {t.get('WARN', 0)} / 通过 {t.get('PASS', 0)} / 待复核 {t.get('UNKNOWN', 0)}",
        f"报告：{out_dir / 'GATE.md'}",
        f"        {out_dir / 'GATE.html'}",
    ]
    bad = [f for f in gate["findings"] if f["status"] in {"FAIL", "WARN", "UNKNOWN"} or verbose]
    if bad:
        lines.append("")
        for f in bad[:20]:
            ev = f.get("evidence") or []
            first = ev[0].get("detail", "") if ev and isinstance(ev[0], dict) else ""
            lines.append(f"- {f['status']} {f['code']}（{f['title']}）：{f['detail']}{('｜证据：' + first) if first else ''}")
        if len(bad) > 20:
            lines.append(f"…另有 {len(bad) - 20} 条未列出（见报告）")
    return "\n".join(lines)


def _tool_check(args: dict[str, Any]) -> str:
    gate, out = _build_gate(args)
    return _summary_text(gate, out, verbose=False)


def _tool_rules(args: dict[str, Any]) -> str:
    group = str(args.get("group") or "").strip().upper()
    checks = [c for c in CHECKS if not group or c.group.upper() == group or c.code.upper().startswith(group)]
    if not checks:
        raise ValueError(f"没有 {group} 组的判据（可选 A/B/C/D/N 或 网表）")
    if args.get("md"):
        rows = ["| 编号 | 判据 | 组 | 严重度 | 判据定义 | 依据 | 为什么 DRC 抓不到 |",
                "| --- | --- | --- | --- | --- | --- | --- |"]
        rows += [f"| {c.code} | {c.title} | {c.group} | {c.severity} | {c.judge} | {c.source} | {c.why_not_drc} |"
                 for c in checks]
        return "\n".join(rows)
    out: list[str] = []
    for c in checks:
        out += [
            f"{c.code}  {c.title}  [{c.group}/{c.severity}]",
            f"    判据：{c.judge}",
            f"    依据：{c.source}",
            f"    差异：{c.why_not_drc}",
            "",
        ]
    out.append(f"共 {len(checks)} 条判据。")
    return "\n".join(out)


def _tool_report(args: dict[str, Any]) -> str:
    gate, out = _build_gate(args)
    fmt = str(args.get("format") or "md").lower()
    names = {"md": "GATE.md", "html": "GATE.html", "json": "gate.json"}
    if fmt not in names:
        raise ValueError("format 只能是 md / html / json")
    t = gate["tally"]
    return (
        f"结论：{gate['verdict']}（{gate['verdict_zh']}）\n"
        f"计数：不通过 {t.get('FAIL', 0)} / 告警 {t.get('WARN', 0)} / 通过 {t.get('PASS', 0)} / 待复核 {t.get('UNKNOWN', 0)}\n"
        f"报告：{out / names[fmt]}"
    )


_HANDLERS = {"check": _tool_check, "rules": _tool_rules, "report": _tool_report}


def handle(msg: dict[str, Any]) -> dict[str, Any] | None:
    """处理一条 JSON-RPC 消息；通知返回 None。"""
    method = msg.get("method")
    rid = msg.get("id")
    if rid is None:
        return None
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": rid, "result": {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME, "version": __version__},
        }}
    if method in {"resources/list", "resources/templates/list"}:
        return {"jsonrpc": "2.0", "id": rid, "result": {"resources": []}}
    if method == "prompts/list":
        return {"jsonrpc": "2.0", "id": rid, "result": {"prompts": []}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": rid, "result": {}}
    if method == "tools/call":
        params = msg.get("params") or {}
        name = params.get("name")
        fn = _HANDLERS.get(str(name))
        if fn is None:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": f"未知工具：{name}"}}
        try:
            text = fn(params.get("arguments") or {})
            return {"jsonrpc": "2.0", "id": rid,
                    "result": {"content": [{"type": "text", "text": text}], "isError": False}}
        except Exception as exc:  # 工具失败要报回去，不能让服务崩
            return {"jsonrpc": "2.0", "id": rid,
                    "result": {"content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}], "isError": True}}
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"未知方法：{method}"}}


def serve(stdin: TextIO | None = None, stdout: TextIO | None = None) -> int:
    """stdio 主循环。每一行一条消息；读到 EOF 就退出。"""
    ins = stdin or sys.stdin
    outs = stdout or sys.stdout
    for line in ins:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            outs.write(json.dumps({"jsonrpc": "2.0", "id": None,
                                   "error": {"code": -32700, "message": "不是合法 JSON"}},
                                  ensure_ascii=False) + "\n")
            outs.flush()
            continue
        resp = handle(msg if isinstance(msg, dict) else {})
        if resp is not None:
            outs.write(json.dumps(resp, ensure_ascii=False) + "\n")
            outs.flush()
    return 0
