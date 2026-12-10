"""`fai demo`：装完就能看到两种结论，不依赖仓库里的 cases/。

评审和第一次上手的人不会 clone 仓库，所以夹具必须随包发布；
这里守住「随包夹具能被找到、两种结论符合预期」这两件事。
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fai.cli import main as cli_main  # noqa: E402


class DemoTest(unittest.TestCase):
    def test_demo_runs_two_fixtures(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "demo"
            code = cli_main(["demo", "--out", str(out)])
            self.assertEqual(code, 0)
            for folder, verdict in (("clean", "PASS"), ("broken", "BLOCK")):
                gate = out / folder / "fai-report" / "gate.json"
                self.assertTrue(gate.exists(), f"{folder} 没有出报告")
                self.assertIn(f'"verdict": "{verdict}"', gate.read_text(encoding="utf-8"))

    def test_demo_open_flag_does_not_break_exit_code(self):
        """--open 只是顺手开浏览器，开不开得成不影响「结论对不对」。"""
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("webbrowser.open", return_value=False):
                code = cli_main(["demo", "--out", str(Path(tmp) / "d"), "--open"])
            self.assertEqual(code, 0)

    def test_demo_assets_are_inside_package(self):
        """夹具必须跟着包走（`fai/demo/`），不能只放在仓库的 cases/ 里。"""
        import fai

        assets = Path(fai.__file__).resolve().parent / "demo"
        self.assertTrue((assets / "clean" / "req.json").exists())
        self.assertTrue((assets / "broken" / "req.json").exists())


if __name__ == "__main__":
    unittest.main()
