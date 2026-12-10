"""一次跑完全部测试案例（工程包 + 网表），打一张总表。演示视频与 CI 都用它。

    python scripts/run_cases.py          # 正常策略
    python scripts/run_cases.py --strict # 启发式告警按不通过处理
    python scripts/run_cases.py --json   # 额外输出 JSON 汇总

退出码：0 全部符合预期；1 有用例不符合预期；3 运行错误。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable

# 与 cases/README.md、docs/目标验收表.md 保持一致的预期
EXPECTED = {
    "01_clean_555": {"verdict": "PASS", "exit": 0, "note": "干净工程，14 条判据全过"},
    "02_net_split": {"verdict": "PASS_WITH_WARNINGS", "exit": 0, "note": "同义网名拆分 → B201 告警"},
    "03_broken_batch": {"verdict": "BLOCK", "exit": 1, "note": "6 项不通过 + 2 项告警"},
    "04_defects_extra": {"verdict": "PASS_WITH_WARNINGS", "exit": 0, "note": "四类隐性缺陷各一处 → 4 项告警"},
}

# 网表案例走 `fai netlist`，只读连接意图
EXPECTED_NETLIST = {
    "net_clean": {"verdict": "PASS", "exit": 0, "note": "健康网表，4 条网表判据全过"},
    "net_broken": {"verdict": "BLOCK", "exit": 1, "note": "位号重复 + 单引脚 + 无去耦 + 悬空器件"},
    "net_warn_only": {"verdict": "PASS_WITH_WARNINGS", "exit": 0, "note": "只有单引脚网络 → N101 告警"},
}


def run_case(name: str, strict: bool) -> tuple[str, int, dict]:
    case = ROOT / "cases" / name
    out = case / "fai-report"
    cmd = [
        PY, "-m", "fai", "check", str(case),
        "--req", str(case / "req.json"),
        "--out", str(out), "--quiet", "--json",
    ]
    if strict:
        cmd.append("--strict")
    env_cmd = " ".join(cmd)
    proc = subprocess.run(
        cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
        env={**__import__("os").environ, "PYTHONPATH": str(ROOT / "src"),
             "PYTHONIOENCODING": "utf-8"},
    )
    gate = {}
    text = proc.stdout.strip()
    if text:
        try:
            gate = json.loads(text)
        except ValueError:
            pass
    if proc.returncode == 3:
        print(proc.stderr, file=sys.stderr)
    return gate.get("verdict", "ERROR"), proc.returncode, gate


def run_netlist(name: str, strict: bool) -> tuple[str, int, dict]:
    net = ROOT / "cases" / name / f"{name}.net"
    out = net.parent / "fai-report"
    cmd = [PY, "-m", "fai", "netlist", str(net), "--out", str(out), "--quiet", "--json"]
    if strict:
        cmd.append("--strict")
    proc = subprocess.run(
        cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
        env={**__import__("os").environ, "PYTHONPATH": str(ROOT / "src"),
             "PYTHONIOENCODING": "utf-8"},
    )
    gate = {}
    text = proc.stdout.strip()
    if text:
        try:
            gate = json.loads(text)
        except ValueError:
            pass
    if proc.returncode == 3:
        print(proc.stderr, file=sys.stderr)
    return gate.get("verdict", "ERROR"), proc.returncode, gate


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="跑完 FAI 的测试案例并核对预期")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    rows = []
    ok_all = True
    for name, exp in EXPECTED.items():
        verdict, code, gate = run_case(name, args.strict)
        expected_verdict = exp["verdict"]
        expected_exit = exp["exit"]
        if args.strict and name == "02_net_split":
            expected_verdict, expected_exit = "BLOCK", 1
        ok = verdict == expected_verdict and code == expected_exit
        ok_all = ok_all and ok
        rows.append(
            {
                "案例": name,
                "说明": exp["note"],
                "预期结论": expected_verdict,
                "实际结论": verdict,
                "预期退出码": expected_exit,
                "实际退出码": code,
                "结果": "符合" if ok else "不符合",
            }
        )

    for name, exp in EXPECTED_NETLIST.items():
        verdict, code, gate = run_netlist(name, args.strict)
        expected_verdict, expected_exit = exp["verdict"], exp["exit"]
        if args.strict and name in ("net_broken", "net_warn_only"):
            expected_verdict, expected_exit = "BLOCK", 1
        ok = verdict == expected_verdict and code == expected_exit
        ok_all = ok_all and ok
        rows.append(
            {
                "案例": name,
                "说明": "网表 · " + exp["note"],
                "预期结论": expected_verdict,
                "实际结论": verdict,
                "预期退出码": expected_exit,
                "实际退出码": code,
                "结果": "符合" if ok else "不符合",
            }
        )

    cols = list(rows[0].keys())
    print()
    print(" | ".join(cols))
    print(" | ".join(["---"] * len(cols)))
    for r in rows:
        print(" | ".join(str(r[c]) for c in cols))
    print()
    print("全部符合预期。" if ok_all else "有用例不符合预期！")
    if args.json:
        print(json.dumps({"strict": args.strict, "all_ok": ok_all, "rows": rows}, ensure_ascii=False, indent=2))
    return 0 if ok_all else 1


if __name__ == "__main__":
    raise SystemExit(main())
