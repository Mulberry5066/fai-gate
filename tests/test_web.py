"""网页界面的回归测试：起真服务、走真 HTTP，不 mock。

重点不是像素，而是「网页和命令行是同一个引擎」：
同一份网表/工程，网页给的结论必须和 CLI 一致。
"""

from __future__ import annotations

import json
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from fai import web
from fai.checks import CHECKS

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "cases"


class WebTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.httpd = web.serve(port=0, open_browser=False)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)

    # ---------- 工具 ----------
    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.port}{path}"

    def get(self, path: str) -> tuple[int, bytes, str]:
        try:
            with urllib.request.urlopen(self.url(path), timeout=20) as r:
                return r.status, r.read(), r.headers.get("Content-Type", "")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read(), exc.headers.get("Content-Type", "")

    def post_json(self, path: str, payload: dict) -> tuple[int, dict]:
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.url(path), data=body, headers={"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"{}")

    # ---------- 页面与元信息 ----------
    def test_index_serves_ui(self) -> None:
        status, body, ctype = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        text = body.decode("utf-8")
        self.assertIn("FAI 过闸", text)
        self.assertIn("拖 .epro2", text)
        self.assertIn("导出汇报长图", text)

    def test_meta_lists_rules_and_demo(self) -> None:
        status, body, _ = self.get("/api/meta")
        self.assertEqual(status, 200)
        meta = json.loads(body)
        self.assertEqual(meta["rules"], len(CHECKS))
        self.assertIn("clean", meta["demo"])
        self.assertIn("broken", meta["demo"])

    def test_demo_falls_back_to_packaged_fixtures(self) -> None:
        """pip 装出来的包里没有 cases/ 目录，示例按钮必须还能用。"""
        from unittest import mock

        with mock.patch.object(web, "_REPO", Path("Z:/definitely-not-here")):
            for name in ("clean", "broken"):
                case = web._demo_case(name)
                self.assertIsNotNone(case, name)
                self.assertTrue(case.is_dir(), name)
                self.assertTrue((case / "req.json").is_file(), name)
            self.assertIsNone(web._demo_case("nope"))

    def test_rules_match_engine(self) -> None:
        status, body, _ = self.get("/api/rules")
        self.assertEqual(status, 200)
        rules = json.loads(body)["rules"]
        self.assertEqual(len(rules), len(CHECKS))
        codes = {r["code"] for r in rules}
        for c in CHECKS:
            self.assertIn(c.code, codes)
            self.assertTrue(rules[0]["judge"])  # 每条都得有判据文字

    def test_bad_address_404(self) -> None:
        status, _, _ = self.get("/nope")
        self.assertEqual(status, 404)

    # ---------- 真跑 ----------
    def test_upload_netlist_blocks(self) -> None:
        raw = (CASES / "net_broken" / "net_broken.net").read_bytes()
        req = urllib.request.Request(
            self.url("/api/check"),
            data=raw,
            headers={"X-Filename": "net_broken.net"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=120) as r:
            gate = json.loads(r.read())
        self.assertEqual(gate["verdict"], "BLOCK")
        self.assertGreater(gate["tally"]["FAIL"], 0)
        self.assertTrue(gate["report"]["md"].startswith("/r/"))

    def test_local_clean_project_passes(self) -> None:
        status, gate = self.post_json("/api/local", {"path": str(CASES / "01_clean_555")})
        self.assertEqual(status, 200)
        # 没有需求文件时，「需求追溯」两条如实待复核 —— 这是引擎的既定语义，
        # 网页不该把它显示成通过。
        self.assertEqual(gate["verdict"], "NEEDS_REVIEW")
        self.assertEqual(gate["tally"]["FAIL"], 0)
        self.assertGreater(gate["tally"]["UNKNOWN"], 0)

    def test_local_missing_path_is_404(self) -> None:
        status, gate = self.post_json("/api/local", {"path": str(ROOT / "no_such_dir")})
        self.assertEqual(status, 404)
        self.assertIn("error", gate)

    def test_demo_broken_blocks_and_report_downloads(self) -> None:
        status, gate = self.post_json("/api/demo", {"case": "broken"})
        self.assertEqual(status, 200)
        self.assertEqual(gate["verdict"], "BLOCK")
        token_path = gate["report"]["html"]
        status, body, _ = self.get(token_path)
        self.assertEqual(status, 200)
        self.assertIn("BLOCK", body.decode("utf-8"))

    def test_report_token_is_scoped(self) -> None:
        status, _, _ = self.get("/r/deadbeefdeadbeef/GATE.md")
        self.assertEqual(status, 404)

    def test_runs_list_and_replay(self) -> None:
        status, gate = self.post_json("/api/demo", {"case": "clean"})
        self.assertEqual(status, 200)
        run = gate.get("run") or {}
        token = run.get("token")
        self.assertTrue(token)

        status, body, _ = self.get("/api/runs")
        self.assertEqual(status, 200)
        runs = json.loads(body)["runs"]
        self.assertTrue(any(r["token"] == token for r in runs))
        mine = next(r for r in runs if r["token"] == token)
        self.assertEqual(mine["file"], "01_clean_555")  # 只显示名字，不糊一长串路径
        self.assertEqual(mine["verdict"], gate["verdict"])

        # 点历史记录能原样拿回同一次结果（不重跑）
        status, body, _ = self.get(f"/api/run/{token}")
        self.assertEqual(status, 200)
        replay = json.loads(body)
        self.assertEqual(replay["verdict"], gate["verdict"])
        self.assertEqual(len(replay["findings"]), len(gate["findings"]))
        self.assertEqual(replay["run"]["token"], token)

    def test_unknown_run_token_is_404(self) -> None:
        status, body, _ = self.get("/api/run/not-a-real-token")
        self.assertEqual(status, 404)
        self.assertIn("error", json.loads(body))


if __name__ == "__main__":
    unittest.main()
