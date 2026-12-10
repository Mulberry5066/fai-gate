"""一条命令把演示视频要的画面跑一遍：每条命令、每段输出、每步停一秒。

用法：`python scripts/demo.py`（可加 --no-pause 给 CI 或自动录制用）
录制建议照着 docs/演示脚本.md 的旁白念，画面顺序与这里一致。
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
try:  # 录制时父进程的 print 不能压在子进程输出后面
    sys.stdout.reconfigure(line_buffering=True)
except Exception:
    pass
PY = sys.executable
NO_PAUSE = "--no-pause" in sys.argv

# 没装成包也能跑：把仓库里的 src 放到子进程的 sys.path 前面（录屏/评审复现时少一步 pip install）
ENV = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONIOENCODING": "utf-8"}

# (标题, 旁白提示, 命令)
STEPS: list[tuple[str, str, list[str]]] = [
    ("1/6 这套判据凭什么信", "18 条判据，每条都有出处，还有一句「为什么 DRC 抓不到」",
     ["-m", "fai", "rules", "--brief"]),
    ("2/6 干净板子：放行", "555 定时器小板，14 条判据全过，退出码 0",
     ["-m", "fai", "check", "cases/01_clean_555", "--req", "cases/01_clean_555/req.json"]),
    ("3/6 埋了 7 类缺陷：拦下", "缺封装、位号重复、网名重复、少电源轨、板框外、无安装孔…一条条点名，带证据",
     ["-m", "fai", "check", "cases/03_broken_batch", "--req", "cases/03_broken_batch/req.json"]),
    ("4/6 只有网表也能判", "连接意图不进 EDA 也能查：单引脚网络、电源轨缺去耦",
     ["-m", "fai", "netlist", "cases/net_broken/net_broken.net"]),
    ("5/6 交给 Agent", "MCP 三个工具，跟命令行同源；这里起一个 stdio 会话看一眼",
     ["-m", "fai", "mcp"]),
    ("6/6 一次全对", "7 个案例结论与退出码逐条核对，CI 里跑的就是这条",
     ["scripts/run_cases.py"]),
]

MCP_INPUT = (
    '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}\n'
    '{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}\n'
)


def pause(seconds: float = 1.2) -> None:
    if not NO_PAUSE:
        time.sleep(seconds)


def main() -> int:
    for title, narration, cmd in STEPS:
        print()
        print("=" * 72)
        print(f"  {title}")
        print(f"  （旁白）{narration}")
        print("=" * 72)
        if cmd[-1] == "mcp":
            print("  输入：initialize + tools/list（真实的 MCP 握手）")
            proc = subprocess.run([PY, *cmd], cwd=ROOT, input=MCP_INPUT, env=ENV,
                                  text=True, encoding="utf-8")
        else:
            print(f"  $ python {' '.join(cmd)}")
            proc = subprocess.run([PY, *cmd], cwd=ROOT, env=ENV)
            print(f"  退出码：{proc.returncode}")
        pause()
    print("\n演示结束。报告在 cases/*/fai-report/GATE.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
