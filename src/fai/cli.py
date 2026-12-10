"""FAI — 命令行。

子命令：
    check    对一个 .eprj3 工程跑全部判据，产出 gate.json / GATE.md / GATE.html
    rules    列出所有判据及其依据（评审可直接拿这张表核对）
    types    打印工程里每种记录类型的出现次数与字段名（适配真实工程用）
    inspect  打印工程解析概况（JSON）
    req      把一句中文需求拆成 req.json（只翻译，不判决）
    serve    启动本地网页界面（拖工程包出验收单）
    version

退出码（给 CI 用）：
    0  通过 / 通过但有告警
    1  不通过（BLOCK）
    2  待复核（存在无法判定项，信息不足）
    3  工具或输入错误
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Sequence

from . import __version__
from . import report as rpt
from .checks import CHECKS, RunContext, run_all
from .eprj3.model import find_project_roots, load_project
from .eprj3.reader import parse_file, read_bundle
from .netlist import NetlistError, load_netlist
from .reqtext import parse_requirement_text
from .req import load_requirement

PROG = "fai"
EXIT_PASS = 0
EXIT_BLOCK = 1
EXIT_REVIEW = 2
EXIT_ERROR = 3

_VERDICT_EXIT = {
    rpt.VERDICT_PASS: EXIT_PASS,
    rpt.VERDICT_WARN: EXIT_PASS,
    rpt.VERDICT_REVIEW: EXIT_REVIEW,
    rpt.VERDICT_BLOCK: EXIT_BLOCK,
}

_SYMBOL = {"PASS": "✓", "FAIL": "✗", "WARN": "!", "UNKNOWN": "?"}
# Windows 控制台常是 GBK（cp936），✓/✗ 编不出来会直接抛 UnicodeEncodeError。
# 文件里继续写 Unicode，终端上按能力降级 —— 宁可显示 X，也不能崩。
_UTF8_CONSOLE = "utf-8" in (sys.stdout.encoding or "").lower()
_MARK = {
    "PASS": "✓" if _UTF8_CONSOLE else "OK",
    "FAIL": "✗" if _UTF8_CONSOLE else "X",
    "WARN": "!",
    "UNKNOWN": "?",
}


def _console_safe() -> None:
    """把终端流设成「编不出来的字替换掉」，而不是抛异常。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
_ANSI = {"PASS": "\033[32m", "FAIL": "\033[31m", "WARN": "\033[33m", "UNKNOWN": "\033[90m"}
_RESET = "\033[0m"


def _color_on(stream: Any) -> bool:
    try:
        return bool(getattr(stream, "isatty", lambda: False)())
    except Exception:
        return False


def _cmd_check(args: argparse.Namespace) -> int:
    try:
        proj = load_project(args.project)
    except (FileNotFoundError, ValueError, OSError) as exc:
        print(f"[fai] 无法加载工程：{exc}", file=sys.stderr)
        return EXIT_ERROR

    req = None
    if getattr(args, "req_text", None) and args.req:
        print("[fai] --req 与 --req-text 只能给一个", file=sys.stderr)
        return EXIT_ERROR
    if getattr(args, "req_text", None):
        parsed = parse_requirement_text(args.req_text)
        req = parsed.to_requirement()
        print(f"[fai] 需求由中文拆出：{len(req.power_rails)} 条电源轨 / {len(req.must_have)} 条其它要求（只翻译，不判决）",
              file=sys.stderr)
        for w in parsed.warnings:
            print(f"[fai] 需求告警：{w}", file=sys.stderr)
    if args.req:
        try:
            req = load_requirement(args.req)
        except (OSError, ValueError) as exc:
            print(f"[fai] 无法读取需求文件：{exc}", file=sys.stderr)
            return EXIT_ERROR
        for w in req.warnings:
            print(f"[fai] 需求告警：{w}", file=sys.stderr)

    ctx = RunContext(project=proj, req=req, strict=args.strict)
    findings = run_all(ctx)
    gate = rpt.build_gate(
        proj.summary(),
        findings,
        requirement=req.to_dict() if req else None,
        version=__version__,
        strict=args.strict,
    )

    out_dir = Path(args.out) if args.out else proj.root / "fai-report"
    _emit_gate(gate, out_dir, args.quiet, args.verbose)
    if getattr(args, "open", False):
        _open_report(out_dir / "GATE.html")

    if args.json:
        print(rpt.dump_json(gate))

    return _VERDICT_EXIT.get(gate["verdict"], EXIT_ERROR)


def _open_report(page: Path) -> None:
    """跑完顺手把报告用默认浏览器打开（--open；打不开就算了，不影响退出码）。"""
    try:
        import webbrowser

        webbrowser.open(page.resolve().as_uri())
    except Exception:  # noqa: BLE001 - 打不开浏览器不是判定失败
        pass


def _emit_gate(gate: dict[str, Any], out_dir: Path, quiet: bool, verbose: bool) -> None:
    """把 gate 写成三份报告并打到终端。check 与 netlist 共用这一份。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "gate.json").write_text(rpt.dump_json(gate), encoding="utf-8")
    (out_dir / "GATE.md").write_text(rpt.render_markdown(gate), encoding="utf-8")
    (out_dir / "GATE.html").write_text(rpt.render_html(gate), encoding="utf-8")

    if not quiet:
        use_color = _color_on(sys.stdout)
        pj = gate["project"]
        if pj.get("kind") == "netlist":
            print()
            print(f"FAI 网表验收 · {pj.get('file', '?')}")
            print(f"来源：{pj.get('root', '?')}")
        else:
            title = (gate.get("requirement") or {}).get("title") or "（未提供需求文件）"
            print()
            print(f"FAI 验收 · {title}")
            print(f"工程：{pj['root']}")
        t = gate["tally"]
        print(
            f"结论：{gate['verdict']} —— {gate['verdict_zh']}   "
            f"（不通过 {t.get('FAIL',0)} · 待复核 {t.get('UNKNOWN',0)} · "
            f"告警 {t.get('WARN',0)} · 通过 {t.get('PASS',0)}）"
        )
        print("-" * 72)
        shown = 0
        for f in gate["findings"]:
            if f["status"] == "PASS" and not verbose:
                continue
            sym = _MARK.get(f["status"], "?")
            line = f"  {sym} {f['code']}  {f['title']}  ——  {f['detail']}"
            if use_color:
                line = _ANSI.get(f["status"], "") + line + _RESET
            print(line)
            shown += 1
        if shown == 0:
            print(f"  {_MARK['PASS']} 全部 {len(gate['findings'])} 条判据通过")
        print("-" * 72)
        print(f"报告：{out_dir / 'GATE.md'}")
        print(f"      {out_dir / 'GATE.html'}")
        print(f"      {out_dir / 'gate.json'}")


def _cmd_netlist(args: argparse.Namespace) -> int:
    try:
        nl = load_netlist(args.netlist)
    except NetlistError as exc:
        print(f"[fai] 无法读取网表：{exc}", file=sys.stderr)
        return EXIT_ERROR
    except OSError as exc:
        print(f"[fai] 无法读取网表：{exc}", file=sys.stderr)
        return EXIT_ERROR

    for w in nl.warnings:
        print(f"[fai] 网表告警：{w}", file=sys.stderr)

    ctx = RunContext(project=None, netlist=nl, strict=args.strict)
    findings = run_all(ctx)
    gate = rpt.build_gate(nl.summary(), findings, version=__version__, strict=args.strict)

    out_dir = Path(args.out) if args.out else Path(nl.path.parent) / "fai-report"
    _emit_gate(gate, out_dir, args.quiet, args.verbose)
    if getattr(args, "open", False):
        _open_report(out_dir / "GATE.html")
    if args.json:
        print(rpt.dump_json(gate))
    return _VERDICT_EXIT.get(gate["verdict"], EXIT_ERROR)


def _cmd_rules(args: argparse.Namespace) -> int:
    if args.md:
        print("| 编号 | 判据 | 组 | 严重度 | 判据定义 | 依据 | 为什么 DRC 抓不到 |")
        print("| --- | --- | --- | --- | --- | --- | --- |")
        for c in CHECKS:
            print(
                f"| {c.code} | {c.title} | {c.group} | {c.severity} | {c.judge} | {c.source} | {c.why_not_drc} |"
            )
        return EXIT_PASS
    brief = getattr(args, "brief", False)
    for c in CHECKS:
        if brief:
            print(f"{c.code}  {c.title}  [{c.group}/{c.severity}]  {c.judge}")
            continue
        print(f"{c.code}  {c.title}  [{c.group}/{c.severity}]")
        print(f"    判据：{c.judge}")
        print(f"    依据：{c.source}")
        print(f"    差异：{c.why_not_drc}")
        print()
    print(f"共 {len(CHECKS)} 条判据。")
    return EXIT_PASS


def _cmd_types(args: argparse.Namespace) -> int:
    root = Path(args.project)
    try:
        roots = find_project_roots(root)
    except (FileNotFoundError, OSError) as exc:
        print(f"[fai] {exc}", file=sys.stderr)
        return EXIT_ERROR
    root = roots[0]
    units: list[tuple[str, list, list[str]]] = []
    if root.is_file():
        records, warns = read_bundle(root)
        units.append((root.name, records, warns))
    else:
        files: list[Path] = []
        for pat in ("**/*.esch2", "**/*.epcb2", "**/*.epan2"):
            files.extend(root.glob(pat))
        for f in sorted(files):
            records, warns = parse_file(f, strict=False)
            rel = str(f.relative_to(root)).replace("\\", "/")
            units.append((rel, records, warns))
    if not units:
        print(f"[fai] {root} 下没有 .esch2/.epcb2/.epan2 文件", file=sys.stderr)
        return EXIT_ERROR
    total = 0
    for rel, records, warns in units:
        print(f"\n{rel}  —  {len(records)} 条记录")
        for w in warns:
            print(f"  ! {w}")
        if not records:
            continue
        total += len(records)
        counts = Counter(r.type for r in records)
        keys: dict[str, list[str]] = defaultdict(list)
        docs: dict[str, int] = Counter(r.doc_type for r in records if r.doc_type)
        for r in records:
            for k in r.payload:
                if k not in keys[r.type]:
                    keys[r.type].append(k)
        for rtype, n in counts.most_common():
            print(f"  {rtype:<24} {n:>6}   keys: {', '.join(keys[rtype][:12])}")
        if docs:
            print(f"  DOCHEAD 段类型：{', '.join(f'{k}×{v}' for k, v in docs.items())}")
    print(f"\n合计 {len(units)} 个文件 / {total} 条记录")
    return EXIT_PASS


def _cmd_inspect(args: argparse.Namespace) -> int:
    try:
        proj = load_project(args.project)
    except (FileNotFoundError, ValueError, OSError) as exc:
        print(f"[fai] 无法加载工程：{exc}", file=sys.stderr)
        return EXIT_ERROR
    print(json.dumps(proj.summary(), ensure_ascii=False, indent=2))
    return EXIT_PASS


def _cmd_version(args: argparse.Namespace) -> int:
    print(f"{PROG} {__version__}  (schema {rpt.SCHEMA}, {len(CHECKS)} 条判据)")
    return EXIT_PASS


def _cmd_req(args: argparse.Namespace) -> int:
    if bool(args.text) == bool(args.file):
        print("[fai] 需要且只需要一个输入：--text 或 --file", file=sys.stderr)
        return EXIT_ERROR
    text = Path(args.file).read_text(encoding="utf-8") if args.file else args.text
    parsed = parse_requirement_text(text, title=args.title or "")
    data = parsed.to_requirement().to_dict()
    body = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(body, encoding="utf-8")
        print(f"[fai] 需求已写入 {out}")
    else:
        print(body, end="")
    for w in parsed.warnings:
        print(f"  ! {w}", file=sys.stderr)
    print(
        f"[fai] 识别 {len(data['power_rails'])} 条电源轨 / {len(data['must_have'])} 条其它要求"
        f"（{parsed.sentences} 句）",
        file=sys.stderr,
    )
    return EXIT_PASS


def _cmd_mcp(args: argparse.Namespace) -> int:
    """MCP stdio 服务：把 check / rules / report 暴露给 Agent。"""
    from .mcp import serve
    return serve()


def _cmd_demo(args: argparse.Namespace) -> int:
    """一条命令跑完两套合成夹具：干净的应通过、有缺陷的应被拦下。

    评审 / 第一次上手的人不需要准备工程包，装完就能看到「结论 + 证据」长什么样。
    """
    assets = Path(__file__).resolve().parent / "demo"
    if not assets.exists():
        print("[fai] 安装包缺少 demo 夹具（pip 安装不完整？）", file=sys.stderr)
        return EXIT_ERROR
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)

    cases = [
        ("clean", "干净基线", "PASS"),
        ("broken", "缺陷合集", "BLOCK"),
    ]
    rows: list[tuple[str, str, dict[str, int], Path]] = []
    ok = True
    for folder, label, want in cases:
        target = out / folder
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(assets / folder, target)
        try:
            proj = load_project(target)
            req = load_requirement(target / "req.json")
        except (OSError, ValueError) as exc:
            print(f"[fai] demo 夹具加载失败：{exc}", file=sys.stderr)
            return EXIT_ERROR
        gate = rpt.build_gate(
            proj.summary(),
            run_all(RunContext(project=proj, req=req, strict=args.strict)),
            requirement=req.to_dict(),
            version=__version__,
            strict=args.strict,
        )
        report_dir = target / "fai-report"
        _emit_gate(gate, report_dir, quiet=True, verbose=False)
        counts = {s: sum(1 for f in gate["findings"] if f["status"] == s) for s in ("FAIL", "WARN", "UNKNOWN")}
        rows.append((label, gate["verdict"], counts, report_dir))
        if gate["verdict"] != want:
            ok = False

    print()
    print("FAI demo · 两套合成夹具")
    print(f"输出目录：{out}")
    print()
    for label, verdict, counts, report_dir in rows:
        print(
            f"  {label:<6} {verdict:<20} 不通过 {counts['FAIL']} · 告警 {counts['WARN']} · 待复核 {counts['UNKNOWN']}"
        )
        print(f"         报告：{report_dir / 'GATE.html'}")
    print()
    if ok:
        print("两种结论都符合预期：干净工程放行、缺陷工程被拦。")
        if getattr(args, "open", False):
            blocked = next((r for r in rows if r[1] == "BLOCK"), rows[-1])
            _open_report(blocked[3] / "GATE.html")
        print("下一步：`fai serve` 打开网页版，或 `fai check <你的工程> --req-text \"3.3V 供电，带 I2C\"` 跑自己的板子。")
        return EXIT_PASS
    print("[fai] demo 结论与预期不符 —— 这本身是个 bug，请把输出贴到 issue。", file=sys.stderr)
    return EXIT_ERROR


def _cmd_serve(args: argparse.Namespace) -> int:
    """本地网页界面：拖工程包出验收单（只在 127.0.0.1 上跑）。"""
    from .web import serve as web_serve

    httpd = web_serve(port=args.port, open_browser=not args.no_open)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[fai] 已退出")
    finally:
        httpd.server_close()
    return EXIT_PASS


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog=PROG, description="FAI — AI 硬件验收台：一张带证据的验收单")
    p.add_argument("--version", action="version", version=f"{PROG} {__version__}")
    sub = p.add_subparsers(dest="cmd")

    pc = sub.add_parser("check", help="对 .eprj3 工程跑全部判据并出报告")
    pc.add_argument("project", help=".eprj3 工程目录，或 .eprj3 索引文件")
    pc.add_argument("--req", help="需求文件 req.json")
    pc.add_argument("--req-text", help="直接用一句中文需求（内部走 fai req 的解析，只翻译不判决）")
    pc.add_argument("--out", help="报告输出目录（默认 <工程>/fai-report）")
    pc.add_argument("--strict", action="store_true", help="把启发式告警按不通过处理")
    pc.add_argument("--json", action="store_true", help="额外把 gate.json 打到 stdout")
    pc.add_argument("--verbose", "-v", action="store_true", help="连通过的判据也打印")
    pc.add_argument("--quiet", "-q", action="store_true", help="只写报告，不打印")
    pc.add_argument("--open", action="store_true", help="跑完用浏览器打开 GATE.html")
    pc.set_defaults(fn=_cmd_check)

    pr = sub.add_parser("rules", help="列出所有判据与依据")
    pr.add_argument("--md", action="store_true", help="输出 markdown 表格")
    pr.add_argument("--brief", action="store_true", help="每条判据一行（录屏、速查用）")
    pr.set_defaults(fn=_cmd_rules)

    pt = sub.add_parser("types", help="打印记录类型统计（适配真实工程用）")
    pt.add_argument("project", help=".eprj3 工程目录")
    pt.set_defaults(fn=_cmd_types)

    pi = sub.add_parser("inspect", help="打印解析概况")
    pi.add_argument("project", help=".eprj3 工程目录")
    pi.set_defaults(fn=_cmd_inspect)

    pn = sub.add_parser("netlist", help="对 KiCad 网表跑连接意图判据（N 组）")
    pn.add_argument("netlist", help="KiCad 导出的 .net 网表文件")
    pn.add_argument("--strict", action="store_true", help="把启发式告警升级为不通过")
    pn.add_argument("--out", help="报告输出目录（默认放网表同级的 fai-report/）")
    pn.add_argument("--json", action="store_true", help="把 gate.json 打到 stdout")
    pn.add_argument("--quiet", action="store_true", help="不打印终端结论")
    pn.add_argument("--verbose", action="store_true", help="连同通过的判据一起列出")
    pn.add_argument("--open", action="store_true", help="跑完用浏览器打开 GATE.html")
    pn.set_defaults(fn=_cmd_netlist)

    pq = sub.add_parser("req", help="把一句中文需求拆成 req.json（只翻译，不判决）")
    pq.add_argument("--text", help="中文需求原文")
    pq.add_argument("--file", help="需求文本文件（UTF-8）")
    pq.add_argument("--title", help="需求标题")
    pq.add_argument("--out", help="输出 req.json 路径（默认打印到 stdout）")
    pq.set_defaults(fn=_cmd_req)

    pd = sub.add_parser("demo", help="一条命令跑两套内置夹具（干净通过 / 缺陷被拦）")
    pd.add_argument("--out", default="fai-demo", help="输出目录（默认 ./fai-demo）")
    pd.add_argument("--strict", action="store_true", help="把启发式告警按不通过处理")
    pd.add_argument("--open", action="store_true", help="跑完用浏览器打开「缺陷合集」的报告")
    pd.set_defaults(fn=_cmd_demo)

    pm = sub.add_parser("mcp", help="以 MCP stdio 服务运行（给 Agent 调 check/rules/report）")
    pm.set_defaults(fn=_cmd_mcp)

    ps = sub.add_parser("serve", help="启动本地网页界面（拖文件出验收单）")
    ps.add_argument("--port", type=int, default=8765, help="端口（默认 8765）")
    ps.add_argument("--no-open", action="store_true", help="不自动打开浏览器")
    ps.set_defaults(fn=_cmd_serve)

    pv = sub.add_parser("version", help="版本信息")
    pv.set_defaults(fn=_cmd_version)
    return p


def main(argv: Sequence[str] | None = None) -> int:
    _console_safe()
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if not getattr(args, "fn", None):
        parser.print_help()
        return EXIT_ERROR
    try:
        return int(args.fn(args))
    except BrokenPipeError:
        return EXIT_PASS
    except KeyboardInterrupt:
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
