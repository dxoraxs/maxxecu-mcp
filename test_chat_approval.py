import unittest
from unittest.mock import patch

import chat_approval as chat
import server


class TestChatApproval(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.multiple(chat, THREAD="test", CLI="bb", _pending={}))
        self.dialog = self.enterContext(patch.object(server, "confirm_edit", return_value=False))
        self.wine = self.enterContext(patch.object(server, "wine_output"))
        self.wine.return_value = ["id\tMTune OFFLINE\tPage\tBank 1\tDemo\tdegrees\t7"]
        self.enterContext(patch.object(server, "russian_dialog", return_value=True))
        self.bb = self.enterContext(patch.object(chat, "_bb"))
        previous = {"id": "question"}
        self.reply = {"id": "response", "createdAt": 1000, "input": [{"type": "text", "text": "Меняй!"}]}
        self.bb.side_effect = [[previous], [self.reply, previous]]
        preview = server.edit_window("id", "7", "8", preview=True)
        self.assertIn("7 → 8", preview["proposal"])
        self.assertIn("двигатель остановлен", preview["proposal"])
        self.dialog.assert_not_called()
        self.wine.assert_called_once_with("MTuneFields.exe")
        self.message = {"type": "agentMessage", "text": preview["proposal"]}
        self.request = {"initiator": "user", "senderThreadId": None, "target": {"kind": "new-turn"},
                        "input": self.reply["input"], "requestId": "req"}
        events = [
            {"type": "item/completed", "scope": "prior", "data": {"item": self.message}},
            {"type": "turn/completed", "scope": "prior", "data": {"status": "completed"}},
            {"type": "client/turn/requested", "createdAt": 1000, "data": self.request},
            {"type": "turn/input/accepted", "data": {"clientRequestId": "req"}},
        ]
        self.enterContext(patch.object(chat, "_recent_events", return_value=events))

    def test_one_edit_only(self):
        self.wine.side_effect = [self.wine.return_value, ["8"], self.wine.return_value]
        self.assertTrue(server.edit_window("id", "7", "8")["entered"])
        self.dialog.assert_not_called()
        self.assertFalse(server.edit_window("id", "7", "8")["entered"])
        self.dialog.assert_called_once()

    def test_negative_reply(self):
        self.reply["input"][0]["text"] = "не меняй"
        self.assertFalse(server.edit_window("id", "7", "8")["entered"])
        self.dialog.assert_called_once()

    def test_other_thread(self):
        self.request["senderThreadId"] = "other"
        self.assertFalse(server.edit_window("id", "7", "8")["entered"])

    def test_changed_proposal(self):
        self.message["text"] = self.message["text"].replace("7 → 8", "7 → 9")
        self.assertFalse(server.edit_window("id", "7", "8")["entered"])

    def test_different_value(self):
        self.assertFalse(server.edit_window("id", "7", "9")["entered"])
        self.dialog.assert_called_once()
