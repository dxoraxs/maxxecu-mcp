"""One pending edit per stdio server. Only bb supplies the user's reply."""
import json
import os
import re
import subprocess
import time

THREAD = os.getenv("BB_THREAD_ID")
CLI = os.getenv("BB_CLI")
_pending = {}
_UNAVAILABLE = (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, IndexError)


def _bb(*args):
    result = subprocess.run([CLI, "thread", *args, "--json"], capture_output=True,
                            text=True, check=True, timeout=4)
    return json.loads(result.stdout)


def _recent_events():
    # bb's JSON log is oldest-first. Locate the last page without loading the full chat.
    def page(start, count):
        return _bb("log", THREAD, "--after-seq", str(start), "--limit", str(count))

    low, high = 0, 128
    while page(high, 1):
        low, high = high, high * 2
    while high - low > 64:
        middle = (low + high) // 2
        if page(middle, 1):
            low = middle
        else:
            high = middle
    events = page(max(0, low - 128), 193)
    return events if len(events) < 193 else []


def _matches(events, proposal, reply):
    # Require an accepted human turn immediately following the visible proposal.
    requests = [i for i, e in enumerate(events) if e["type"] == "client/turn/requested"]
    if not requests:
        return False
    i = requests[-1]
    request = events[i]["data"]
    if (request["initiator"] != "user" or request["senderThreadId"] is not None
            or request.get("originPluginId") or request["target"]["kind"] != "new-turn"
            or request["input"] != reply["input"]
            or abs(events[i]["createdAt"] - reply["createdAt"]) > 1000):
        return False
    accepted = [e for e in events[i+1:] if e["type"] == "turn/input/accepted"]
    if (len(accepted) != 1 or accepted[0]["data"]["clientRequestId"] != request["requestId"]
            or any(e["type"] == "turn/completed" for e in events[i+1:])):
        return False
    prior = [e for e in events[:i] if e["type"] == "turn/completed"]
    if not prior or prior[-1]["data"]["status"] != "completed":
        return False
    messages = [e["data"]["item"]["text"] for e in events[:i]
                if e["scope"] == prior[-1]["scope"] and e["type"] == "item/completed"
                and e["data"]["item"]["type"] == "agentMessage"]
    return bool(messages and messages[-1].strip().endswith(proposal)
                and messages[-1].count("Для этой правки без окна") == 1)


def propose(key, description):
    _pending.clear()
    fallback = {"preview": description, "approval": "Потребуется системное окно"}
    if not THREAD or not CLI:
        return fallback
    try:
        prompt_id = _bb("history", THREAD, "--limit", "1")[0]["id"]
    except _UNAVAILABLE:
        return fallback
    proposal = f"```\n{description}\n```\nДля этой правки без окна ответь «Меняй»."
    _pending["edit"] = (key, proposal, prompt_id, time.monotonic())
    return {"proposal": proposal, "instruction": "Закончи ответ этим блоком дословно. Дождись следующего сообщения."}


def approved(key):
    pending = _pending.pop("edit", None)
    if not pending or pending[0] != key or time.monotonic() - pending[3] > 300:
        return False
    try:
        reply, previous = _bb("history", THREAD, "--limit", "2")
        if previous["id"] != pending[2] or len(reply["input"]) != 1:
            return False
        part = reply["input"][0]
        if part["type"] != "text" or not re.fullmatch(r"меняй[.!]?", part["text"].strip(), re.I):
            return False
        return _matches(_recent_events(), pending[1], reply)
    except _UNAVAILABLE:
        return False
