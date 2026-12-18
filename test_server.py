import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import server


class TestServer(unittest.TestCase):
    def test_tune(self):
        data = b'<?xml version="1.0" encoding="utf-16"?><MaxxECUSettingsFile><ECUSettingsItem name="CamPos 1 Offset">54</ECUSettingsItem></MaxxECUSettingsFile>'
        for raw in (data, data.decode().encode("utf-16")):
            self.assertEqual(server.parse_tune(raw, ["campos"])["settings"], {"CamPos 1 Offset": "54"})

    @patch.object(server.sys, "platform", "darwin")
    @patch.object(server.subprocess, "run")
    def test_dialog_requires_explicit_approval(self, run):
        run.return_value.returncode = 0
        run.return_value.stdout = ""
        self.assertFalse(server.confirm_edit("Demo", "Cancel", "Allow"))
        run.return_value.stdout = "Allow\n"
        self.assertTrue(server.confirm_edit("Demo", "Cancel", "Allow"))
        run.side_effect = subprocess.TimeoutExpired("osascript", 65)
        with self.assertRaises(RuntimeError):
            server.confirm_edit("Demo", "Cancel", "Allow")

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


class TestEdit(unittest.TestCase):
    xml = ('<?xml version="1.0" encoding="utf-16"?>\r\n<MaxxECUSettingsFile>'
           '<!-- keep --> <ECUSettingsItem name="Другой">7</ECUSettingsItem>'
           '<ECUSettingsItem name="Demo">7</ECUSettingsItem></MaxxECUSettingsFile>')

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(server, "DATA", root))
        self.confirm = self.enterContext(patch.object(server, "confirm_edit", return_value=True))
        self.original = root / "demo.MaxxECU-save"
        self.copy = root / "demo-edited.MaxxECU-save"
        self.original.write_bytes(self.xml.encode())

    def edit(self):
        return server.edit_tune(self.original.name, "Demo", "7", "-8.5")

    @patch.object(server.sys, "platform", "darwin")
    @patch.object(server.subprocess, "check_output")
    def test_mac_dialog_language(self, defaults):
        self.confirm.return_value = False
        for languages, comparison, buttons in (
            ('(\n    "ru-GE", "en-US"\n)', "Было 7  →  Станет -8.5", ("Отмена", "Разрешить")),
            ('("en-US", "ru-RU")', "Before: 7  →  After: -8.5", ("Cancel", "Allow")),
        ):
            defaults.return_value = languages
            self.edit()
            message, *labels = self.confirm.call_args.args
            self.assertIn(comparison, message)
            self.assertEqual(tuple(labels), buttons)
        defaults.side_effect = OSError()
        self.assertFalse(server.russian_dialog())

    @patch.object(server.sys, "platform", "linux")
    def test_linux_dialog_language(self):
        with patch.dict(server.os.environ, {"LANG": "ru_RU.UTF-8"}, clear=True):
            self.assertTrue(server.russian_dialog())
            server.os.environ["LC_MESSAGES"] = "fr_FR.UTF-8"
            self.assertFalse(server.russian_dialog())

    def test_permission_per_copy(self):
        self.confirm.return_value = False
        self.assertFalse(self.edit()["saved"])
        self.assertFalse(self.copy.exists())
        self.confirm.return_value = True
        self.assertEqual(self.edit()["file"], self.copy.name)
        self.assertEqual(self.confirm.call_count, 2)
        for detail in (self.original.name, self.copy.name, "Demo", "7  →", "-8.5"):
            self.assertIn(detail, self.confirm.call_args.args[0])
        self.assertEqual(self.original.read_bytes(), self.xml.encode())
        self.assertEqual(server.tune(self.copy.name, ["Demo"])["settings"], {"Demo": "-8.5"})

    def test_preserve_xml(self):
        for encoding in ("utf-8", "utf-8-sig", "utf-16", "utf-16-be"):
            updated = server.edited_tune(self.xml.encode(encoding), "Demo", "7", "-8.5")
            self.assertEqual(updated, self.xml.replace('Demo">7', 'Demo">-8.5').encode(encoding))

    def test_invalid_edits(self):
        for xml, value in ((self.xml.replace("Другой", "Demo"), "8"),
                           (self.xml, "NaN"), (self.xml, "<tag>"), (self.xml, "7")):
            with self.assertRaises(ValueError):
                server.edited_tune(xml.encode(), "Demo", "7", value)

    def test_changes_during_confirmation(self):
        self.confirm.side_effect = lambda *_: self.original.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.edit()
        self.assertFalse(self.copy.exists())
        self.original.write_bytes(self.xml.encode())
        self.confirm.side_effect = lambda *_: self.copy.write_bytes(b"existing")
        with self.assertRaises(FileExistsError):
            self.edit()
        self.assertEqual(self.copy.read_bytes(), b"existing")


class TestTransport(unittest.IsolatedAsyncioTestCase):
    async def test_offline_tools(self):
        import os
        import sys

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
                                 {"collect", "tune", "trigger", "scope", "live_window", "sample_panel", "edit_tune"})
                result = await client.call_tool("collect", {"terms": ["demo"]})
                data = result.structuredContent
                self.assertEqual(data["errors"], {})
                self.assertEqual(len(data["files"]), 3)
                self.assertEqual(data["files"]["b.MaxxECU-triggerlog"]["remaining"], 1)
                self.assertEqual(data["saved"]["settings"], {"Demo": "7"})
                self.assertEqual(data["saved"]["tables"]["Demo table"][0]["values"], "1,2")
                stale = await client.call_tool("edit_tune", {
                    "file": "demo.MaxxECU-save", "name": "Demo", "expected": "6", "value": "8",
                })
                self.assertTrue(stale.isError)
                self.assertFalse((root / "demo-edited.MaxxECU-save").exists())
                part = await client.call_tool("trigger", {"file": "b.MaxxECU-triggerlog", "start": 1})
                self.assertEqual(part.structuredContent["raw"], [[456, 1]])
                outside = await client.call_tool("scope", {"file": "../private.png"})
                self.assertTrue(outside.isError)
