import unittest
from unittest.mock import patch
import server


class TestServer(unittest.TestCase):
    def test_tune(self):
        data = b'<?xml version="1.0" encoding="utf-16"?><MaxxECUSettingsFile><ECUSettingsItem name="CamPos 1 Offset">54</ECUSettingsItem></MaxxECUSettingsFile>'
        for raw in (data, data.decode().encode("utf-16")):
            self.assertEqual(server.parse_tune(raw, ["campos"])["settings"], {"CamPos 1 Offset": "54"})

    def test_log(self):
        a = server.rows(b"123 0\r\n456 1\r\n")
        self.assertEqual(server.common(a, a + [(9, 0)]), 2)
        self.assertEqual(server.common(a, [(123, 1)]), 0)
        with self.assertRaises(ValueError):
            server.rows(b"1 0\nwrong")

    def test_scope(self):
        with patch.object(server, "files", return_value={}):
            with self.assertRaises(ValueError):
                server.scope("../unrelated.png")

    def test_panel_stops_when_window_changes(self):
        with patch.object(server, "window_id", side_effect=["15", "16"]), patch.object(server, "capture") as capture:
            with self.assertRaises(RuntimeError):
                server.sample_panel()
            capture.assert_not_called()
        with self.assertRaises(ValueError):
            server.sample_panel(count=80)


class TestTransport(unittest.IsolatedAsyncioTestCase):
    async def test_offline_tools(self):
        import os
        import sys
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "demo.MaxxECU-save").write_text(
                '<MaxxECUSettingsFile><ECUSettingsItem name="Demo">7</ECUSettingsItem>'
                '<DynamicTable name="Demo table"><DynamicTableData>1,2</DynamicTableData>'
                '</DynamicTable></MaxxECUSettingsFile>'
            )
            first = root / "a.MaxxECU-triggerlog"
            first.write_bytes(b"123 0\n")
            os.utime(first, (1000000000, 1000000000))
            (root / "b.MaxxECU-triggerlog").write_bytes(b"123 0\n456 1\n")
            (root / "ignored.txt").write_text("private")
            if os.name != "nt":
                (root / "linked.png").symlink_to(first)
            params = StdioServerParameters(
                command=sys.executable, args=[str(Path(server.__file__).resolve())],
                env={"MAXXECU_DIR": directory, "MAXXECU_WINE": ""},
            )
            async with stdio_client(params) as streams, ClientSession(*streams) as client:
                await client.initialize()
                tools = await client.list_tools()
                self.assertEqual({t.name for t in tools.tools},
                                 {"collect", "tune", "trigger", "scope", "live_window", "sample_panel"})
                result = await client.call_tool("collect", {"terms": ["demo"]})
                data = result.structuredContent
                self.assertEqual(data["errors"], {})
                self.assertEqual(len(data["files"]), 3)
                self.assertEqual(data["files"]["b.MaxxECU-triggerlog"]["remaining"], 1)
                self.assertEqual(data["saved"]["settings"], {"Demo": "7"})
                self.assertEqual(data["saved"]["tables"]["Demo table"][0]["values"], "1,2")
                part = await client.call_tool("trigger", {"file": "b.MaxxECU-triggerlog", "start": 1})
                self.assertEqual(part.structuredContent["raw"], [[456, 1]])
                outside = await client.call_tool("scope", {"file": "../private.png"})
                self.assertTrue(outside.isError)
