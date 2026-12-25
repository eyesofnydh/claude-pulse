#!/usr/bin/env python3
# =============================================================================
# Watchwick — macOS menu bar renderer
# -----------------------------------------------------------------------------
# A native menu-bar item that follows the busiest Claude Code session. It reads
# the SAME session files as every other renderer, so this is just a port of
# core/state.js into Python — proof that the renderer is interchangeable.
#
#   pip install rumps
#   python3 menubar/menubar.py
#
# To run at login, use the included `menubar/com.you.watchwick.plist` (a LaunchAgent)
# or wrap it with py2app later. Quit from the menu.
#
# Menu bar title cycles a spinner while working, shows a ● when a session needs
# approval, and a ✦ at rest. The dropdown lists every live session with its
# timer and surface, matching the web/terminal views.
# =============================================================================
import os, json, time, glob, subprocess

try:
    import rumps
except ImportError:
    raise SystemExit("Watchwick menu bar needs rumps:  pip install rumps")

ROOT = os.environ.get("PULSE_DIR", os.path.expanduser("~/.claude/pulse"))
SESSIONS_DIR = os.path.join(ROOT, "sessions.d")

STALE_SEC = 900
PERMISSION_STALE_SEC = 7200
HIDE_IDLE_AFTER_SEC = 900
PRIORITY = {"permission": 3, "tool": 2, "thinking": 2, "error": 1, "waiting": 1, "idle": 0, "done": 0}
SPINNER = ["◐", "◓", "◑", "◒"]


def pri(s):
    return PRIORITY.get(s.get("state"), 0)


def now():
    return int(time.time())


# ---- core port (mirrors core/state.js) --------------------------------------
VALID_STATES = ("thinking", "tool", "idle", "done", "error", "permission", "waiting")


def load():
    out = []
    try:
        files = [f for f in glob.glob(os.path.join(SESSIONS_DIR, "*")) if not f.endswith(".tmp")]
    except OSError:
        return out
    for f in files:
        try:
            with open(f, "r", encoding="utf-8") as fh:
                txt = fh.read().strip()
            if not txt:
                continue
            s = json.loads(txt)
            # Same checks as core/state.js load(): a JSON object with a known state.
            if not isinstance(s, dict) or s.get("state") not in VALID_STATES:
                continue
            ts = s.get("ts")
            if isinstance(ts, bool) or not isinstance(ts, (int, float)):
                s["ts"] = 0
            if not s.get("sessionId"):
                s["sessionId"] = os.path.basename(f)
            out.append(s)
        except (OSError, ValueError):
            pass
    return out


def effective(s, t):
    st = s.get("state")
    if st in ("thinking", "tool", "permission"):
        limit = PERMISSION_STALE_SEC if st == "permission" else STALE_SEC
        if t - s.get("ts", 0) > limit:
            s = dict(s, state="idle", label="", startedAt=0, turnMs=0, waitSince=0)
    return s


def snapshot():
    t = now()
    sessions = load()
    by_sid = {}
    for raw in sessions:
        eff = effective(raw, t)
        key = eff.get("sessionId") or id(eff)
        cur = by_sid.get(key)
        if cur is None or pri(eff) > pri(cur) or (pri(eff) == pri(cur) and eff.get("ts", 0) > cur.get("ts", 0)):
            by_sid[key] = eff
    alls = sorted(by_sid.values(), key=lambda s: (pri(s), s.get("ts", 0)), reverse=True)

    def resting(s):
        return s.get("state") not in ("permission", "thinking", "tool")

    shown = [s for s in alls if not (s.get("entrypoint") == "claude-desktop" and not s.get("started") and resting(s))]
    visible = [s for s in shown if not (resting(s) and t - s.get("ts", 0) > HIDE_IDLE_AFTER_SEC)]
    if not visible and shown:
        visible = [max(shown, key=lambda s: s.get("ts", 0))]
    # Count only visible sessions, as core/state.js snapshot() does.
    active = sum(1 for s in visible if pri(s) >= 2)
    return visible[0] if visible else {"state": "idle"}, active, visible, t


def fmt_dur(sec):
    if sec <= 0:
        return ""
    m, s = divmod(sec, 60)
    return f"{m}m {s}s" if m else f"{s}s"


def fmt_tok(n):
    if not n:
        return ""
    if n >= 1000:
        return f"{n/1000:.0f}k" if n >= 10000 else f"{n/1000:.1f}k"
    return str(n)


# ---- the app ----------------------------------------------------------------
class Watchwick(rumps.App):
    def __init__(self):
        super().__init__("✦", quit_button=None)
        self.frame = 0
        self.menu = ["(no sessions)", None, rumps.MenuItem("Quit Watchwick", callback=rumps.quit_application)]
        rumps.Timer(self.tick, 0.5).start()

    def tick(self, _):
        self.frame += 1
        best, active, sessions, t = snapshot()
        st = best.get("state", "idle")

        # menu-bar title
        if st == "permission":
            title = "●"
        elif st == "error":
            title = "✕"
        elif st in ("tool", "thinking"):
            title = SPINNER[self.frame % len(SPINNER)]
        elif st == "done":
            title = "✓"
        else:
            title = "✦"
        if active > 1:
            title += f" {active}"
        self.title = title

        # dropdown: one row per session, then Quit
        self.menu.clear()
        if not sessions:
            self.menu.add(rumps.MenuItem("No live sessions"))
        else:
            for s in sessions:
                icon = {"permission": "●", "error": "✕", "tool": "▸", "thinking": "▸", "done": "✓"}.get(s.get("state"), "·")
                name = s.get("name") or s.get("project") or "session"
                surface = {"codex":"Codex","gemini":"Gemini CLI"}.get(s.get("provider"),"Claude Code")
                if s.get("state") == "permission":
                    right = "needs approval"
                elif s.get("state") == "error":
                    right = "failed"
                elif s.get("startedAt"):
                    right = fmt_dur(t - s["startedAt"])
                else:
                    right = ""
                tok = fmt_tok(s.get("tokens", 0))
                label = f"{icon}  {name[:30]}   {s.get('project','')}  {right}  {surface}".rstrip()
                if tok:
                    label += f"  · {tok}"
                item = rumps.MenuItem(label, callback=self.open_session)
                item._session = s
                self.menu.add(item)
        self.menu.add(None)
        self.menu.add(rumps.MenuItem("Quit Watchwick", callback=rumps.quit_application))

    def open_session(self, sender):
        # Bring the session's folder to Finder as a simple "jump to" action.
        # (Opening the exact editor tab needs the editor's URI handler; left as
        #  an extension — see README "Jump to a session".)
        s = getattr(sender, "_session", None)
        if s and s.get("cwd"):
            subprocess.Popen(["open", "--", s["cwd"]])


if __name__ == "__main__":
    Watchwick().run()
