#!/usr/bin/env python3
"""一键提交：跑闸门 → 记进展日志 → git commit。

用法：
    python scripts/daily.py "判据：新增 C303 单点网络"
    python scripts/daily.py                 # 只跑闸门，不提交（push 前自查用）

规则：闸门不绿就不提交。日志里的措辞只写跑出来的事实，不写"应该"。
"""

from __future__ import annotations

import datetime as dt
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "docs" / "进展日志.md"
SRC_ENV = {
    **os.environ,
    "PYTHONPATH": str(ROOT / "src"),
    "PYTHONIOENCODING": "utf-8",
}


def run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd, cwd=ROOT, env=SRC_ENV, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )


def gate() -> tuple[bool, str]:
    """返回 (是否通过, 一行摘要)。"""
    tests = run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."])
    m = re.search(r"Ran (\d+) tests?", tests.stderr + tests.stdout)
    n = m.group(1) if m else "?"
    if tests.returncode != 0:
        return False, f"单测失败（{n} 个）：\n{(tests.stderr or tests.stdout)[-1500:]}"

    cases = run([sys.executable, "scripts/run_cases.py"])
    if cases.returncode != 0:
        return False, f"案例失败：\n{(cases.stdout or cases.stderr)[-1500:]}"

    return True, f"单测 {n} 通过 · 案例 3/3 符合预期"


def append_log(message: str, summary: str) -> None:
    now = dt.datetime.now()
    day = now.strftime("%Y-%m-%d")
    line = f"- {now.strftime('%H:%M')} · {message}（{summary}）\n"

    if not LOG.exists():
        LOG.write_text(
            "# 进展日志\n\n> 由 `python scripts/daily.py \"说明\"` 自动追加，只记录已跑通的提交。\n\n",
            encoding="utf-8",
        )

    text = LOG.read_text(encoding="utf-8")
    if not text.endswith("\n"):
        text += "\n"
    if f"## {day}" in text:
        text += line
    else:
        text += f"\n## {day}\n\n" + line
    LOG.write_text(text, encoding="utf-8")


def main() -> int:
    message = " ".join(sys.argv[1:]).strip()

    ok, summary = gate()
    print(("[闸门] " + summary) if ok else summary)
    if not ok:
        print("\n闸门没过，未提交。", file=sys.stderr)
        return 1
    if not message:
        print("只做了自查，未提交（想提交就把说明写在命令后面）。")
        return 0

    append_log(message, summary)

    who = run(["git", "config", "user.email"])
    email = who.stdout.strip()
    if not email or "localhost" in email:
        print(
            "⚠️  提交身份还是占位的（%s）。push 前先设成 GitHub 账号，再 rebase --reset-author。"
            % (email or "未设置")
        )

    add = run(["git", "add", "-A"])
    if add.returncode != 0:
        print("git add 失败：\n" + (add.stderr or add.stdout)[-800:], file=sys.stderr)
        return 1
    commit = run(["git", "commit", "-m", message])
    out = (commit.stdout + commit.stderr).strip()
    print(out.splitlines()[0] if out else "")
    if commit.returncode != 0 and "nothing to commit" not in out:
        print(out[-800:], file=sys.stderr)
        return 1
    print("已提交。push 用：git push")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
