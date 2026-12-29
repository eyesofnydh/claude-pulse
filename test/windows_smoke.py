"""Run explicitly on a Windows desktop. Uses the real Tk pill and a disposable profile."""
import json
import os
import runpy
import subprocess
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import test_codex_monitor as fixtures

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform == "win32", "requires the Windows desktop")
class Widget(unittest.TestCase):
    setUp = fixtures.Rollouts.setUp
    add = fixtures.Rollouts.add
    reset_file = fixtures.Rollouts.reset_file
    hook = fixtures.Rollouts.hook

    def test_tool_words(self):
        word = runpy.run_path(str(ROOT / "windows/pill.pyw"))["tool_word"]
        for tool, want in (("Read", "Reading"), ("Edit", "Editing"), ("Bash", "Running"), ("Grep", "Finding"),
                           ("run_shell_command", "Running"), ("mcp__x__y", "Working")):
            # the label can be an agent's own description, so it must never decide the word
            self.assertEqual(word({"tool": tool, "label": "Reading files"}), want)
        self.assertEqual(word({"label": "secret-plan.txt"}), "Working")

    def test_side_words_hold(self):
        ui = runpy.run_path(str(ROOT / "windows/pill.pyw"))
        pill = SimpleNamespace(words={}, prefs={}, pref=lambda key: False)
        say = lambda state, tool="", **k: ui["Pill"].side_word(pill, dict(provider="claude", state=state, tool=tool, **k))[1]
        with patch("time.monotonic") as clock:
            clock.return_value = 100.0
            self.assertEqual(say("tool", "Read"), "Reading")
            clock.return_value = 101.0
            self.assertEqual(say("tool", "Edit"), "Editing")
            clock.return_value = 101.4
            self.assertEqual(say("thinking"), "Editing")                     # too soon: held
            self.assertEqual(say("permission"), "Approve")                   # never held back
            self.assertEqual(say("tool", "Bash"), "Running")
            self.assertEqual(say("tool", "Bash", stuck="no output"), "Stuck")
            self.assertEqual(say("done"), "Done")
            self.assertEqual(say("idle", label="Interrupted"), "Stopped")
            self.assertEqual(say("tool", "Bash"), "Running")
            pill.prefs["privacy"] = True
            self.assertEqual(say("tool", "Bash"), "Working")
            self.assertEqual(say("thinking"), "Working")

    def test_session_dots(self):
        ui = runpy.run_path(str(ROOT / "windows/pill.pyw"))
        Pill = ui["Pill"]
        make = lambda sid, state, **k: dict(sessionId=sid, state=state, provider="claude", **k)
        pill = SimpleNamespace(unseen={"b"}, filter_provider="codex", snap={"visible": [
            make("a", "tool"), make("b", "done"), make("c", "done"), make("d", "permission"), make("e", "error")]})
        pill.agent_sessions = lambda prov: Pill.agent_sessions(pill, prov)
        dots = lambda: Pill.agent_dots(pill, "claude")
        self.assertEqual(dots(), ["ask", "failed", "new", "busy", "idle"])
        Pill.mark_seen(pill)                                                 # another agent's list
        self.assertIn("new", dots())
        pill.filter_provider = "claude"
        Pill.mark_seen(pill)
        self.assertNotIn("new", dots())
        pill.snap["visible"] = [make("a", "tool")]
        self.assertEqual(dots(), [])                                         # one session: no dots
        # unseen results outlive the usual 15 minutes, for up to an hour
        for age, listed in ((1800, True), (4000, False)):
            old = make("old", "done", ts=time.time() - age)
            fresh = make("a", "tool", ts=time.time())
            with patch.dict(ui["snapshot"].__globals__, load=lambda: [old, fresh]):
                self.assertEqual(ui["snapshot"]((), {"old"})["count"], 2 if listed else 1)
                self.assertEqual(ui["snapshot"]()["count"], 1)

    def test_size_and_tour(self):
        ui = runpy.run_path(str(ROOT / "windows/pill.pyw"))
        Pill, saved = ui["Pill"], []
        for value, want in (("L", "L"), (None, "M"), ("junk", "M"), ([], "M")):   # a damaged file means medium
            self.assertEqual(Pill.size(SimpleNamespace(prefs={"size": value})), want)
        pill = SimpleNamespace(prefs={}, tour_step=0, update_tour=lambda: None, hide_tour=lambda: None)
        pill.end_tour = lambda: Pill.end_tour(pill)
        with patch.dict(Pill.end_tour.__globals__, save_prefs=lambda p: saved.append(dict(p))):
            for step in (1, 2):
                Pill.tour_next(pill)
                self.assertEqual((pill.tour_step, saved), (step, []))
            Pill.tour_next(pill)
        self.assertIsNone(pill.tour_step)
        self.assertEqual(saved, [{"toured": True}])                          # finished: never shown by itself again

    def test_live_handoff(self):
        prefs = self.pulse / "pill.json"
        prefs.write_text(json.dumps(dict(festive=False, sound=True, toasts=True, notify=True,
                                         dock="right", peek=True, light=False, toured=True)))
        original = prefs.read_bytes()
        self.start = int(time.time()) - 60
        self.add("task_started", turn_id="turn")
        self.add("function_call", 1, "response_item", name="read_file")
        self.add("token_count", 2, info={"total_token_usage":{"total_tokens":125}})
        with patch.dict(os.environ, {"PULSE_DIR": str(self.pulse), "CODEX_HOME": str(self.home)}):
            ui = runpy.run_path(str(ROOT / "windows/pill.pyw"))
            ui["dpi_aware"]()
            pill = ui["Pill"]()
            errors = []
            def fail(_, exc, tb):
                errors.append(exc.with_traceback(tb))
                pill.root.quit()
            pill.root.report_callback_exception = fail
            deadline = time.monotonic() + 15
            steps = []
            def check():
                self.assertLess(time.monotonic(), deadline, f"stalled after {steps}")
                current = pill.snap["best"]
                state = current.get("state")
                if current.get("sessionId"):
                    self.assertEqual(pill.snap["count"], 1)
                    self.assertEqual(current["tokens"], 125)
                    self.assertEqual(pill.side_slots()[0][1], 1)
                if not steps and state == "tool":
                    self.assertEqual(current["label"], "Reading files")
                    self.assertEqual(ui["tool_word"](current), "Reading")
                    self.assertTrue(pill.c.find_all())
                    self.assertTrue(pill.root.winfo_ismapped())
                    self.assertEqual(pill.describe()[-1], "codex")
                    # Compare both real Node readers with this same live sidecar.
                    js = """const {createServer}=require('./server/serve');
                    const app=createServer().listen(0,'127.0.0.1',async()=>{
                      const s=await (await fetch('http://127.0.0.1:'+app.address().port+'/state')).json();
                      console.log(JSON.stringify(s));app.close();
                    });"""
                    for command in (["node", "term/glance.js", "--json"], ["node", "-e", js]):
                        result = json.loads(subprocess.check_output(command, cwd=ROOT, timeout=5))
                        self.assertEqual((result["active"], result["count"]), (1, 1))
                        self.assertEqual(result["best"]["label"], current["label"])
                        self.assertEqual(result["best"]["tokens"], 125)
                    self.add("exec_approval_request", 3)
                    steps.append("tool")
                elif steps == ["tool"] and state == "permission":
                    self.hook("permission", 4, waitSince=self.start + 4)
                    steps.append("approval")
                elif len(steps) == 2 and state == "permission" and not current.get("observer"):
                    self.assertEqual(notify.call_count, 1)
                    self.add("task_complete", 5, turn_id="turn")
                    steps.append("native approval")
                elif len(steps) == 3 and state == "done":
                    self.assertEqual(pill.toast_n, 1)
                    self.hook("done", 6, label="Native stop", tokens=125)
                    steps.append("fallback done")
                elif len(steps) == 4 and current.get("label") == "Native stop":
                    self.assertEqual(pill.toast_n, 1)
                    self.assertEqual(sound.call_count, 1)
                    self.assertEqual(notify.call_count, 1)
                    self.add("turn_started", 8, turn_id="new")
                    steps.append("native done")
                elif len(steps) == 5 and state == "thinking":
                    self.add("turn_aborted", 10, turn_id="new")
                    steps.append("next turn")
                elif len(steps) == 6 and current.get("label") == "Interrupted":
                    self.assertEqual(sound.call_count, 1)
                    self.assertEqual(pill.toast_n, 1)
                    steps.append("interrupted")
                    pill.root.quit()
                    return
                pill.root.after(60, check)
            with patch.object(ui["winsound"], "PlaySound") as sound, \
                    patch.object(pill.notifier, "show", return_value=True) as notify:
                try:
                    pill.root.after(80, check)
                    pill.root.mainloop()
                finally:
                    pill.root.destroy()
                    pill.monitor.close()
            if errors:
                raise errors[0]
            self.assertEqual(steps[-1], "interrupted")
            self.assertFalse(pill.monitor.thread.is_alive())
            self.assertFalse(self.local.exists())
            self.assertEqual(prefs.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
