"""FAI — 判据契约。

一条判据 = 一个确定性的函数 + 一段必须写清楚的元信息。
元信息里的 judge / source / why_not_drc 三个字段不是装饰：
  - judge       ：判据的一句话定义，写进报告，让评审能独立判断合不合理；
  - source      ：依据出处（IPC 条款 / 嘉立创公开工艺能力 / 器件手册），没有出处不许写判据；
  - why_not_drc ：为什么 EDA 自带的 DRC 抓不到 —— 这是 FAI 存在的理由。

判据函数返回 Result，**不是** Finding；code/title/judge/source 由 runner 补上，
避免每条判据重复抄元信息。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

PASS = "PASS"
FAIL = "FAIL"
WARN = "WARN"
UNKNOWN = "UNKNOWN"

STATUS_ORDER = {FAIL: 0, UNKNOWN: 1, WARN: 2, PASS: 3}
STATUS_LABEL_ZH = {PASS: "通过", FAIL: "不通过", WARN: "告警", UNKNOWN: "无法判定"}

SEVERITY_FATAL = "fatal"      # 不可制造 / 必然失败
SEVERITY_MAJOR = "major"      # 高概率返工
SEVERITY_MINOR = "minor"      # 规范性问题


@dataclass
class Result:
    status: str
    detail: str = ""
    evidence: list[dict[str, Any]] = field(default_factory=list)
    hint: str = ""            # 修复建议，一句话
    samples_omitted: int = 0  # 证据截断时保留被省略的条数，报告里要写出来

    @staticmethod
    def ok(detail: str = "", evidence: list[dict[str, Any]] | None = None) -> "Result":
        return Result(PASS, detail, evidence or [])

    @staticmethod
    def bad(detail: str, evidence: list[dict[str, Any]] | None = None, hint: str = "") -> "Result":
        return Result(FAIL, detail, evidence or [], hint)

    @staticmethod
    def warn(detail: str, evidence: list[dict[str, Any]] | None = None, hint: str = "") -> "Result":
        return Result(WARN, detail, evidence or [], hint)

    @staticmethod
    def unknown(detail: str, evidence: list[dict[str, Any]] | None = None) -> "Result":
        return Result(UNKNOWN, detail, evidence or [])


@dataclass
class RunContext:
    project: Any                 # fai.eprj3.model.Project
    req: Any = None              # fai.req.Requirement | None
    strict: bool = False         # 把启发式告警升级为不通过
    max_evidence: int = 10
    netlist: Any = None          # fai.netlist.Netlist（仅 netlist 模式）

    @property
    def kind(self) -> str:
        """这份输入是什么：project（设计工程）还是 netlist（连接意图）。"""
        return "netlist" if self.netlist is not None else "project"


CheckFn = Callable[[RunContext], Result]


@dataclass
class Check:
    code: str
    title: str
    group: str
    judge: str
    source: str
    why_not_drc: str
    fn: CheckFn
    severity: str = SEVERITY_MAJOR
    heuristic: bool = False      # True = 启发式，默认只出 WARN
    needs: str = "project"       # 这条判据吃哪种输入：project / netlist

    def run(self, ctx: RunContext) -> dict[str, Any]:
        try:
            res = self.fn(ctx)
        except Exception as exc:  # 判据自己崩了，不能拖垮整份报告
            res = Result(UNKNOWN, f"判据执行异常：{type(exc).__name__}: {exc}")
        omitted = res.samples_omitted
        if self.heuristic and res.status == FAIL and not ctx.strict:
            res = Result(WARN, "（启发式判据，仅告警）" + res.detail, res.evidence, res.hint)
        elif self.heuristic and res.status == WARN and ctx.strict:
            res = Result(FAIL, res.detail, res.evidence, res.hint)
        res.samples_omitted = omitted
        if res.samples_omitted:
            res.detail += f"（另有 {res.samples_omitted} 条未列出）"
        return {
            "code": self.code,
            "title": self.title,
            "group": self.group,
            "severity": self.severity,
            "heuristic": self.heuristic,
            "status": res.status,
            "label": STATUS_LABEL_ZH.get(res.status, res.status),
            "detail": res.detail,
            "hint": res.hint,
            "judge": self.judge,
            "source": self.source,
            "why_not_drc": self.why_not_drc,
            "evidence": res.evidence,
            "samples_omitted": res.samples_omitted,
        }


def take(items: list[Any], limit: int) -> tuple[list[Any], int]:
    """截断证据并返回被省略的数量 —— 报告里必须体现截断，否则等于撒谎。"""
    if len(items) <= limit:
        return items, 0
    return items[:limit], len(items) - limit
