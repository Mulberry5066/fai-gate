"""终端编码兼容性测试。

Windows 控制台默认 GBK（cp936），`✓`/`✗` 编不出来会直接抛 UnicodeEncodeError —— 
评审在自己电脑上第一条命令就崩，这比任何判据的 bug 都致命。
所以这条测试守着：GBK 终端不崩（符号降级成 OK/X），UTF-8 终端保留符号。
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "cases"


def _run(encoding: str, out: str) -> subprocess.CompletedProcess[bytes]:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = encoding
    env["PYTHONPATH"] = str(ROOT / "src")
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "fai",
            "check",
            str(CASES / "01_clean_555"),
            "--req-text",
            "3.3V 单电源供电，最大 100mA。",
            "--out",
            out,
        ],
        env=env,
        capture_output=True,
    )


class TestConsoleEncoding(unittest.TestCase):
    def test_gbk_console_does_not_crash(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            proc = _run("gbk", d)
            self.assertEqual(proc.returncode, 0, proc.stderr.decode("gbk", "replace"))
            self.assertNotIn(b"Traceback", proc.stderr)
            text = proc.stdout.decode("gbk")
            self.assertIn("PASS", text)
            # 降级后的标记：不是 ✓，但一定看得懂
            self.assertIn("OK", text)

    def test_utf8_console_keeps_symbols(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            proc = _run("utf-8", d)
            self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
            self.assertIn("✓", proc.stdout.decode("utf-8"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
