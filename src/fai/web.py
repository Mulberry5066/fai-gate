"""FAI — 本地网页界面（只用标准库，不引入任何依赖）。

给不习惯敲命令的人一个入口：把工程包拖进浏览器，或者贴一个本机路径，
点一下就能看到结论、每条判据的证据，以及可以下载的三份报告。

设计上守两条：
  * 只监听 127.0.0.1，不对外开端口；
  * 与命令行**同源**：这里跑的仍然是 run_all + build_gate，网页不另写一套判断。
"""

from __future__ import annotations

import json
import tempfile
import threading
import uuid
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from . import __version__
from . import report as rpt
from .checks import CHECKS, RunContext, run_all
from .eprj3.model import find_project_roots, load_project
from .netlist import NetlistError, load_netlist

PROG = "fai"
HOST = "127.0.0.1"
DEFAULT_PORT = 8765

_UI = Path(__file__).with_name("webui.html")

# 演示用的内置案例：源码运行时用 cases/，pip 装出来的包用 fai/demo/ 里的扁平副本
_REPO = Path(__file__).resolve().parents[2]
_PKG_DEMO = Path(__file__).with_name("demo")


def _demo_case(which: str) -> Path | None:
    if which == "clean":
        candidates = [_REPO / "cases" / "01_clean_555", _PKG_DEMO / "clean"]
    elif which == "broken":
        candidates = [_REPO / "cases" / "03_broken_batch", _PKG_DEMO / "broken"]
    else:
        return None
    for item in candidates:
        if item.is_dir():
            return item
    return None

_RUNS: dict[str, dict[str, Any]] = {}
_LOCK = threading.Lock()


def _json_bytes(payload: Any) -> bytes:
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def _gate_for(
    path: Path,
    req_text: str | None,
    strict: bool,
    req_file: Path | None = None,
) -> dict[str, Any]:
    """跑一次判据，返回 gate 字典（与命令行同一套函数）。"""
    from .req import load_requirement
    from .reqtext import parse_requirement_text

    req = None
    warnings: list[str] = []
    if req_file is not None:
        req = load_requirement(req_file)
        warnings = list(getattr(req, "warnings", []) or [])
    elif req_text and req_text.strip():
        req, warnings = parse_requirement_text(req_text)

    if path.suffix.lower() == ".net":
        nl = load_netlist(path)
        ctx = RunContext(project=None, netlist=nl, strict=strict)
        summary = nl.summary()
        out_dir = path.parent / "fai-report"
    else:
        roots = find_project_roots(path)
        proj = load_project(roots[0])
        ctx = RunContext(project=proj, req=req, strict=strict)
        summary = proj.summary()
        out_dir = proj.root / "fai-report"

    findings = run_all(ctx)
    gate = rpt.build_gate(
        summary,
        findings,
        requirement=req.to_dict() if req else None,
        version=__version__,
        strict=strict,
    )
    if warnings:
        gate["req_warnings"] = warnings

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "gate.json").write_text(rpt.dump_json(gate), encoding="utf-8")
    (out_dir / "GATE.md").write_text(rpt.render_markdown(gate), encoding="utf-8")
    (out_dir / "GATE.html").write_text(rpt.render_html(gate), encoding="utf-8")
    gate["_out_dir"] = str(out_dir)
    return gate


class _Handler(BaseHTTPRequestHandler):
    server_version = f"fai/{__version__}"

    # ---------- 工具 ----------
    def _send(self, status: int, body: bytes, ctype: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, payload: Any) -> None:
        self._send(status, _json_bytes(payload), "application/json; charset=utf-8")

    def log_message(self, fmt: str, *args: Any) -> None:  # 安静点，别把终端刷满
        return

    # ---------- 路由 ----------
    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            try:
                self._send(HTTPStatus.OK, _UI.read_bytes(), "text/html; charset=utf-8")
            except OSError:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "缺少 webui.html"})
            return
        if path == "/api/meta":
            self._send_json(
                HTTPStatus.OK,
                {
                    "name": "FAI 过闸",
                    "version": __version__,
                    "rules": len(CHECKS),
                    "demo": {
                        name: str(path)
                        for name in ("clean", "broken")
                        if (path := _demo_case(name)) is not None
                    },
                },
            )
            return
        if path == "/api/rules":
            self._send_json(
                HTTPStatus.OK,
                {
                    "rules": [
                        {
                            "code": c.code,
                            "title": c.title,
                            "group": c.group,
                            "severity": c.severity,
                            "judge": c.judge,
                            "source": c.source,
                            "why_not_drc": c.why_not_drc,
                        }
                        for c in CHECKS
                    ]
                },
            )
            return
        if path == "/api/runs":
            with _LOCK:
                runs = [dict(v["meta"]) for v in _RUNS.values()]
            runs.sort(key=lambda r: r.get("at", ""), reverse=True)
            self._send_json(HTTPStatus.OK, {"runs": runs[:30]})
            return
        if path.startswith("/api/run/"):
            token = path.rsplit("/", 1)[-1]
            with _LOCK:
                run = _RUNS.get(token)
            if run is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "记录不存在"})
                return
            self._send_json(HTTPStatus.OK, run["gate"])
            return
        if path.startswith("/r/"):
            parts = path.split("/")  # ['', 'r', token, 'GATE.md']
            if len(parts) == 4:
                token, name = parts[2], parts[3]
                run = _RUNS.get(token)
                out = run["out"] if run else None
                if out is not None and name in ("GATE.md", "GATE.html", "gate.json"):
                    target = out / name
                    if target.exists():
                        ctype = {
                            "GATE.md": "text/markdown; charset=utf-8",
                            "GATE.html": "text/html; charset=utf-8",
                            "gate.json": "application/json; charset=utf-8",
                        }[name]
                        self._send(HTTPStatus.OK, target.read_bytes(), ctype)
                        return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "报告不存在或已过期"})
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": "没有这个地址"})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        body = self.rfile.read(length) if length else b""

        if path == "/api/check":
            filename = unquote(self.headers.get("X-Filename", "") or "")
            req_text = unquote(self.headers.get("X-Req-Text", "") or "") or None
            strict = self.headers.get("X-Strict", "0") == "1"
            self._handle_upload(filename, body, req_text, strict)
            return
        if path == "/api/demo":
            try:
                which = json.loads(body.decode("utf-8") or "{}").get("case", "clean")
            except (ValueError, UnicodeDecodeError):
                which = "clean"
            target = _demo_case(which)
            if target is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "内置案例不在本机"})
                return
            case_req = target / "req.json"
            self._run_and_reply(target, None, False, case_req if case_req.exists() else None)
            return
        if path == "/api/local":
            try:
                data = json.loads(body.decode("utf-8") or "{}")
            except (ValueError, UnicodeDecodeError):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "请求不是合法 JSON"})
                return
            raw = (data.get("path") or "").strip().strip('"')
            if not raw:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "路径为空"})
                return
            target = Path(raw).expanduser()
            if not target.exists():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"找不到：{target}"})
                return
            self._run_and_reply(target, data.get("req_text"), bool(data.get("strict")))
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": "没有这个地址"})

    # ---------- 业务 ----------
    def _handle_upload(
        self, filename: str, body: bytes, req_text: str | None, strict: bool
    ) -> None:
        if not filename:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "缺少文件名"})
            return
        if not body:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "文件是空的"})
            return
        keep = Path(filename).name or "upload"
        tmp = Path(tempfile.mkdtemp(prefix="fai-web-")) / keep
        tmp.write_bytes(body)
        self._run_and_reply(tmp, req_text, strict)

    def _run_and_reply(
        self,
        target: Path,
        req_text: str | None,
        strict: bool,
        req_file: Path | None = None,
    ) -> None:
        try:
            gate = _gate_for(target, req_text, strict, req_file)
        except (FileNotFoundError, OSError, ValueError, NetlistError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"{type(exc).__name__}：{exc}"})
            return
        except Exception as exc:  # 兜底：别让网页挂掉
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"{type(exc).__name__}：{exc}"})
            return

        out_dir = Path(gate.pop("_out_dir", ""))
        gate["trace"] = rpt.traceability_rows(gate)
        token = uuid.uuid4().hex
        meta = {
            "token": token,
            "file": str(target.name if target.is_file() else target.name),
            "at": gate.get("generated_at", ""),
            "verdict": gate["verdict"],
            "verdict_zh": gate["verdict_zh"],
            "tally": gate["tally"],
            "strict": bool(gate.get("strict")),
        }
        with _LOCK:
            _RUNS[token] = {"out": out_dir, "gate": gate, "meta": meta}
            if len(_RUNS) > 30:  # 只留最近 30 次
                for k in list(_RUNS)[: len(_RUNS) - 30]:
                    _RUNS.pop(k, None)
        gate["report"] = {
            "token": token,
            "md": f"/r/{token}/GATE.md",
            "html": f"/r/{token}/GATE.html",
            "json": f"/r/{token}/gate.json",
        }
        gate["project"]["root"] = str(target)
        gate["run"] = meta
        self._send_json(HTTPStatus.OK, gate)


def serve(
    host: str = HOST,
    port: int = DEFAULT_PORT,
    open_browser: bool = True,
) -> ThreadingHTTPServer:
    """起一个本地服务；返回 server，调用方负责 serve_forever / shutdown。"""
    httpd = ThreadingHTTPServer((host, port), _Handler)
    url = f"http://{host}:{port}/"
    print(f"FAI 网页界面：{url}")
    print("（Ctrl+C 退出；只监听本机，不对外开端口）")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    return httpd
