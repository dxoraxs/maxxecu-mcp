import json
import os
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import server


class TestServer(unittest.TestCase):
    def test_outline(self):
        xml = ('<MaxxECUSettingsFile><ECUSettingsItem name="GPO 1 Func">1</ECUSettingsItem>'
               '<ECUSettingsItem name="Limiter">3</ECUSettingsItem><ECUSettingsItem name="GPO 2 Func">2</ECUSettingsItem>'
               '<ECUSettingsItem name="Alpha">3</ECUSettingsItem><ECUSettingsItem>4</ECUSettingsItem>'
               '<DynamicTable name="VE Map"><X>1</X></DynamicTable><DynamicTable name="Ign Map"/>'
               '<MiniScript name="S">x</MiniScript></MaxxECUSettingsFile>')
        result = server.outline(xml.encode())
        self.assertEqual(result, {"edited": None, "ecu": None, "settings_total": 4,
                                  "groups": {"GPO": 2, "Alpha": 1, "Limiter": 1}, "tables": ["Ign Map", "VE Map"]})
        self.assertEqual(list(result["groups"]), ["GPO", "Alpha", "Limiter"])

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

    def test_window_text_tool_needs_wine(self):
        code = ("import asyncio, server; "
                "print('window_text' in {t.name for t in asyncio.run(server.mcp.list_tools())})")
        for wine, expected in (("", "False"), ("/wine", "True")):
            out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                                 cwd=Path(server.__file__).parent,
                                 env={**os.environ, "MAXXECU_WINE": wine, "MAXXECU_SOURCES": "{}"})
            self.assertEqual(out.stdout.strip(), expected)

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

    def test_tune_without_terms_returns_outline(self):
        for terms in (None, [], [" "]):
            self.assertEqual(server.tune(self.original.name, terms)["groups"], {"Demo": 1, "Другой": 1})
        self.assertEqual(server.tune(self.original.name, ["demo"])["settings"], {"Demo": "7"})

    def test_tune_diff(self):
        self.copy.write_text(self.xml.replace("Другой", "New").replace('Demo">7', 'Demo">8')
                             .replace('</MaxxECUSettingsFile>', '<DynamicTable name="Map"><X>1</X></DynamicTable></MaxxECUSettingsFile>'))
        result = server.tune_diff(self.original.name, self.copy.name)
        self.assertEqual(result["settings"]["Demo"], {"before": "7", "after": "8"})
        self.assertEqual(result["removed"]["settings"], ["Другой"])
        self.assertEqual(result["added"]["tables"], ["Map"])
        self.assertEqual(result["added"]["settings"], ["New"])
        self.assertEqual(server.tune_diff(self.original.name, self.original.name)["settings"], {})

    def test_table_diff_and_duplicate(self):
        table = '<DynamicTable name="Map"><X>1</X></DynamicTable>'
        xml = self.xml.replace('</MaxxECUSettingsFile>', table + '</MaxxECUSettingsFile>')
        self.original.write_text(xml)
        self.copy.write_text(xml.replace('<X>1</X>', '<Y>1</Y>'))
        self.assertEqual(server.tune_diff(self.original.name, self.copy.name)["tables"], ["Map"])
        self.copy.write_text(xml.replace(table, table * 2))
        with self.assertRaises(ValueError):
            server.tune_diff(self.original.name, self.copy.name)

    def edit(self):
        return server.edit_tune(self.original.name, [{"name": "Demo", "expected": "7", "value": "-8.5"}])

    both = [{"name": "Demo", "expected": "7", "value": "8"}, {"name": "Другой", "expected": "7", "value": "9"}]

    def test_chat_approval_is_bound_to_batch_and_order(self):
        with patch.object(server.chat_approval, "propose", return_value={}) as propose:
            server.edit_tune(self.original.name, self.both, preview=True)
        key = propose.call_args.args[0]
        self.confirm.return_value = False
        with patch.object(server.chat_approval, "_bb") as bb:
            for other in (self.both[::-1], self.both[:1]):
                server.chat_approval._pending["edit"] = (key, "proposal", "prompt", time.monotonic())
                self.assertFalse(server.edit_tune(self.original.name, other)["saved"])
            bb.assert_not_called()
        self.assertEqual(self.confirm.call_count, 2)
        self.assertFalse(self.copy.exists())

    def test_several_changes_in_one_copy(self):
        result = server.edit_tune(self.original.name, self.both)
        self.assertEqual(self.confirm.call_count, 1)
        message = self.confirm.call_args.args[0]
        self.assertIn("Demo: 7  →  8\nДругой: 7  →  9\n\n", message)
        self.assertEqual(result["changes"], [{"name": "Demo", "previous": "7", "value": "8"},
                                             {"name": "Другой", "previous": "7", "value": "9"}])
        self.assertEqual(server.tune(self.copy.name, ["Demo", "Другой"])["settings"], {"Другой": "9", "Demo": "8"})
        self.assertEqual(self.original.read_bytes(), self.xml.encode())

    def test_batch_is_all_or_nothing(self):
        stale = [self.both[0], {"name": "Другой", "expected": "6", "value": "9"}]
        with self.assertRaises(ValueError):
            server.edit_tune(self.original.name, stale)
        self.confirm.assert_not_called()
        self.assertFalse(self.copy.exists())

    def test_invalid_batches(self):
        one = self.both[0]
        for changes in ([], [one] * 2, [{**one, "name": f"N{i}"} for i in range(11)], [{**one, "extra": "1"}],
                        [{"name": "Demo", "expected": "7"}], [{**one, "value": 8}], [{**one, "name": " "}]):
            with self.assertRaises(ValueError):
                server.edit_tune(self.original.name, changes)
        self.confirm.assert_not_called()

    def test_preview_lists_every_change(self):
        with patch.object(server.chat_approval, "THREAD", None):
            preview = server.edit_tune(self.original.name, self.both, preview=True)["preview"]
        self.assertEqual(preview, f"Копия {self.original.name} → {self.copy.name}\nDemo: 7 → 8\nДругой: 7 → 9")
        self.confirm.assert_not_called()
        self.assertFalse(self.copy.exists())

    @patch.object(server.sys, "platform", "darwin")
    @patch.object(server.subprocess, "check_output")
    def test_mac_dialog_language(self, defaults):
        self.confirm.return_value = False
        for languages, comparison, buttons in (
            ('(\n    "ru-GE", "en-US"\n)', "Demo: 7  →  -8.5\n\nСоздать копию карты?", ("Отмена", "Разрешить")),
            ('("en-US", "ru-RU")', "Demo: 7  →  -8.5\n\nSave a copy of this tune?", ("Cancel", "Allow")),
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


class TestWindowEdit(unittest.TestCase):
    def setUp(self):
        self.wine = self.enterContext(patch.object(server, "wine_output"))
        self.confirm = self.enterContext(patch.object(server, "confirm_edit", return_value=False))
        self.enterContext(patch.object(server, "russian_dialog", return_value=False))
        self.fields = ["abc\tMTune CONNECTED\tPage\tBank 1\tDemo\tdegrees\t7",
                       "def\tMTune CONNECTED\tPage\tBank 2\tDemo\tdegrees\t7"]
        self.wine.return_value = self.fields

    def test_cancel_and_approve(self):
        self.assertFalse(server.edit_window("def", "7", "8")["entered"])
        self.wine.assert_called_once_with("MTuneFields.exe")
        message = self.confirm.call_args.args[0]
        for detail in ("CONNECTED", "Bank 2", "Demo (degrees)", "Before: 7  →  After: 8", "engine is stopped"):
            self.assertIn(detail, message)
        self.confirm.return_value = True
        self.wine.side_effect = [self.fields, ["8"]]
        self.assertEqual(server.edit_window("def", "7", "8")["displayed"], "8")
        self.wine.assert_called_with("MTuneFields.exe", "def", "8")

    def test_wrong_or_ambiguous_target(self):
        for args in (("abc", "6", "8"), ("missing", "7", "8"), ("abc", "7", "8\n")):
            with self.assertRaises(ValueError):
                server.edit_window(*args)
        self.wine.return_value = self.fields * 2
        with self.assertRaises(ValueError):
            server.edit_window("abc", "7", "8")
        self.confirm.assert_not_called()

    def test_changed_during_approval_or_unverified_write(self):
        self.confirm.return_value = True
        for response in (RuntimeError("Field changed"), ["7"]):
            self.wine.reset_mock()
            self.wine.side_effect = [self.fields, response]
            with self.assertRaises(RuntimeError):
                server.edit_window("def", "7", "8")
            self.assertEqual(self.wine.call_count, 2)


class TestSources(unittest.TestCase):
    def test_multiple_sources_and_output_directory(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            data, downloads, attachments = root / "data", root / "downloads", root / "attachments"
            for folder in (data, downloads, attachments):
                folder.mkdir()
            for folder in (downloads, attachments):
                (folder / "demo.MaxxECU-save").write_text(TestEdit.xml)
                (folder / "private.png").touch()
            (downloads / "trigger_demo.png").touch()
            sources = {"downloads": {"path": downloads, "png": ["trigger_"]},
                       "attachments": {"path": attachments, "deduplicate": "downloads"}}
            with patch.multiple(server, DATA=data, SOURCES=sources, DEFAULT_TERMS=["Demo"],
                                TUNE_PREFIX="demo", WINE=None), patch.object(server, "confirm_edit", return_value=True):
                report = server.collect()
                self.assertEqual(set(report["files"]), {"downloads/demo.MaxxECU-save", "downloads/trigger_demo.png"})
                self.assertEqual(report["saved"]["settings"], {"Demo": "7"})
                result = server.edit_tune(report["saved"]["file"], [{"name": "Demo", "expected": "7", "value": "8"}])
                self.assertTrue((data / result["file"]).is_file())
                self.assertEqual(server.tune(result["file"], ["Demo"])["settings"], {"Demo": "8"})
                self.assertEqual((downloads / "demo.MaxxECU-save").read_bytes(), TestEdit.xml.encode())


class TestRecordings(unittest.TestCase):
    def test_events(self):
        log = ([0, 1, 4, 6, 9, 12], "ticks",
               {"V": ([79, 80, 76, 75, 81, 70], .1), "rpm": ([0, 1, 2, 3, 4, 5], 100)})
        with patch.object(server, "recording", return_value=("a", log)):
            result = server.ecu_events("V", "lt", 8, channels=["rpm"], offset=1, limit=1)["a"]
            self.assertEqual(result["total"], 3)
            self.assertEqual(result["total_ms"], 6)
            event, = result["events"]
            self.assertEqual((event["start_ms"], event["end_ms"], event["duration_ms"]), (4, 9, 5))
            self.assertEqual(event["channels"]["V"]["min"], 7.5)
            rpm = event["channels"]["rpm"]
            self.assertEqual([rpm[k] for k in ("before", "max", "after")], [100, 300, 400])
            first, _, last = server.ecu_events("V", "lt", 8)["a"]["events"]
            self.assertTrue(first["starts_at_boundary"])
            self.assertTrue(last["ends_at_boundary"])
            self.assertEqual(last["duration_ms"], 0)
            self.assertEqual(server.ecu_events("V", "gt", 10)["a"]["total"], 0)
            with self.assertRaises(ValueError):
                server.ecu_events("V", "gt", float("nan"))
            with self.assertRaises(ValueError):
                server.ecu_events("V", "gt", 0, channels=["bad"])

    def test_startup(self):
        log = ([0, 10, 30, 60, 100, 120], "ticks", {
            "RPM [61]": ([0, 0, 0, 0, 150, 800], 1),
            "Battery voltage [21]": ([12, 7, 6, 10, 11, 13], 1),
            "In Sync [38]": ([0, 1, 0, 1, 1, 1], 1),
            "Last sync error [40]": ([0, 0, 36, 36, 36, 36], 1)})
        with patch.object(server, "recording", return_value=("a", log)):
            start, = server.ecu_startup()["a"]["starts"]
            self.assertEqual(start["rpm_start_ms"], 100)
            self.assertEqual(start["below_ms"], 50)
            self.assertEqual(start["min_voltage"], 6)
            loss, = start["sync_losses"]
            self.assertEqual((loss["error"], loss["recovery_ms"]), (36, 30))
            log[2]["In Sync [38]"] = ([0, 1, 0, 0, 0, 0], 1)
            self.assertIsNone(server.ecu_startup()["a"]["starts"][0]["sync_losses"][0]["recovery_ms"])
            del log[2]["In Sync [38]"]
            log[2]["RPM [61]"] = ([0, 100, 0, 0, 100, 800], 1)
            a, b = server.ecu_startup()["a"]["starts"]
            self.assertIsNone(a["sync_losses"])
            self.assertEqual((a["window_ms"], b["window_ms"]), ([0, 10], [30, 120]))
            log[2]["RPM [61]"] = ([800]*6, 1)
            self.assertEqual(server.ecu_startup()["a"]["starts"], [])

    def test_vvt(self):
        log = ([0, 5, 12, 15, 20, 25], "ticks", {
            "Intake cam 1 ctrl duty [192]": ([0, 50, 50, 0, 0, 20], 1),
            "Intake cam 1 position [188]": ([10, 10, 8, 6, 10, 50], .5)})
        with patch.object(server, "recording", return_value=("a", log)):
            pulse, last = server.vvt_analysis(1)["a"]["events"]
            self.assertEqual(pulse["duration_ms"], 10)
            self.assertEqual(pulse["first_change_ms"], 7)
            self.assertEqual(pulse["peak_delta_deg"], -2)
            self.assertTrue(last["ends_at_boundary"])
            with self.assertRaises(ValueError):
                server.vvt_analysis(2)

    def test_ignore_sentinels(self):
        log = ([0, 1, 2, 3], "ticks", {"cam": ([9999, 100, -50, 9999], .1)})
        with patch.object(server, "recording", return_value=("a", log)):
            plain = server.ecu_logs(channels=["cam"])["a"]["channels"]["cam"]
            self.assertEqual(plain["max"], 999.9)
            self.assertNotIn("ignored_samples", plain)
            cam = server.ecu_logs(channels=["cam"], ignore={"cam": [999.9]},
                                  limits={"cam": [0, 20]})["a"]["channels"]["cam"]
            self.assertEqual([cam[k] for k in ("min", "max", "min_ms", "max_ms", "mean", "ignored_samples")],
                             [-5, 10, 2, 1, 2.5, 2])
            self.assertEqual((cam["outside_samples"], cam["first_outside_index"]), (1, 2))
            empty = server.ecu_logs(channels=["cam"], ignore={"cam": [999.9, 10, -5]})["a"]["channels"]["cam"]
            self.assertEqual([empty[k] for k in ("min", "max", "min_ms", "max_ms", "mean", "ignored_samples")],
                             [None, None, None, None, None, 4])
            for bad in ({"other": [1]}, {"cam": [float("nan")]}, {"cam": list(range(9))}):
                with self.assertRaises(ValueError):
                    server.ecu_logs(channels=["cam"], ignore=bad)

    def test_vvt_min_duty_with_fractional_scale(self):
        log = ([0, 5, 12, 15, 20, 25, 30, 35], "ticks", {
            "Intake cam 1 ctrl duty [192]": ([3, 8, 8, 3, 3, 3, 3, 3], .1),
            "Intake cam 1 position [188]": ([10, 10, 8, 6, 10, 10, 10, 10], .5)})
        with patch.object(server, "recording", return_value=("a", log)):
            pulse, = server.vvt_analysis(1, min_duty=.3)["a"]["events"]
            self.assertEqual((pulse["end_ms"], pulse["observed_until_ms"], pulse["peak_delta_deg"]), (15, 35, -2))

    def test_vvt_min_duty(self):
        log = ([0, 5, 12, 15, 20, 25], "ticks", {
            "Intake cam 1 ctrl duty [192]": ([30, 80, 80, 30, 30, 30], 1),
            "Intake cam 1 position [188]": ([10, 10, 8, 6, 10, 10], .5)})
        with patch.object(server, "recording", return_value=("a", log)):
            whole, = server.vvt_analysis(1)["a"]["events"]
            self.assertTrue(whole["starts_at_boundary"] and whole["ends_at_boundary"])
            pulse, = server.vvt_analysis(1, min_duty=30)["a"]["events"]
            self.assertEqual((pulse["duration_ms"], pulse["first_change_ms"], pulse["peak_delta_deg"]), (10, 7, -2))
            for bad in (-1, float("nan")):
                with self.assertRaises(ValueError):
                    server.vvt_analysis(1, min_duty=bad)

    def test_startup_offset(self):
        log = ([0, 10, 30, 60, 100, 120], "ticks", {
            "RPM [61]": ([0, 100, 0, 0, 100, 800], 1),
            "Battery voltage [21]": ([12, 7, 6, 10, 11, 13], 1)})
        with patch.object(server, "recording", return_value=("a", log)):
            page = server.ecu_startup(offset=1)["a"]
            self.assertEqual((page["total"], [s["window_ms"] for s in page["starts"]]), (2, [[30, 120]]))
            self.assertEqual(server.ecu_startup(offset=2)["a"]["starts"], [])
            with self.assertRaises(ValueError):
                server.ecu_startup(offset=-1)

    def test_shifts(self):
        log = ([0, 1, 3, 7, 9, 13], "ticks", {
            "status": ([0, 1, 2, 0, 0, 2], 1), "gear": ([2, 2, 3, 3, 3, 3], 1)})
        with patch.object(server, "recording", return_value=("a", log)):
            first, second = server.shift_analysis("status", "gear", idle=0)["a"]["events"]
            self.assertEqual((first["from_gear"], first["to_gear"], first["duration_ms"]), (2, 3, 6))
            self.assertEqual(second["pause_ms"], 6)
            self.assertIsNone(second["to_gear"])
            self.assertTrue(second["ends_at_boundary"])
            page = server.shift_analysis("status", "gear", idle=0, offset=1)["a"]
            self.assertEqual(page["events"], [second])
            with self.assertRaises(ValueError):
                server.shift_analysis("status", "gear", idle=0, offset=-1)

    def test_internal_logs(self):
        import struct
        from zipfile import ZipFile
        import lz4.frame

        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.multiple(server, DATA=root, SOURCES={}, WINE=None))
        raw = struct.pack("<II", 2, 3)
        for name, scale in [(b"RPM [61]", 1), (b"Log Timestamp [498]", .01)]:
            raw += bytes([len(name)]) + name + struct.pack("<f", scale)
        data = lz4.frame.compress(raw + struct.pack("<6h", -20, 0, 500, -1, 201, 199))
        (root / "a.maxxlog").write_bytes(data)
        with ZipFile(root / "b.MaxxECU-Zip-log", "w") as archive:
            archive.writestr("internal.maxxlog", data)
        with ZipFile(root / "c.MaxxECU-Zip-log", "w") as archive:
            archive.writestr("pc.MaxxECU-Log", b"unrelated")
        names = ["RPM [61]"]
        result = server.ecu_logs(channels=names, count=3, limits={names[0]: [-20, 400]})
        log = result["b.MaxxECU-Zip-log"]
        self.assertEqual(log["time_ms"], [0, 2.01, 4])
        self.assertEqual(log["effective_hz"], 500)
        self.assertEqual(log["max_interval_ms"], 2.01)
        rpm = log["channels"][names[0]]
        self.assertEqual(rpm["values"], [-20, 0, 500])
        self.assertEqual(rpm["first_outside_index"], 2)
        self.assertEqual(rpm["outside_samples"], 1)
        compared = server.ecu_logs(["a.maxxlog", "b.MaxxECU-Zip-log"])
        self.assertEqual(compared["a.maxxlog"], compared["b.MaxxECU-Zip-log"])
        events = server.ecu_events(names[0], "gt", 0, logs=list(compared))
        self.assertEqual(events["a.maxxlog"], events["b.MaxxECU-Zip-log"])
        self.assertTrue(server.ecu_plot(names).data.startswith(b"\x89PNG"))
        with self.assertRaises(ValueError):
            server.ecu_logs(["../a.maxxlog"])
        (root / "z.maxxlog").write_bytes(data[:-3])
        with self.assertRaises(ValueError):
            server.ecu_logs()

    @patch.object(server.time, "sleep")
    @patch.object(server, "wine_output", return_value=["347"])
    def test_download_matches_new_number_only(self, wine, sleep):
        from zipfile import ZipFile

        root = Path(self.enterContext(TemporaryDirectory()))
        old = root / "log_347_old.MaxxECU-Zip-log"
        new = root / "log_347_new.MaxxECU-Zip-log"
        old.write_bytes(b"old")
        self.enterContext(patch.multiple(server, DATA=root / "data",
                                        SOURCES={"ecu": {"path": root, "logs_only": True}}))
        server.DATA.mkdir()
        with self.assertRaisesRegex(RuntimeError, "Новый файл"):
            server.download_log()
        def start(*args, **kwargs):
            new.write_bytes(b"unfinished")
            return ["347"]
        wine.side_effect = start
        self.assertEqual(server.download_log()["status"], "pending")
        self.assertEqual(old.read_bytes(), b"old")
        def finish(*args, **kwargs):
            path = root / "log_347_latest.MaxxECU-Zip-log"
            with ZipFile(path, "w") as archive:
                archive.writestr("log.maxxlog", b"demo")
            return ["347"]
        wine.side_effect = finish
        with patch.object(server.ecu_log, "load", return_value=([0, 1], "clock", {})):
            self.assertEqual(server.download_log(), {"status": "ready", "samples": 2,
                                                     "file": "ecu/log_347_latest.MaxxECU-Zip-log"})

    def test_estimated_clock(self):
        import struct
        import lz4.frame

        data = lz4.frame.compress(struct.pack("<IIB3sfhh", 1, 2, 3, b"RPM", 1, 0, 10))
        times, clock, _ = server.ecu_log.decode(data, .1)
        self.assertEqual(list(times), [0, 100])
        self.assertIn("estimated", clock)
        with self.assertRaises(ValueError):
            server.ecu_log.decode(data)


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
                self.assertEqual({t.name for t in tools.tools} - {"live_window", "sample_panel"},
                                 {"collect", "tune", "trigger", "scope", "edit_tune",
                                  "ecu_logs", "ecu_plot", "ecu_events", "tune_diff",
                                  "ecu_startup", "vvt_analysis", "shift_analysis"})
                result = await client.call_tool("collect", {"terms": ["demo"]})
                data = result.structuredContent
                self.assertEqual(data["errors"], {})
                self.assertEqual(len(data["files"]), 3)
                self.assertEqual(data["files"]["b.MaxxECU-triggerlog"]["remaining"], 1)
                self.assertEqual(data["saved"]["settings"], {"Demo": "7"})
                self.assertEqual(data["saved"]["tables"]["Demo table"][0]["values"], "1,2")
                stale = await client.call_tool("edit_tune", {
                    "file": "demo.MaxxECU-save", "changes": [{"name": "Demo", "expected": "6", "value": "8"}],
                })
                self.assertTrue(stale.isError)
                self.assertFalse((root / "demo-edited.MaxxECU-save").exists())
                part = await client.call_tool("trigger", {"file": "b.MaxxECU-triggerlog", "start": 1})
                self.assertEqual(part.structuredContent["raw"], [[456, 1]])
                outside = await client.call_tool("scope", {"file": "../private.png"})
                self.assertTrue(outside.isError)


class TestStartup(unittest.TestCase):
    modules = ("server.py", "ecu_log.py", "chat_approval.py")
    tools = "import asyncio, server; print(sorted(t.name for t in asyncio.run(server.mcp.list_tools())))"

    def run_server(self, code, cwd=None, **env):
        return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                              cwd=cwd or Path(server.__file__).parent,
                              env={**os.environ, "MAXXECU_WINE": "", "MAXXECU_SOURCES": "{}", **env})

    def test_invalid_environment(self):
        for name, value in (("MAXXECU_SOURCES", "{bad"), ("MAXXECU_SOURCES", "[]"),
                            ("MAXXECU_SOURCES", '{"a":{"png":[]}}'), ("MAXXECU_SOURCES", '{"a/b":{"path":"x"}}'),
                            ("MAXXECU_SOURCES", '{"a":{"path":"x","png":"trigger_"}}'),
                            ("MAXXECU_SOURCES", '{"a":{"path":"x","png":[1]}}'),
                            ("MAXXECU_TERMS", '"x"'), ("MAXXECU_TERMS", "[1]")):
            result = self.run_server("import server", **{name: value})
            self.assertEqual(result.returncode, 1, value)
            self.assertTrue(result.stderr.startswith(name + ":"), result.stderr)
            self.assertNotIn("Traceback", result.stderr)

    def test_thread_attachments(self):
        code = "import server; print(sorted(server.files()))"
        with TemporaryDirectory() as home:
            home = Path(home).resolve()
            (home / "data").mkdir()
            folder = home / ".bb/thread-storage/thr_abc1/Attachments"
            folder.mkdir(parents=True)
            (folder / "shot.png").touch()
            (folder / "x.MaxxECU-triggerlog").write_bytes(b"1 0\n")
            (home / "other").mkdir()
            (home / "other" / "y.MaxxECU-triggerlog").write_bytes(b"1 0\n")
            env = {"HOME": str(home), "MAXXECU_DIR": str(home / "data")}
            listed = lambda **extra: self.run_server(code, **env, **extra).stdout.strip()
            self.assertEqual(listed(BB_THREAD_ID="thr_abc1"), "['thread/shot.png', 'thread/x.MaxxECU-triggerlog']")
            self.assertEqual(listed(BB_THREAD_ID="../thr_abc1"), "[]")
            self.assertEqual(listed(BB_THREAD_ID=""), "[]")
            own = json.dumps({"thread": {"path": str(home / "other")}})
            self.assertEqual(listed(BB_THREAD_ID="thr_abc1", MAXXECU_SOURCES=own), "['thread/y.MaxxECU-triggerlog']")

    def test_mac_tools_need_helpers(self):
        with TemporaryDirectory() as directory:
            for name in self.modules:
                shutil.copy(Path(server.__file__).parent / name, directory)
            listed = lambda: self.run_server(self.tools, cwd=directory).stdout
            self.assertNotIn("live_window", listed())
            self.assertNotIn("sample_panel", listed())
            if sys.platform == "darwin":
                (Path(directory) / "window-id").touch()
                self.assertIn("live_window", listed())
                self.assertNotIn("sample_panel", listed())
                (Path(directory) / "channels").touch()
                self.assertIn("sample_panel", listed())
