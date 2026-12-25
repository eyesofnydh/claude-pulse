"""Deterministic rollout, hook handoff and lifecycle tests. No user profiles."""
import json
import shutil
import sys
import tempfile
import time
import unittest
import uuid
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "windows"))
import codex_monitor as cm


def line(row):
    return (json.dumps(row) + "\n").encode()


def event(kind, at, row_type="event_msg", **data):
    return line({"timestamp": datetime.fromtimestamp(at, timezone.utc).isoformat(),
                 "type": row_type, "payload": {"type": kind, **data}})


class Rollouts(unittest.TestCase):
    def setUp(self):
        parent = Path(tempfile.gettempdir()).resolve()
        self.root = parent / ("watchwick-test-" + uuid.uuid4().hex)
        self.root.mkdir()
        def cleanup():
            if self.root.resolve().parent == parent and self.root.name.startswith("watchwick-test-"):
                shutil.rmtree(self.root)
        self.addCleanup(cleanup)
        self.home, self.pulse = self.root / "codex", self.root / "pulse"
        self.folder = self.pulse / "sessions.d"
        self.folder.mkdir(parents=True)
        self.path = self.home / "sessions/2021/01/01/rollout-test.jsonl"
        self.path.parent.mkdir(parents=True)
        self.sid = "codex--test"
        self.native = self.folder / self.sid
        self.local = self.folder / ("local-" + self.sid)
        self.start = int(time.time()) - 15
        self.header = {"id": "test", "source": "vscode", "originator": "codex_vscode",
                       "cwd": str(self.root / "project"), "base_instructions": "SECRET"}
        self.reset_file()
        self.monitor = cm.Monitor(self.home, self.pulse)
        self.addCleanup(self.monitor.close)

    def reset_file(self, **extra):
        self.path.write_bytes(line({"type": "session_meta", "payload": {**self.header, **extra}}))

    def add(self, kind, seconds=0, row_type="event_msg", **data):
        with self.path.open("ab") as f:
            f.write(event(kind, self.start + seconds, row_type, **data))

    def rows(self):
        return cm.merge_sessions([cm.record(p) for p in self.folder.iterdir()] +
                                 list(self.monitor.memory.values()))

    def current(self, now=15):
        self.monitor.tick(self.start + now)
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        return rows[0]

    def hook(self, state, second, **data):
        stamp = self.start + second
        self.native.write_bytes(line(dict(sessionId=self.sid, provider="codex", state=state,
                                          ts=int(stamp), eventMs=round(stamp * 1000), **data)))

    def test_no_hook_client_types_and_privacy(self):
        for source, origin, label in (("vscode", "codex_vscode", "VS Code"),
                                      ("vscode", "codex_work_desktop", "Desktop"),
                                      ("cli", "codex_cli_rs", "CLI")):
            self.reset_file(source=source, originator=origin)
            self.add("task_started", turn_id="SECRET")
            self.add("user_message", message="SECRET prompt")
            self.add("function_call", 1, "response_item", name="read_file", arguments="SECRET")
            current = self.current()
            self.assertEqual((current["entrypoint"], current["label"]), (label, "Reading files"))
            self.add("function_call_output", 2, "response_item", output="SECRET credentials")
            self.assertEqual(self.current()["state"], "thinking")
            self.add("custom_tool_call", 3, "response_item", name="apply_patch", input="SECRET")
            self.assertEqual(self.current()["label"], "Editing files")
            self.add("function_call", 4, "response_item", name="exec_command", arguments="SECRET")
            self.assertEqual(self.current()["label"], "Running command")
            self.add("function_call", 5, "response_item", name="SECRET")
            self.assertEqual(self.current()["label"], "Working")
            self.add("task_complete", 6, turn_id="SECRET", last_agent_message="SECRET")
            self.assertEqual(self.current()["turnMs"], 6000)
            text = self.local.read_text()
            self.assertNotIn("SECRET", text)
            self.assertNotIn(self.root.name, text)
            self.assertNotIn("transcript", text)
            self.path.unlink()

    def test_grace_delayed_hook_native_priority_and_no_token_double_count(self):
        self.add("task_started")
        self.monitor.tick(self.start + 1)
        self.assertFalse(self.local.exists())
        self.add("token_count", 1, info={"total_token_usage": {"total_tokens": 500}})
        self.assertEqual(self.current(2)["tokens"], 500)
        self.hook("tool", 3, label="Native", tokens=410)
        self.assertEqual(self.rows()[0]["label"], "Native")  # even before next poll
        self.assertEqual(self.current(5)["tokens"], 500)
        self.add("token_count", 5, info={"total_token_usage": {"total_tokens": 500}})
        self.add("task_complete", 6)
        self.assertEqual(self.current(7)["state"], "tool")
        self.assertEqual(self.current(8)["state"], "done")  # lost Stop hook
        self.hook("done", 9, label="Native stop", tokens=500)
        self.assertEqual(self.rows()[0]["label"], "Native stop")
        self.assertEqual(self.current()["tokens"], 500)
        self.assertFalse((self.pulse / "usage.d").exists())
        self.monitor.close()
        self.assertEqual(self.rows()[0]["label"], "Native stop")

    def test_previous_stop_does_not_mask_a_new_turn_or_busy_stream(self):
        self.hook("done", -1)
        self.add("task_started", turn_id="a")
        self.assertEqual(self.current(2)["state"], "thinking")
        self.hook("thinking", 3)
        for tick in range(4, 10):
            self.add("function_call", tick, "response_item", name="exec_command")
            s = self.current(tick)
        self.assertEqual(s["state"], "tool")
        self.hook("done", 10)
        self.assertEqual(self.rows()[0]["state"], "done")
        self.assertEqual(self.current()["state"], "done")

    def test_only_explicit_approval_and_dismissal(self):
        self.add("task_started")
        self.add("agent_message", 1, message="Approve this?")
        self.assertEqual(self.current()["state"], "thinking")
        self.add("exec_approval_request", 2)
        self.assertEqual(self.current()["state"], "permission")
        self.hook("permission", 3, waitSince=self.start + 3)
        self.add("agent_reasoning", 4)
        self.assertEqual(self.current(1200)["state"], "permission")
        self.add("exec_approval_response", 1201)
        self.assertEqual(self.current(1205)["state"], "thinking")
        self.add("turn_aborted", 1206)
        self.assertEqual(self.current(1210)["label"], "Interrupted")

    def test_duplicate_events_late_stop_and_out_of_order_turns(self):
        self.add("task_started", turn_id="first")
        self.add("turn_aborted", 1, turn_id="first")
        self.add("task_complete", 1, turn_id="first")
        self.assertEqual(self.current()["label"], "Interrupted")
        self.add("task_started", 3, turn_id="second")
        self.add("task_complete", 4, turn_id="first")
        self.add("task_started", 5, turn_id="second")
        self.assertEqual(self.current()["startedAt"], self.start + 3)
        self.add("turn_failed", 6, turn_id="second")
        self.add("turn_complete", 2, turn_id="second")
        self.assertEqual(self.current()["state"], "error")
        self.add("turn_started", 8, turn_id="third")
        self.add("task_complete", 10, turn_id="third")
        first = self.current()
        self.add("task_complete", 11, turn_id="third")
        self.assertEqual(first, self.current())

    def test_split_malformed_large_lines_rotation_and_incremental_read(self):
        self.add("task_started")
        self.assertEqual(self.current()["state"], "thinking")
        tail = self.monitor.tails[self.path]
        old = tail.offset
        with patch.object(Path, "open", side_effect=AssertionError("reread")):
            tail.read(self.path, self.home, self.path.stat(), round(time.time()*1000))
        self.assertEqual(tail.offset, old)
        last = event("turn_aborted", self.start + 4)
        with self.path.open("ab") as f:
            f.write(b'{"type":"event_msg"broken}\n' + b'x' * (cm.MAX_LINE + 50) + b'\n' + last[:-1])
        self.assertEqual(self.current()["state"], "thinking")
        with self.path.open("ab") as f:
            f.write(b"\n")
        self.assertEqual(self.current()["label"], "Interrupted")
        self.reset_file()
        self.add("task_started", 5)
        self.assertEqual(self.current()["startedAt"], self.start + 5)
        self.path.rename(self.path.with_suffix(".old"))
        self.reset_file()
        self.add("turn_failed", 7)
        self.assertEqual(self.current()["state"], "error")

    def test_restart_crash_recovery_session_end_and_expiry(self):
        self.add("task_started")
        first = self.current()
        restart = cm.Monitor(self.home, self.pulse)
        restart.tick(self.start + 18)
        self.assertEqual(self.rows(), [first])
        self.assertEqual(len(restart.owned), 1)
        restart.close()
        self.assertFalse(self.local.exists())
        self.monitor.ended.mkdir()
        (self.monitor.ended / self.sid).write_bytes(line({"closedMs": (self.start + 19) * 1000}))
        self.monitor.tick(self.start + 20)
        self.assertEqual(self.rows(), [])
        self.add("task_started", 22)
        self.assertEqual(self.current(26)["state"], "thinking")
        self.monitor.tick(self.start + 930)
        self.assertEqual(self.rows(), [])

    def test_background_jobs_cloud_messages_and_foreign_files_ignored(self):
        for bad in ({"source": {"subagent": {}}}, {"source": "cloud"}, {"agent_id": "child"},
                    {"cwd": str(self.home / "memories")}, {"id": "../unsafe"}, {"id": "a/b"}):
            self.reset_file(**bad)
            self.add("task_started")
            self.monitor.tick(self.start + 15)
            self.assertFalse(self.rows())
        self.reset_file()
        self.add("message", 0, "response_item", role="user", content="not an activity signal")
        self.monitor.tick(self.start + 15)
        self.assertFalse(self.rows())
        self.local.write_bytes(b'{"owner":"unrelated"}')
        self.add("task_started", 1)
        self.monitor.tick(self.start + 15)
        self.monitor.close()
        self.assertEqual(cm.record(self.local), {"owner":"unrelated"})

    def test_read_only_profile_and_shutdown(self):
        self.add("task_started")
        with patch.object(self.monitor, "_publish", side_effect=PermissionError):
            self.assertEqual(self.current()["state"], "thinking")
            self.assertFalse(self.local.exists())
        self.monitor.start(lambda extra: self.rows())
        thread = self.monitor.thread
        self.monitor.start(lambda extra: [])
        self.assertIs(self.monitor.thread, thread)
        for _ in range(100):
            if self.monitor.latest:
                break
            time.sleep(0.01)
        self.assertTrue(self.monitor.latest)
        self.monitor.close()
        self.assertFalse(thread.is_alive())
        self.assertFalse(self.local.exists())


if __name__ == "__main__":
    unittest.main()
