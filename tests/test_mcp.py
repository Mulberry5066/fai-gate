"""MCP stdio 服务：协议握手、工具清单、三种工具实跑、端到端一条管道。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fai import mcp

ROOT = Path(__file__).resolve().parent.parent
CASES = ROOT / "cases"


def call_tool(name: str, **args):
    resp = mcp.handle({"jsonrpc": "2.0", "id": 9, "method": "tools/call",
                       "params": {"name": name, "arguments": args}})
    return resp["result"]


class ProtocolTests(unittest.TestCase):
    def test_initialize(self):
        resp = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        result = resp["result"]
        self.assertEqual(result["protocolVersion"], mcp.PROTOCOL_VERSION)
        self.assertIn("tools", result["capabilities"])
        self.assertEqual(result["serverInfo"]["name"], "fai")

    def test_tools_list(self):
        resp = mcp.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        names = [t["name"] for t in resp["result"]["tools"]]
        self.assertEqual(names, ["check", "rules", "report"])
        for t in resp["result"]["tools"]:
            self.assertIn("inputSchema", t)

    def test_unknown_method(self):
        resp = mcp.handle({"jsonrpc": "2.0", "id": 3, "method": "no/such", "params": {}})
        self.assertEqual(resp["error"]["code"], -32601)

    def test_notification_ignored(self):
        self.assertIsNone(mcp.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))


class ToolTests(unittest.TestCase):
    def test_rules_group(self):
        text = call_tool("rules", group="A")["content"][0]["text"]
        self.assertIn("A104", text)
        self.assertIn("A105", text)
        self.assertIn("共 5 条判据", text)

    def test_rules_md(self):
        text = call_tool("rules", md=True)["content"][0]["text"]
        self.assertTrue(text.startswith("| 编号 | 判据 |"))
        self.assertIn("N104", text)

    def test_check_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = call_tool("check", path=str(CASES / "03_broken_batch"),
                            req=str(CASES / "03_broken_batch" / "req.json"), out=tmp)
            self.assertFalse(res["isError"])
            text = res["content"][0]["text"]
            self.assertIn("结论：BLOCK", text)
            self.assertIn("A101", text)
            self.assertTrue((Path(tmp) / "GATE.md").exists())
            self.assertTrue((Path(tmp) / "gate.json").exists())

    def test_check_netlist_by_dir(self):
        res = call_tool("report", path=str(CASES / "net_broken"))
        text = res["content"][0]["text"]
        self.assertIn("结论：BLOCK", text)
        self.assertIn("不通过 1", text)

    def test_bad_path_is_error(self):
        res = call_tool("check", path=str(CASES / "no_such_case"))
        self.assertTrue(res["isError"])
        self.assertIn("路径不存在", res["content"][0]["text"])


class StdioTests(unittest.TestCase):
    def test_pipe_roundtrip(self):
        lines = [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}),
        ]
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONIOENCODING="utf-8")
        proc = subprocess.run([sys.executable, "-m", "fai", "mcp"], cwd=str(ROOT),
                              input="\n".join(lines) + "\n", capture_output=True,
                              text=True, encoding="utf-8", env=env, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = [json.loads(x) for x in proc.stdout.splitlines() if x.strip()]
        self.assertEqual([m["id"] for m in out], [1, 2])
        self.assertEqual(out[1]["result"]["tools"][0]["name"], "check")


if __name__ == "__main__":
    unittest.main()
