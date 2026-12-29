#!/usr/bin/env pythonw
# =============================================================================
# Watchwick — Windows notch widget (macOS Dynamic-Island / notch inspired)
# -----------------------------------------------------------------------------
# An always-on-top dark panel that hangs from the top-center of the screen with
# concave "ears", and follows the busiest coding agent session. Same data as
# every other renderer: it reads ~/.claude/pulse/sessions.d (a straight port of
# core/state.js, like the Mac menu bar). Standard library only (tkinter + ctypes).
#
#   pythonw windows\pill.pyw          (no console window)
#
#   - docks to the top edge as a notch; drag it down to float as a rounded card,
#     drag back near the top to re-dock (release near the top snaps it in)
#   - drop it near the right screen edge to dock it as a vertical side panel: one mascot
#     per agent (state word only while it needs a look); right-click for the list; drag out to undock
#   - mascots: Clawd (Claude Code), Cody (Codex), Gem (Gemini CLI) — originals, not brand logos
#   - multi-monitor: docks, snaps and auto-hide work on whichever screen it sits on
#   - click to open the session list (click again to close); hover does not open it
#   - per-agent progress rings when several sessions are active at once
#   - amber pulse = approval needed, green check = done, red = failed
#   - festive mode (auto in December): snow, string lights, a santa hat,
#     a little snowman and a pine/berry/gold palette; toggle it in the footer
#   - Ctrl+Alt+P shows/hides the widget from anywhere
#   - auto-hides over fullscreen apps; a footer "DND" toggle hides it on demand
#   - the position, theme and toggles are remembered in ~/.claude/pulse/pill.json
#   - only one copy runs at a time, so launching it again is harmless
# =============================================================================
import io, os, sys, json, time, glob, math, random, ctypes, threading
from ctypes import wintypes
import winsound
import tkinter as tk
import tkinter.font as tkfont
from process_table import process_table
from codex_monitor import Monitor, merge_sessions

ROOT = os.environ.get("PULSE_DIR", os.path.join(os.path.expanduser("~"), ".claude", "pulse"))
SESSIONS_DIR = os.path.join(ROOT, "sessions.d")
PREFS_FILE = os.path.join(ROOT, "pill.json")

# ---- palette -----------------------------------------------------------------
def theme(light):
    global ACCENT, AMBER, OK, RED, PANEL, PANEL2, LINE, EDGE, TEXT, DIM, FAINT
    if light:
        ACCENT, AMBER, OK, RED = "#00664b", "#854700", "#1f56a8", "#a82a1f"
        PANEL, PANEL2, LINE, EDGE = "#f5f0e6", "#e9e1d2", "#dbd1be", "#b3a68f"   # warm ivory
        TEXT, DIM, FAINT = "#231f1a", "#524a3f", "#655c50"
    else:
        ACCENT, AMBER, OK, RED = "#6fe8c3", "#ffc77e", "#83b8ff", "#ff8f8f"
        PANEL, PANEL2, LINE, EDGE = "#111317", "#22252c", "#343943", "#565d6b"   # near-black notch panel, lighter rim
        TEXT, DIM, FAINT = "#f4f6fa", "#b4bcca", "#8b93a3"


# ---- festive (Christmas) --------------------------------------------------------
# Decoration colours are fixed (not theme-derived) so the snow/lights/snowman read
# the same in light and dark. festive_palette() tints the pill + panel on top of the
# base theme when festive mode is on.
BERRY = "#e5484d"   # red bulbs, hat, scarf
GOLD = "#ffcf5c"    # warm bulb
HOLLY = "#4fd18b"   # green bulb
ICE = "#7fd0ff"     # blue bulb
PLUM = "#c08cff"    # violet bulb
SNOWC = "#ffffff"   # snow + snowman body
FLURRY = "#dbe7e0"  # faint snow
WIRE = "#44504a"    # light string
COAL = "#2b2f33"    # snowman eyes/buttons
CARROT = "#ff8c3b"  # snowman nose
BULBS = (BERRY, GOLD, HOLLY, ICE, PLUM)
SNOW_FLAKES = 10        # falling flakes inside the capsule (was 22): a light, calm snowfall
SNOW_SPEED = (8, 20)    # fall speed range, px/s at 100% scaling (was 13-34)

# "Jingle Bells" opening phrase as (frequency Hz, duration ms); played on completion
# when festive + sound are both on. winsound.Beep is synchronous, so it runs on a
# throwaway thread guarded by a lock, so overlapping completions don't stack jingles.
JINGLE = ((659, 120), (659, 120), (659, 260), (659, 120), (659, 120), (659, 260),
          (659, 120), (784, 120), (523, 150), (587, 120), (659, 420))
_jingle_lock = threading.Lock()


def play_jingle():
    if not _jingle_lock.acquire(blocking=False):
        return
    def run():
        try:
            for freq, dur in JINGLE:
                winsound.Beep(freq, dur)
        except Exception:
            pass
        finally:
            _jingle_lock.release()
    threading.Thread(target=run, daemon=True).start()


def festive_palette(light):
    global ACCENT, OK, RED, AMBER, PANEL, PANEL2, LINE, EDGE, TEXT, DIM, FAINT
    if light:
        ACCENT, OK, RED, AMBER = "#00664b", "#00664b", "#a82a1f", "#854700"
        PANEL, PANEL2, LINE, EDGE = "#f5f0e6", "#e9e1d2", "#dbd1be", "#b3a68f"
        TEXT, DIM, FAINT = "#231f1a", "#524a3f", "#655c50"
    else:
        ACCENT, OK, RED, AMBER = "#5de89b", "#5de89b", "#ff7a7a", "#ffc77e"
        PANEL, PANEL2, LINE, EDGE = "#101d16", "#1b3226", "#2f4a3a", "#4d7a62"
        TEXT, DIM, FAINT = "#eef7f0", "#bcd6c6", "#8caa99"


def agent(s):
    return {"claude": "Claude Code", "codex": "Codex", "gemini": "Gemini CLI"}.get(s.get("provider"), "Claude Code")


def mascot_kind(s):
    # Claude Code gets Clawd, Codex gets Cody, Gemini gets Gem; anything else keeps a glyph + name.
    p = s.get("provider", "claude")
    return p if p in ("claude", "codex", "gemini") else None


# One word (short enough for the side bar) for what a busy agent is doing, by tool name (as in
# hooks/update.js). Codex sessions read from its own logs have no tool name, only one of
# codex_monitor's fixed labels.
TOOL_WORDS = {name: word for word, names in {
    "Reading": "Read read_file list_directory",
    "Finding": "Grep Glob grep glob search_file_content WebSearch WebFetch web_fetch google_web_search",
    "Editing": "Edit Write MultiEdit NotebookEdit apply_patch replace write_file",
    "Running": "Bash PowerShell shell shell_command exec_command run_shell_command"}.items() for name in names.split()}
LABEL_WORDS = {"Reading files": "Reading", "Searching": "Finding", "Searching web": "Finding",
               "Editing files": "Editing", "Running command": "Running"}


def tool_word(s):
    return (TOOL_WORDS.get(s["tool"]) if s.get("tool") else LABEL_WORDS.get(s.get("label"))) or "Working"


# Side dock session dots, most important first: (state, dark-theme colour, light-theme colour).
DOTS = (("ask", "#ff9a3d", "#d95f00"), ("failed", "#ff6b6b", "#c4281c"), ("new", "#4fd18b", "#16884a"),
        ("busy", "#ffd166", "#c99400"), ("idle", "#6b7280", "#a89e8c"))
DOT_RANK = {kind: i for i, (kind, _, _) in enumerate(DOTS)}


def dot_kind(s, unseen):
    st = s.get("state")
    if st == "permission" or (st in BUSY and s.get("stuck")):
        return "ask"
    return "failed" if st in FAIL else "busy" if st in BUSY else "new" if s.get("sessionId") in unseen else "idle"


def prov_color(s):
    return {"codex": OK, "gemini": AMBER}.get(s.get("provider"), ACCENT)


def lerp_color(a, b, t):
    t = max(0.0, min(1.0, t))
    ar, ag, ab = int(a[1:3], 16), int(a[3:5], 16), int(a[5:7], 16)
    br, bg, bb = int(b[1:3], 16), int(b[3:5], 16), int(b[5:7], 16)
    return "#%02x%02x%02x" % (int(ar + (br - ar) * t), int(ag + (bg - ag) * t), int(ab + (bb - ab) * t))


theme(False)
KEY = "#010203"  # transparent colour key: pixels this colour are see-through and click-through

# ---- core port (mirrors core/state.js) ---------------------------------------
STALE_SEC = 900
PERMISSION_STALE_SEC = 7200
HIDE_IDLE_AFTER_SEC = 900
UNSEEN_SEC = 3600       # a finished session you haven't looked at yet stays listed this long
PRIORITY = {"permission": 3, "error": 1, "failed": 1, "tool": 2, "thinking": 2, "waiting": 1, "idle": 0, "done": 0}
BUSY = ("tool", "thinking")
FAIL = ("error", "failed")
ATTENTION = BUSY + ("permission",) + FAIL


def pri(s):
    if s.get("stuck") and s.get("state") in BUSY:
        return 2.5                       # looks stuck: between an approval and plain work
    return PRIORITY.get(s.get("state"), 0)


# "Looks stuck" and running subagents: same rules as stuckReason()/subagentCount() in core/state.js.
STUCK_FAILS, STUCK_TOOL_SEC, STUCK_QUIET_SEC, SUBAGENT_TTL = 3, 600, 300, 7200


def subagent_count(s, t):
    subs = s.get("subagents") if isinstance(s.get("subagents"), list) else []
    return sum(1 for a in subs if isinstance(a, list) and len(a) > 1
               and isinstance(a[1], (int, float)) and t - a[1] < SUBAGENT_TTL)


def stuck_reason(s, t):
    if s.get("state") not in BUSY:
        return ""
    fails = s.get("failStreak") if isinstance(s.get("failStreak"), int) else 0
    if fails >= STUCK_FAILS:
        return f"{str(s.get('failTool') or 'A tool')[:40]} failed {fails}× in a row"
    if subagent_count(s, t):
        return ""
    quiet = t - (s.get("ts") or 0)
    if s.get("state") == "tool" and quiet >= STUCK_TOOL_SEC:
        return f"One tool call running for {max(1, int(quiet // 60))}m"
    if s.get("state") == "thinking" and quiet >= STUCK_QUIET_SEC:
        return f"No activity for {max(1, int(quiet // 60))}m"
    return ""


def annotate(s, t):
    s = effective(s, t)
    return dict(s, stuck=stuck_reason(s, t), subagentCount=subagent_count(s, t))


def now():
    return int(time.time())


VALID_STATES = ("thinking", "tool", "idle", "done", "error", "permission", "waiting")


def load():
    out = []
    for f in glob.glob(os.path.join(SESSIONS_DIR, "*")):
        if f.endswith(".tmp"):
            continue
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
            if isinstance(ts, bool) or not isinstance(ts, (int, float)) or not 0 <= ts < 2**53:
                s["ts"] = 0
            if not isinstance(s.get("sessionId"), str) or not s.get("sessionId"):
                s["sessionId"] = os.path.basename(f)
            out.append(s)
        except (OSError, ValueError, RecursionError):
            pass
    return out


# Where a session runs ("Desktop", "VS Code", "VS Code terminal"...): same rules as clientOf()
# in core/state.js, from the agent's own entrypoint or the recorded process chain.
SHELLS = {"bash.exe", "sh.exe", "zsh.exe", "dash.exe", "pwsh.exe", "powershell.exe", "cmd.exe",
          "conhost.exe", "openconsole.exe", "wsl.exe", "wslhost.exe", "nu.exe", "fish.exe"}
APPS = {"chatgpt.exe": "Desktop", "codex.exe": "Desktop", "claude.exe": "Desktop",
        "code.exe": "VS Code", "code - insiders.exe": "VS Code", "cursor.exe": "Cursor", "windsurf.exe": "Windsurf",
        **{n + "64.exe": "JetBrains" for n in ("idea", "pycharm", "webstorm", "rider", "goland", "clion",
                                               "phpstorm", "rubymine")}}


def client_of(s):
    said = {"claude-desktop": "Desktop", "claude-vscode": "VS Code", "Desktop": "Desktop",
            "VS Code": "VS Code"}.get(s.get("entrypoint"))
    if said:
        return said
    chain = s.get("chain") if isinstance(s.get("chain"), list) else []
    names = [str(c[1]).lower() if isinstance(c, list) and len(c) > 1 else "" for c in chain]
    i = 0
    while i < len(names) and names[i] in SHELLS:
        i += 1
    if i + 1 < len(names):
        parent = names[i + 1]
        if parent in APPS:
            return APPS[parent]
        if parent in SHELLS:
            host = next((n for n in names[i + 1:] if n not in SHELLS), "")
            if host == "windowsterminal.exe":
                return "Terminal"
            if APPS.get(host) not in (None, "Desktop"):
                return APPS[host] + " terminal"
    return "CLI"


def effective(s, t):
    st = s.get("state")
    if st in ("thinking", "tool", "permission"):
        limit = PERMISSION_STALE_SEC if st == "permission" else STALE_SEC
        if t - s.get("ts", 0) > limit:
            s = dict(s, state="idle", label="", startedAt=0, turnMs=0, waitSince=0)
    return s


def snapshot(extra=(), unseen=()):
    t = now()
    sessions = merge_sessions([*load(), *extra])
    alls = sorted((annotate(s, t) for s in sessions), key=lambda s: (pri(s), s.get("ts", 0)), reverse=True)

    def resting(s):
        return s.get("state") not in ("permission", "thinking", "tool")

    shown = [s for s in alls if not (s.get("entrypoint") == "claude-desktop" and not s.get("started") and resting(s))]
    visible = [s for s in shown if not (resting(s) and t - s.get("ts", 0) >
                                        (UNSEEN_SEC if s.get("sessionId") in unseen else HIDE_IDLE_AFTER_SEC))]
    if not visible and shown:
        visible = [max(shown, key=lambda s: s.get("ts", 0))]
    # Count only visible sessions, as core/state.js snapshot() does.
    active = sum(1 for s in visible if pri(s) >= 2)
    return {"best": visible[0] if visible else {"state": "idle"}, "active": active,
            "visible": visible, "count": len(visible), "t": t}


def fmt_dur(sec):
    sec = int(sec)
    if sec <= 0:
        return ""
    m, s = divmod(sec, 60)
    h, m = divmod(m, 60)
    if h:
        return f"{h}h {m}m"
    return f"{m}m {s}s" if m else f"{s}s"


def fmt_short(sec):
    # compact duration for narrow spots: 42s · 7m · 1h5m
    sec = int(max(0, sec))
    if sec < 60:
        return f"{sec}s"
    if sec < 3600:
        return f"{sec // 60}m"
    return f"{sec // 3600}h{(sec % 3600) // 60}m"


def fmt_tok(n):
    if not n:
        return ""
    if n >= 1000:
        return f"{n/1000:.0f}k" if n >= 10000 else f"{n/1000:.1f}k"
    return str(n)


def clip(s, n):
    s = str(s or "")
    return s if len(s) <= n else s[: n - 1] + "…"


# ---- prefs --------------------------------------------------------------------
# Toggles that are ON until the user turns them off (a missing key means "on"). Every place
# that reads or flips one of these must use the same default — see Pill.pref().
DEFAULT_ON = {"peek", "toasts"}
SIZES = (("S", 0.88), ("M", 1.0), ("L", 1.25))      # "Pill size" in settings, on top of the display scaling

# The welcome tour: what each session dot means (same colours as DOTS).
TOUR_DOTS = (("busy", "Working"), ("ask", "Needs you"), ("new", "Finished, and you haven't looked yet"),
             ("failed", "Failed"), ("idle", "Idle"))


def load_prefs():
    try:
        with open(PREFS_FILE, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def save_prefs(p):
    try:
        os.makedirs(ROOT, exist_ok=True)
        tmp = PREFS_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(p, fh)
        os.replace(tmp, PREFS_FILE)
    except OSError:
        pass


# ---- Win32 helpers -----------------------------------------------------------
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x00000080, 0x08000000
HWND_TOPMOST = -1
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x0001, 0x0002, 0x0010
WM_HOTKEY = 0x0312
MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x0001, 0x0002, 0x4000
VK_P = 0x50
VK_J = 0x4A
MONITOR_DEFAULTTONEAREST = 2
SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
TOAST_MS = 4000          # how long the "finished" toast stays up

user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
user32.GetParent.restype = wintypes.HWND
user32.GetParent.argtypes = [wintypes.HWND]
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, ctypes.c_uint]
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.MonitorFromWindow.restype = ctypes.c_void_p
user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.IsWindowVisible.argtypes = [wintypes.HWND]


# ---- smooth edges ------------------------------------------------------------------
# Tk's canvas can't anti-alias, and -transparentcolor is all-or-nothing per pixel, so every
# curved edge comes out as stair-steps. So each window (widget, hover card, toast) gets a
# "backdrop": a click-through layered window just under it, whose shape is drawn 4x
# supersampled with Pillow and shown with true per-pixel alpha (UpdateLayeredWindow), with a
# soft shadow. The backdrop's shape is the Tk shape grown by 1 px, so the Tk window's jagged
# edge pixels always sit on solid backdrop and the edge you see is the smooth one.
# Without Pillow the backdrop does nothing and the widget looks as before.
try:
    from PIL import Image, ImageDraw, ImageFilter, ImageChops
except Exception:                       # pragma: no cover - Pillow missing
    Image = None

gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
WS_POPUP = 0x80000000
WS_EX_LAYERED, WS_EX_TRANSPARENT, WS_EX_TOPMOST = 0x00080000, 0x00000020, 0x00000008
ULW_ALPHA, AC_SRC_ALPHA = 0x2, 0x1


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("style", wintypes.UINT), ("lpfnWndProc", ctypes.c_void_p),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HICON), ("hCursor", ctypes.c_void_p), ("hbrBackground", ctypes.c_void_p),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR), ("hIconSm", wintypes.HICON)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   wintypes.HWND, ctypes.c_void_p, wintypes.HINSTANCE, ctypes.c_void_p]
user32.GetDC.restype = ctypes.c_void_p
user32.GetDC.argtypes = [wintypes.HWND]
user32.ReleaseDC.argtypes = [wintypes.HWND, ctypes.c_void_p]
user32.UpdateLayeredWindow.argtypes = [wintypes.HWND, ctypes.c_void_p, ctypes.POINTER(wintypes.POINT),
                                       ctypes.POINTER(wintypes.SIZE), ctypes.c_void_p,
                                       ctypes.POINTER(wintypes.POINT), wintypes.DWORD,
                                       ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
gdi32.CreateCompatibleDC.restype = ctypes.c_void_p
gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
gdi32.CreateDIBSection.restype = ctypes.c_void_p
gdi32.CreateDIBSection.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT,
                                   ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, wintypes.DWORD]
gdi32.SelectObject.restype = ctypes.c_void_p
gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
gdi32.DeleteDC.argtypes = [ctypes.c_void_p]
_BACKDROP_CLASS = []


def grow_poly(flat, d):
    # Push every vertex of a flat [x0, y0, x1, y1, ...] polygon outward by d px (along the
    # bisector of its two edges). Repeated points (used to keep Tk splines crisp) are skipped.
    q = []
    for i in range(0, len(flat) - 1, 2):
        pt = (flat[i], flat[i + 1])
        if not q or abs(pt[0] - q[-1][0]) + abs(pt[1] - q[-1][1]) > 1e-6:
            q.append(pt)
    if len(q) > 1 and abs(q[0][0] - q[-1][0]) + abs(q[0][1] - q[-1][1]) <= 1e-6:
        q.pop()
    n = len(q)
    if n < 3:
        return list(flat)
    area = sum(q[i][0] * q[(i + 1) % n][1] - q[(i + 1) % n][0] * q[i][1] for i in range(n))
    sg = 1 if area > 0 else -1

    def outward(a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        ln = math.hypot(dx, dy) or 1.0
        return dy / ln * sg, -dx / ln * sg

    out = []
    for i in range(n):
        n1, n2 = outward(q[i - 1], q[i]), outward(q[i], q[(i + 1) % n])
        bx, by = n1[0] + n2[0], n1[1] + n2[1]
        ln = math.hypot(bx, by)
        bx, by = (bx / ln, by / ln) if ln > 1e-6 else n1
        cos = max(0.5, bx * n1[0] + by * n1[1])
        out += [q[i][0] + bx * d / cos, q[i][1] + by * d / cos]
    return out


class Backdrop:
    SS = 4                              # supersampling factor for the shape's edge

    def __init__(self):
        self.hwnd = None
        self.shown = False
        self.full_key = None
        self.masks = {}                 # recent shapes (mask, alpha), so open/close reuses them
        if Image is None:
            return
        try:
            hinst = kernel32.GetModuleHandleW(None)
            if not _BACKDROP_CLASS:
                wc = WNDCLASSEXW()
                wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
                wc.lpfnWndProc = ctypes.cast(user32.DefWindowProcW, ctypes.c_void_p).value
                wc.hInstance = hinst
                wc.lpszClassName = "WatchwickBackdrop"
                user32.RegisterClassExW(ctypes.byref(wc))
                _BACKDROP_CLASS.append(wc)          # keep it alive
            self.hwnd = user32.CreateWindowExW(
                WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST,
                "WatchwickBackdrop", "", WS_POPUP, 0, 0, 1, 1, None, None, hinst, None) or None
        except Exception:
            self.hwnd = None

    def hide(self):
        if self.hwnd and self.shown:
            user32.ShowWindow(self.hwnd, SW_HIDE)
            self.shown = False

    def restack(self, owner):
        # directly under `owner`, so the backdrop never covers it or anything above it
        if self.hwnd and self.shown and owner:
            user32.SetWindowPos(self.hwnd, owner, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)

    def place(self, owner, x, y, polys, color, clip, k, shadow=True, edge=None):
        # polys: flat polygons in the owner window's coordinates; (x, y): that window's screen
        # position; clip: (l, t, r, b) screen rect the backdrop (shadow included) must stay in.
        self.commit(owner, self.prepare(x, y, polys, color, clip, k, shadow, edge))

    def prepare(self, x, y, polys, color, clip, k, shadow=True, edge=None):
        # The slow part (drawing the shape), done BEFORE the owner window moves or resizes, so
        # that commit() can follow the owner's change at once: two windows changing a few ms
        # apart is what made the old shape flash around the new one.
        if not self.hwnd:
            return None
        try:
            return self._prepare(x, y, polys, color, clip, k, shadow, edge or color)
        except Exception:
            return None

    def commit(self, owner, ready):
        if not self.hwnd:
            return
        if not ready or not owner or not user32.IsWindowVisible(owner):
            self.hide()                 # never float a shape with no widget on top of it
            return
        fkey, data, bx0, by0, bw, bh = ready
        try:
            if fkey != self.full_key:
                self._blit(data, bx0, by0, bw, bh)
                self.full_key = fkey
            if not self.shown:
                user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)
                self.shown = True
            self.restack(owner)
        except Exception:
            self.hide()

    def _prepare(self, x, y, polys, color, clip, k, shadow, edge):
        # The shape is grown by a hairline that shows around the owner window. Painted in `edge`
        # it is an anti-aliased rim, which keeps the widget's outline visible on any background.
        rim = max(1.0, round(k))
        grown = [grow_poly(pl, rim) for pl in polys]
        xs = [v for pl in grown for v in pl[0::2]]
        ys = [v for pl in grown for v in pl[1::2]]
        m = int(round(12 * k)) if shadow else 2
        bx0 = int(max(clip[0], x + math.floor(min(xs)) - m))
        by0 = int(max(clip[1], y + math.floor(min(ys)) - m))
        bx1 = int(min(clip[2], x + math.ceil(max(xs)) + m))
        by1 = int(min(clip[3], y + math.ceil(max(ys)) + m))
        bw, bh = bx1 - bx0, by1 - by0
        if bw <= 0 or bh <= 0:
            return None
        ox, oy = x - bx0, y - by0
        mkey = (bw, bh, ox, oy, shadow, k, tuple(tuple(round(v, 2) for v in pl) for pl in polys))
        fkey = (mkey, color, edge, bx0, by0)
        if fkey == self.full_key:
            return fkey, None, bx0, by0, bw, bh          # nothing changed: commit only restacks
        got = self.masks.pop(mkey, None)
        if got is None:
            ss = self.SS

            def trace(shapes):
                big = Image.new("L", (bw * ss, bh * ss), 0)
                dr = ImageDraw.Draw(big)
                for pl in shapes:
                    dr.polygon([((pl[i] + ox) * ss, (pl[i + 1] + oy) * ss) for i in range(0, len(pl), 2)], fill=255)
                return big.resize((bw, bh), Image.BOX)

            mask, inner = trace(grown), trace(polys)
            alpha = mask
            if shadow:
                sh = Image.new("L", (bw, bh), 0)
                sh.paste(mask, (0, int(round(2 * k))))
                sh = sh.filter(ImageFilter.GaussianBlur(5 * k)).point(lambda v: int(v * 0.42))
                alpha = ImageChops.add(mask, ImageChops.multiply(sh, ImageChops.invert(mask)))
            got = (mask, inner, alpha)
        self.masks[mkey] = got                          # most recent last; keep a handful
        while len(self.masks) > 8:
            self.masks.pop(next(iter(self.masks)))
        mask, inner, alpha = got
        chans = []                                      # premultiplied BGR: `edge` rim, `color` inside
        for i in (5, 3, 1):
            tone = inner.point(lambda v, e=int(edge[i:i + 2], 16), f=int(color[i:i + 2], 16): e + (f - e) * v // 255)
            chans.append(ImageChops.multiply(tone, mask))
        return fkey, Image.merge("RGBA", (*chans, alpha)).tobytes(), bx0, by0, bw, bh

    def _blit(self, data, x, y, w, h):
        screen = user32.GetDC(None)
        mem = gdi32.CreateCompatibleDC(screen)
        bi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        bits = ctypes.c_void_p()
        bmp = gdi32.CreateDIBSection(screen, ctypes.byref(bi), 0, ctypes.byref(bits), None, 0)
        try:
            ctypes.memmove(bits, data, len(data))
            old = gdi32.SelectObject(mem, bmp)
            blend = BLENDFUNCTION(0, 0, 255, AC_SRC_ALPHA)
            user32.UpdateLayeredWindow(self.hwnd, screen, ctypes.byref(wintypes.POINT(x, y)),
                                       ctypes.byref(wintypes.SIZE(w, h)), mem,
                                       ctypes.byref(wintypes.POINT(0, 0)), 0, ctypes.byref(blend), ULW_ALPHA)
            gdi32.SelectObject(mem, old)
        finally:
            gdi32.DeleteObject(bmp)
            gdi32.DeleteDC(mem)
            user32.ReleaseDC(None, screen)


# Tk's canvas draws shapes with hard, stair-stepped edges. Pill.smooth() runs a drawing routine
# against this recorder instead of the canvas, then paints the result as one anti-aliased image.
class Recorder:
    def __init__(self):
        self.ops = []

    def _add(self, kind, pts, kw):
        if len(pts) == 1:
            pts = pts[0]
        if pts and isinstance(pts[0], (tuple, list)):
            pts = [v for p in pts for v in p]
        self.ops.append((kind, list(pts), kw))

    def create_rectangle(self, *p, **k): self._add("rect", p, k)
    def create_oval(self, *p, **k): self._add("oval", p, k)
    def create_polygon(self, *p, **k): self._add("poly", p, k)
    def create_line(self, *p, **k): self._add("line", p, k)
    def create_arc(self, *p, **k): self._add("arc", p, k)


class Sprites:
    SS = 6                              # supersampling factor
    KEEP = 900                          # finished images kept (animations loop, so most frames hit)

    def __init__(self):
        self.cache = {}

    def get(self, ops):
        # ops -> (PhotoImage, x, y). Positions are rounded to 1/4 px and stored relative to the
        # image, so the same drawing somewhere else (or later in its loop) reuses the image.
        pad = 2 + max((k.get("width") or 0) for _, _, k in ops)
        x0 = math.floor(min(min(p[0::2]) for _, p, _ in ops) - pad)
        y0 = math.floor(min(min(p[1::2]) for _, p, _ in ops) - pad)
        w = math.ceil(max(max(p[0::2]) for _, p, _ in ops) + pad) - x0
        h = math.ceil(max(max(p[1::2]) for _, p, _ in ops) + pad) - y0
        key = (w, h, tuple((kind, tuple(round((v - (y0 if i % 2 else x0)) * 4) for i, v in enumerate(p)),
                            k.get("fill"), k.get("outline"), k.get("width"), k.get("start"), k.get("extent"),
                            k.get("capstyle")) for kind, p, k in ops))
        img = self.cache.pop(key, None)
        if img is None:
            img = self._render(key)
        self.cache[key] = img                           # most recent last
        while len(self.cache) > self.KEEP:
            self.cache.pop(next(iter(self.cache)))
        return img, x0, y0

    def _render(self, key):
        w, h, ops = key
        ss = self.SS if w * h < 12000 else 4
        big = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
        d = ImageDraw.Draw(big)
        for kind, q, fill, outline, width, start, extent, cap in ops:
            v = [n * ss / 4 for n in q]
            wd = max(1, int(round((width or 1) * ss)))
            if kind == "rect":
                d.rectangle((v[0], v[1], max(v[0], v[2] - 1), max(v[1], v[3] - 1)), fill=fill or None)
            elif kind == "oval":
                if fill:
                    d.ellipse((v[0], v[1], v[2] - 1, v[3] - 1), fill=fill)
                if outline and width:                   # Tk centres the stroke on the edge
                    o = wd / 2
                    d.ellipse((v[0] - o, v[1] - o, v[2] + o - 1, v[3] + o - 1), outline=outline, width=wd)
            elif kind == "poly":
                d.polygon(v, fill=fill or None)
            elif kind == "arc":                         # Tk: degrees anticlockwise from 3 o'clock
                o = wd / 2
                d.arc((v[0] - o, v[1] - o, v[2] + o - 1, v[3] + o - 1), -(start + extent), -start, fill=outline, width=wd)
            else:
                d.line(v, fill=fill, width=wd, joint="curve")
                if cap == "round":
                    for ex, ey in ((v[0], v[1]), (v[-2], v[-1])):
                        d.ellipse((ex - wd / 2, ey - wd / 2, ex + wd / 2 - 1, ey + wd / 2 - 1), fill=fill)
        out = io.BytesIO()
        big.resize((w, h), Image.BOX).save(out, "PNG", compress_level=1)
        return tk.PhotoImage(data=out.getvalue())


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(MONITORINFO)]
user32.MonitorFromPoint.restype = ctypes.c_void_p
user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]

# Side dock timings: slot height changes ease over SIDE_EASE seconds (ease-out); after
# PEEK_AFTER seconds with nothing needing a look (and no mouse on it) the panel tucks into a sliver.
SIDE_EASE = 0.15
WORD_HOLD = 1.0         # a side dock activity word stays up at least this long, then
WORD_FADE = 0.24        # the next one fades in over this
POP_SEC = 0.9           # the "done" moment: green glow and a small hop
PEEK_AFTER = 20.0


def cursor_pos():
    # physical-pixel cursor position (the process is DPI aware), or None if it can't be read
    pt = wintypes.POINT()
    if user32.GetCursorPos(ctypes.byref(pt)):
        return pt.x, pt.y
    return None


def single_instance():
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    # Retain both handles for the lifetime of the process. The second name
    # also tells the original standalone card to exit and blocks a second writer.
    for name in (r"Local\WatchwickPill", r"Local\WatchwickCodexBridge"):
        handle = kernel32.CreateMutexW(None, False, name)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            kernel32.CloseHandle(handle)
            # Opening the app again brings the running widget back (see Tray.SHOW).
            other = user32.FindWindowExW(ctypes.c_void_p(HWND_MESSAGE), None, "WatchwickTray", None)
            if other:
                user32.PostMessageW(other, 0x8000 + 0x58, 0, 0)
            sys.exit(0)


def dpi_aware():
    # Per-Monitor-V2 so the window renders at native pixels (crisp) instead of being
    # bitmap-stretched by Windows on a scaled display (which looks blurry / pixelated).
    for attempt in (
        lambda: ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)),
        lambda: ctypes.windll.shcore.SetProcessDpiAwareness(2),
        lambda: ctypes.windll.shcore.SetProcessDpiAwareness(1),
        lambda: user32.SetProcessDPIAware(),
    ):
        try:
            attempt()
            return
        except Exception:
            continue


def work_area():
    # the PRIMARY monitor's work area (fallback; the pill uses work_area_at for its own screen)
    r = wintypes.RECT()
    user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0)  # SPI_GETWORKAREA
    return r.left, r.top, r.right, r.bottom


def monitor_at(x, y):
    # (handle, MONITORINFO) of the monitor containing — or nearest to — screen point x, y
    mon = user32.MonitorFromPoint(wintypes.POINT(int(x), int(y)), MONITOR_DEFAULTTONEAREST)
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    if mon and user32.GetMonitorInfoW(mon, ctypes.byref(mi)):
        return mon, mi
    return None, None


def work_area_at(x, y):
    # work area (minus taskbar) of the monitor at x, y, so every screen has its own edges
    _, mi = monitor_at(x, y)
    if not mi:
        return work_area()
    r = mi.rcWork
    return r.left, r.top, r.right, r.bottom


# ---- drawing helpers ------------------------------------------------------------
def fit(text, font, maxw):
    if font.measure(text) <= maxw:
        return text
    while text and font.measure(text + "…") > maxw:
        text = text[:-1]
    return text + "…"


def fit_tail(text, font, maxw):
    # Like fit(), for "a  ·  b  ·  12m 40s" lines: shorten the front and keep the last part (the time).
    head, sep, tail = text.rpartition("  ·  ")
    if not sep or font.measure(text) <= maxw or font.measure(sep + tail) > maxw * 0.6:
        return fit(text, font, maxw)
    return fit(head, font, maxw - font.measure(sep + tail)) + sep + tail


def rr_points(x0, y0, x1, y1, r, per_corner=10):
    # Points tracing a rounded rectangle, for ONE create_polygon call. A single filled polygon
    # with a built-in outline follows the exact contour, so the border is a clean hairline and
    # the corners are as round as the pixel grid allows (far smoother than stacked ovals).
    r = max(0.0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
    pts = []
    for cx, cy, a0 in ((x1 - r, y1 - r, 0.0),             # BR
                       (x0 + r, y1 - r, math.pi / 2),     # BL
                       (x0 + r, y0 + r, math.pi),         # TL
                       (x1 - r, y0 + r, math.pi * 1.5)):  # TR
        for i in range(per_corner + 1):
            a = a0 + (math.pi / 2) * (i / per_corner)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def rr_flat(x0, y0, x1, y1, r, per_corner=10):
    return [v for p in rr_points(x0, y0, x1, y1, r, per_corner) for v in p]


def rbottom_flat(x0, y0, x1, y1, r, per_corner=14):
    # SQUARE top (flush with the screen edge), ROUNDED bottom — the notch-dropdown body.
    # One create_polygon(smooth=True): the two top corners are tripled so they stay crisp,
    # while the dense bottom arcs render as smooth round corners.
    r = max(0.0, min(r, (x1 - x0) / 2, (y1 - y0)))
    pts = [(x0, y0), (x0, y0), (x0, y0), (x1, y0), (x1, y0), (x1, y0)]
    cx, cy = x1 - r, y1 - r                                # bottom-right arc 0 → 90°
    for i in range(per_corner + 1):
        a = (math.pi / 2) * (i / per_corner)
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    cx, cy = x0 + r, y1 - r                                # bottom-left arc 90 → 180°
    for i in range(per_corner + 1):
        a = math.pi / 2 + (math.pi / 2) * (i / per_corner)
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return [v for p in pts for v in p]


def edge_notch_flat(X, a, b, depth, r, ear, per=12):
    # A panel flush against the RIGHT screen edge (x = X), spanning y a..b and reaching `depth`
    # px into the screen: rounded far corners, and concave "ears" where it meets the edge so it
    # melts into the bezel. Traced in (u along the edge, v into the screen), then mapped to x/y.
    r = max(0.0, min(r, depth - ear, (b - a) / 2))
    pts = []

    def arc(cu, cv, rad, a0, a1):
        for i in range(per + 1):
            t = a0 + (a1 - a0) * i / per
            pts.append((cu + rad * math.cos(t), cv + rad * math.sin(t)))

    arc(a - ear, ear, ear, -math.pi / 2, 0)                 # top ear: edge → panel side
    arc(a + r, depth - r, r, math.pi, math.pi / 2)          # top far corner
    arc(b - r, depth - r, r, math.pi / 2, 0)                # bottom far corner
    arc(b + ear, ear, ear, math.pi, math.pi * 1.5)          # bottom ear: panel side → edge
    return [v for u, d in pts for v in (X - d, u)]


def edge_wave_flat(X, a, b, depth, tail, tin, per=28):
    # The collapsed side panel: its ends melt into the right screen edge (x = X) with one long,
    # smooth S-curve each, like liquid hanging off the bezel (no notch, no flat top). Each curve
    # starts on the edge `tail` px beyond the body (a..b) and reaches the full `depth` `tin` px
    # inside it. Cubic Béziers traced in (u along the edge, v into the screen), mapped to x/y.
    k = 0.5 * (tail + tin)

    def bez(p0, p1, p2, p3):
        out = []
        for i in range(per + 1):
            t = i / per
            m = 1 - t
            out.append((m ** 3 * p0[0] + 3 * m * m * t * p1[0] + 3 * m * t * t * p2[0] + t ** 3 * p3[0],
                        m ** 3 * p0[1] + 3 * m * m * t * p1[1] + 3 * m * t * t * p2[1] + t ** 3 * p3[1]))
        return out

    top = bez((a - tail, 0), (a - tail + k, 0), (a + tin - k, depth), (a + tin, depth))
    bot = bez((b - tin, depth), (b - tin + k, depth), (b + tail - k, 0), (b + tail, 0))
    return [v for u, d in top + bot for v in (X - d, u)]


# ---- jump to an agent's window ------------------------------------------------------
# The hook records the processes above it once per session (processChain in
# hooks/update.js) as [pid, exe name] pairs, nearest first: e.g. bash.exe (the short-lived
# hook wrapper), claude.exe, powershell.exe, Code.exe, Code.exe, explorer.exe. To jump,
# walk that chain, skipping processes that are gone or whose pid now belongs to another
# program, carry on up through live parents, and focus the first visible window one of
# them owns: Windows Terminal, VS Code, a classic console window, the Claude app...
GW_OWNER, GA_ROOTOWNER = 4, 3
SW_RESTORE = 9
VK_MENU, KEYEVENTF_KEYUP = 0x12, 0x2
DWMWA_CLOAKED = 14
STOP_AT = {"explorer.exe", "svchost.exe", "services.exe", "wininit.exe", "winlogon.exe",
           "userinit.exe", "sihost.exe", "system", "[system process]"}
NOTIFY_AFTER = 30                 # seconds an approval waits before a notification


WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.GetConsoleWindow.restype = wintypes.HWND
kernel32.AttachConsole.argtypes = [wintypes.DWORD]
kernel32.GetCurrentThreadId.restype = wintypes.DWORD
user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindow.restype = wintypes.HWND
user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.IsIconic.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t]
try:
    dwmapi = ctypes.WinDLL("dwmapi")
    dwmapi.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
except OSError:                         # pragma: no cover - DWM is always there on 10/11
    dwmapi = None


def app_windows():
    # pid -> [(hwnd, title)] of visible, titled, top-level app windows, front-most first
    found, me = {}, os.getpid()

    def visit(h, _):
        try:
            if not user32.IsWindowVisible(h) or user32.GetWindow(h, GW_OWNER):
                return True
            if user32.GetWindowLongW(h, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
                return True
            n = user32.GetWindowTextLengthW(h)
            if n <= 0:
                return True
            if dwmapi:                      # skip "cloaked" windows (suspended Store apps, other desktops)
                cloaked = wintypes.DWORD()
                if dwmapi.DwmGetWindowAttribute(h, DWMWA_CLOAKED, ctypes.byref(cloaked), 4) == 0 and cloaked.value:
                    return True
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
            if pid.value == me:
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(h, buf, n + 1)
            found.setdefault(pid.value, []).append((h, buf.value))
        except Exception:
            pass
        return True

    user32.EnumWindows(WNDENUMPROC(visit), 0)
    return found


def console_window(pid):
    # The classic console window a process draws into (it belongs to conhost, not the process).
    # Only when this process has no console of its own (pythonw), so ours is never detached.
    if kernel32.GetConsoleWindow() or not kernel32.AttachConsole(pid):
        return None
    try:
        h = kernel32.GetConsoleWindow()
        return h if h and user32.IsWindowVisible(h) else None   # VS Code / Terminal: hidden pseudo-console
    finally:
        kernel32.FreeConsole()


def find_window(s):
    chain = s.get("chain") or []
    if not chain:
        return None
    procs, wins = process_table(), app_windows()
    order, seen = [], set()
    for item in chain:
        try:
            pid, name = int(item[0]), str(item[1])
        except (TypeError, ValueError, IndexError):
            continue
        p = procs.get(pid)
        if p and p[1].lower() == name.lower() and pid not in seen:   # alive, and still the same program
            order.append(pid)
            seen.add(pid)
    pid = order[-1] if order else None
    while pid is not None and len(order) < 32:                       # beyond the recorded chain
        parent = procs.get(pid, (0, ""))[0]
        if not parent or parent not in procs or parent in seen:
            break
        order.append(parent)
        seen.add(parent)
        pid = parent
    project = (s.get("project") or "").lower()
    for pid in order:
        if procs[pid][1].lower() in STOP_AT:
            break
        cands = wins.get(pid)
        if cands:
            # one editor process can own many windows: prefer the one titled with the project
            return next((h for h, title in cands if project and project in title.lower()), cands[0][0])
        h = console_window(pid)
        if h:
            return h
    return None


def is_foreground(h):
    fg = user32.GetForegroundWindow()
    return bool(fg) and user32.GetAncestor(fg, GA_ROOTOWNER) == user32.GetAncestor(h, GA_ROOTOWNER)


def focus_window(h):
    if user32.IsIconic(h):
        user32.ShowWindow(h, SW_RESTORE)
    if user32.SetForegroundWindow(h):
        return True
    # Windows only lets the process that had the last input change the foreground. Joining the
    # foreground window's input queue for a moment usually satisfies it; a synthetic Alt tap is
    # the common last resort.
    fg = user32.GetForegroundWindow()
    fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    me = kernel32.GetCurrentThreadId()
    if fg_tid and fg_tid != me and user32.AttachThreadInput(me, fg_tid, True):
        try:
            user32.BringWindowToTop(h)
            if user32.SetForegroundWindow(h):
                return True
        finally:
            user32.AttachThreadInput(me, fg_tid, False)
    user32.keybd_event(VK_MENU, 0, 0, 0)
    user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
    return bool(user32.SetForegroundWindow(h))


# ---- Windows notifications -------------------------------------------------------------
# A tray icon that exists only while a notification is up: Shell_NotifyIcon's balloon is
# shown as a regular Windows notification on 10/11, and a click on it comes back to our
# message window (Tk's event loop dispatches it), so it can jump to the waiting agent.
class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
                ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HICON),
                ("szTip", ctypes.c_wchar * 128), ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
                ("szInfo", ctypes.c_wchar * 256), ("uVersion", wintypes.UINT), ("szInfoTitle", ctypes.c_wchar * 64),
                ("dwInfoFlags", wintypes.DWORD), ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", wintypes.HICON)]


LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
user32.DefWindowProcW.restype = LRESULT
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.LoadIconW.restype = wintypes.HICON
user32.LoadIconW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
user32.DestroyWindow.argtypes = [wintypes.HWND]
NIM_ADD, NIM_MODIFY, NIM_DELETE, NIM_SETVERSION = 0, 1, 2, 4
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO = 0x1, 0x2, 0x4, 0x10
NIIF_INFO, NIIF_NOSOUND = 0x1, 0x10
NIN_BALLOONUSERCLICK = 0x405
HWND_MESSAGE = -3
IDI_APPLICATION = 32512


class Notifier:
    MSG = 0x8000 + 0x57                   # WM_APP + a private number

    def __init__(self, on_click, cls="WatchwickNotify"):
        self.on_click = on_click
        self.hwnd = None
        self.added = False
        self.payload = None
        try:
            self._proc = WNDPROC(self._wndproc)          # keep the callback alive
            hinst = kernel32.GetModuleHandleW(None)
            wc = WNDCLASSEXW()
            wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
            wc.lpfnWndProc = ctypes.cast(self._proc, ctypes.c_void_p).value
            wc.hInstance = hinst
            wc.lpszClassName = cls
            user32.RegisterClassExW(ctypes.byref(wc))
            self._wc = wc
            self.hwnd = user32.CreateWindowExW(0, cls, "Watchwick", 0, 0, 0, 0, 0,
                                               ctypes.c_void_p(HWND_MESSAGE), None, hinst, None) or None
            if not self.hwnd:
                raise ctypes.WinError(ctypes.get_last_error())
        except Exception as e:
            self.hwnd = None
            debug_log(f"{cls} window: {e!r}")

    def _nid(self):
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self.hwnd
        nid.uID = 1
        return nid

    def show(self, title, text, payload, sound=True):
        if not self.hwnd:
            return False
        if not self.added:
            nid = self._nid()
            nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
            nid.uCallbackMessage = self.MSG
            nid.hIcon = user32.LoadIconW(None, ctypes.c_void_p(IDI_APPLICATION))
            nid.szTip = "Watchwick"
            if not shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)):
                return False
            nid.uVersion = 4                                  # NOTIFYICON_VERSION_4: event in LOWORD(lParam)
            shell32.Shell_NotifyIconW(NIM_SETVERSION, ctypes.byref(nid))
            self.added = True
        nid = self._nid()
        nid.uFlags = NIF_INFO
        nid.szInfoTitle = title[:63]
        nid.szInfo = text[:255]
        nid.dwInfoFlags = NIIF_INFO | (0 if sound else NIIF_NOSOUND)
        self.payload = payload
        return bool(shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid)))

    def remove(self):
        if self.added:
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._nid()))
            self.added = False

    def close(self):
        self.remove()
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)
            self.hwnd = None

    def _wndproc(self, h, msg, wp, lp):
        if msg == self.MSG:
            ev = lp & 0xFFFF
            if ev == NIN_BALLOONUSERCLICK:
                payload, self.payload = self.payload, None
                self.remove()
                try:
                    self.on_click(payload)
                except Exception:
                    pass
            # A timeout or hide (Focus Assist sends it at once) moves the notification to the
            # notification centre: keep the icon so a later click there still reaches us. The
            # widget removes it once no approval is waiting (Pill.check_waits).
            return 0
        return user32.DefWindowProcW(h, msg, wp, lp)


# The app's tray icon: always there, carries the notifications above (one icon, not two),
# left click shows or hides the widget, right click opens the menu. A second launch of the
# app posts SHOW to this window (see single_instance) instead of starting another copy.
user32.CreatePopupMenu.restype = wintypes.HMENU
user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                  wintypes.HWND, ctypes.c_void_p]
user32.DestroyMenu.argtypes = [wintypes.HMENU]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.LoadImageW.restype = wintypes.HANDLE
user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.FindWindowExW.restype = wintypes.HWND
user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
MF_STRING, MF_SEPARATOR, MF_CHECKED, MF_GRAYED = 0x0, 0x800, 0x8, 0x1
TPM_RIGHTBUTTON, TPM_RETURNCMD, TPM_NONOTIFY = 0x2, 0x100, 0x80
WM_CONTEXTMENU, NIN_SELECT, NIN_KEYSELECT = 0x7B, 0x400, 0x401
IMAGE_ICON, LR_LOADFROMFILE = 1, 0x10


def debug_log(text):
    # With PULSE_DEBUG set, problems the app would otherwise swallow go to ~/.claude/pulse/debug.log.
    if os.environ.get("PULSE_DEBUG"):
        try:
            with open(os.path.join(ROOT, "debug.log"), "a", encoding="utf-8") as f:
                f.write(time.strftime("%H:%M:%S ") + text + "\n")
        except OSError:
            pass


def app_icon(size=16):
    if os.path.isfile(ICON_FILE):
        h = user32.LoadImageW(None, ICON_FILE, IMAGE_ICON, size, size, LR_LOADFROMFILE)
        if h:
            return h
    return user32.LoadIconW(None, ctypes.c_void_p(IDI_APPLICATION))


class Tray(Notifier):
    SHOW = 0x8000 + 0x58                  # posted by a second launch of the app
    CLASS = "WatchwickTray"

    def __init__(self, on_click, on_select, on_menu, on_show):
        self.on_select, self.on_menu, self.on_show = on_select, on_menu, on_show
        super().__init__(on_click, cls=self.CLASS)
        self.icon = app_icon(user32.GetSystemMetrics(49) or 16)    # SM_CXSMICON
        self.add()

    def add(self):
        if not self.hwnd or self.added:
            return
        nid = self._nid()
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = self.MSG
        nid.hIcon = self.icon
        nid.szTip = "Watchwick"
        if shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)):
            nid.uVersion = 4
            shell32.Shell_NotifyIconW(NIM_SETVERSION, ctypes.byref(nid))
            self.added = True

    def tip(self, text):
        if self.added:
            nid = self._nid()
            nid.uFlags = NIF_TIP
            nid.szTip = text[:127]
            shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def remove(self):
        pass                              # the tray icon stays; close() takes it away

    def close(self):
        if self.added:
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._nid()))
            self.added = False
        super().close()

    def popup(self, items):
        # items: [(label, callback, checked, enabled)] or None for a separator. Blocks until
        # the menu closes, then runs the chosen callback.
        menu = user32.CreatePopupMenu()
        try:
            for i, item in enumerate(items, 1):
                if item is None:
                    user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
                    continue
                label, _, checked, enabled = item
                user32.AppendMenuW(menu, MF_STRING | (MF_CHECKED if checked else 0) | (0 if enabled else MF_GRAYED), i, label)
            x, y = cursor_pos() or (0, 0)
            user32.SetForegroundWindow(self.hwnd)          # so the menu closes when you click elsewhere
            cmd = user32.TrackPopupMenu(menu, TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_NONOTIFY, x, y, 0, self.hwnd, None)
            user32.PostMessageW(self.hwnd, 0, 0, 0)        # WM_NULL, as the docs ask
        finally:
            user32.DestroyMenu(menu)
        if cmd and items[cmd - 1]:
            items[cmd - 1][1]()

    def _wndproc(self, h, msg, wp, lp):
        try:
            if msg == self.SHOW:
                self.on_show()
                return 0
            if msg == self.MSG:
                ev = lp & 0xFFFF
                if ev in (NIN_SELECT, NIN_KEYSELECT):
                    self.on_select()
                    return 0
                if ev == WM_CONTEXTMENU:
                    self.on_menu()
                    return 0
        except Exception:
            return 0
        return super()._wndproc(h, msg, wp, lp)


# ---- time spent waiting on you (written by the hooks, see recordWait in core/usage.js) ----
def waits_today():
    day = time.strftime("%Y-%m-%d")
    total, count = 0, 0
    for f in glob.glob(os.path.join(ROOT, "usage.d", "*.json")):
        try:
            with open(f, "r", encoding="utf-8") as fh:
                w = (json.load(fh).get("waits") or {}).get(day) or {}
            ms, n = w.get("ms", 0), w.get("n", 0)
            if isinstance(ms, (int, float)) and isinstance(n, int) and ms > 0 and n > 0:
                total, count = total + ms, count + n
        except (OSError, ValueError, AttributeError):
            pass
    return total, count


# ---- busylight / smart bulb ---------------------------------------------------------
# With ~/.claude/pulse/light.json present, the widget starts light/watch.js (Node) in the
# background. The watcher turns the light off and exits once this widget closes (--parent),
# and its lock file means a watcher already running from a terminal is left alone.
# ---- the app: where its files are, and the helper processes it runs ---------------------
# From source, the repository; as the installed app (PyInstaller), the folder of Watchwick.exe,
# which the installer fills with the same hooks/, core/, server/, web/ and light/ folders.
FROZEN = bool(getattr(sys, "frozen", False))
APP_DIR = os.path.dirname(sys.executable) if FROZEN else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ICON_FILE = os.path.join(APP_DIR, "windows", "watchwick.ico")
DASHBOARD_PORT = 7878
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

# ---- opt-in update check -----------------------------------------------------
# Off by default (see DEFAULT_ON). When the user turns on "Update check", the widget asks
# GitHub once a day whether a newer release exists and, if so, shows a tray popup + footer
# note linking to the download. It is the app's ONLY outbound request: one plain HTTPS GET
# to GitHub, a generic User-Agent, never the user's name/email, and nothing about their work.
UPDATE_REPO = "eyesofnydh/claude-pulse"


def app_version():
    try:
        with open(os.path.join(APP_DIR, "package.json"), encoding="utf-8") as f:
            return str(json.load(f).get("version") or "0.0.0")
    except (OSError, ValueError, AttributeError):
        return "0.0.0"


VERSION = app_version()


def _ver_parts(v):
    return [int(x) if x.isdigit() else 0 for x in str(v).replace("-", ".").replace("+", ".").split(".")]


def _newer(a, b):
    pa, pb = _ver_parts(a), _ver_parts(b)
    n = max(len(pa), len(pb))
    return pa + [0] * (n - len(pa)) > pb + [0] * (n - len(pb))


def latest_release():
    # Returns (tag, download_page) when GitHub's latest release is NEWER than VERSION, else None.
    # Any failure (offline, no releases yet, rate limit) returns None quietly — never raises.
    import urllib.request
    req = urllib.request.Request(
        f"https://api.github.com/repos/{UPDATE_REPO}/releases/latest",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "Watchwick"})
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            data = json.loads(r.read(1 << 20).decode("utf-8", "replace"))
    except Exception:
        return None
    tag = str(data.get("tag_name") or "").lstrip("vV ").strip()
    page = data.get("html_url") or f"https://github.com/{UPDATE_REPO}/releases/latest"
    return (tag, page) if tag and _newer(tag, VERSION) else None


def node_exe():
    import shutil
    return shutil.which("node")


def spawn_node(script, *args):
    # A node helper that exits on its own when this process ends (--parent), with no console.
    import subprocess
    node, path = node_exe(), os.path.join(APP_DIR, *script.split("/"))
    if not node or not os.path.isfile(path):
        return None
    try:
        return subprocess.Popen([node, path, *args, "--parent", str(os.getpid())], cwd=APP_DIR,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=0x08000000)          # CREATE_NO_WINDOW
    except OSError:
        return None


def start_light():
    # busylight / phone alerts watcher, only when light.json exists
    if not os.path.isfile(os.path.join(ROOT, "light.json")):
        return None
    return spawn_node("light/watch.js")


def port_open(port, host="127.0.0.1"):
    import socket
    try:
        with socket.create_connection((host, port), timeout=0.3):
            return True
    except OSError:
        return False


def start_command():
    # What Windows runs at sign-in for "Start with Windows".
    if FROZEN:
        return f'"{sys.executable}"'
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return f'"{pyw if os.path.isfile(pyw) else sys.executable}" "{os.path.abspath(__file__)}"'


def autostart_get():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return bool(winreg.QueryValueEx(k, "Watchwick")[0])
    except OSError:
        return False


def autostart_set(on):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, "Watchwick", 0, winreg.REG_SZ, start_command())
        else:
            try:
                winreg.DeleteValue(k, "Watchwick")
            except FileNotFoundError:
                pass


# ---- the pill --------------------------------------------------------------------
class Pill:
    def __init__(self):
        r = self.root = tk.Tk()
        r.title("Watchwick")
        r.overrideredirect(True)
        r.configure(bg=KEY)
        r.attributes("-topmost", True)
        r.attributes("-transparentcolor", KEY)
        self.dpi_k = r.winfo_fpixels("1i") / 96.0
        r.tk.call("tk", "scaling", r.winfo_fpixels("1i") / 72.0)   # render text at true DPI (crisp)

        self.c = tk.Canvas(r, bg=KEY, highlightthickness=0, bd=0)
        self.c.pack(fill="both", expand=True)
        self.f_big = tkfont.Font(family="Segoe UI Semibold", size=12)   # bold state word in the notch
        self.f_meta = tkfont.Font(family="Segoe UI", size=9)
        self.f_tiny = tkfont.Font(family="Segoe UI", size=8)    # side-dock state words
        self.f_row = tkfont.Font(family="Segoe UI", size=9)
        self.f_rowb = tkfont.Font(family="Segoe UI Semibold", size=9)
        # Footer settings are drawn as icons from the Windows icon font (Fluent on Windows 11,
        # MDL2 on Windows 10). Without either, the footer falls back to plain text buttons.
        fams = set(tkfont.families(r))
        icon_fam = next((f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if f in fams), None)
        self.f_icon = tkfont.Font(family=icon_fam, size=11) if icon_fam else None

        self.prefs = load_prefs()
        self.apply_size()
        if "festive" not in self.prefs:      # auto-on through December; a saved value always wins
            self.prefs["festive"] = time.localtime().tm_mon == 12
        self.apply_theme()
        self.offset = 0
        if "cx" not in self.prefs or "top" not in self.prefs:
            self.reset_position(save=False)
        self.expanded = False          # logical target (list requested)
        self.exp = 0.0                 # eased 0..1 animation progress
        self.pinned = False            # click-pinned open vs hover-peek
        self.snap = {"best": {"state": "idle"}, "active": 0, "visible": [], "count": 0, "t": now()}
        self.monitor = Monitor(os.getenv("CODEX_HOME") or os.path.expanduser("~/.codex"), ROOT)
        self.completed = {}
        self.geom = None
        self.hits = []
        self.foot_btns = []            # footer icons: (x0, y0, x1, y1, glyph, colour, hover label)
        self.settings = False          # the open panel shows the settings page instead of the list
        self.autostart = False         # "Start with Windows", read when that page opens
        self.row_hover = None          # index into row_rects under the cursor, or None
        self.foot_hover = None         # index into foot_btns under the cursor, or None
        self.foot_label = None         # (x, y, max width) of the footer's hover-label spot
        self.hidden = False            # currently withdrawn (any reason)
        self.force_hidden = False      # hotkey-toggled hide
        self.press = None
        self.dragged = False
        self.dock_hint = False         # dragging inside the right-edge dock zone
        self.filter_provider = None    # side dock: list opened for one agent only
        self.slot_rects = []           # side dock: (y0, y1, provider) per slot, for hover
        self.tip = None                # side dock: hover details window (lazy)
        self.back = Backdrop()         # smooth anti-aliased edge + shadow under the widget
        self.tip_back = Backdrop()     # ... under the hover card
        self.toast_back = Backdrop()   # ... under the done toast
        self.tip_for = None            # provider the tip currently shows
        self.tip_job = None
        self.leave_job = None
        self.hover_job = None
        self.toast = None              # "<agent> finished" card (lazy Toplevel)
        self.toast_hwnd = None
        self.toast_job = None
        self.toast_n = 0               # completions folded into the card while it is up
        self.toast_s = None            # the latest finished session it describes
        self.tour = None               # welcome tour card (lazy Toplevel)
        self.tour_step = None if self.prefs.get("toured") else 0    # which card is up, None when it isn't running
        self.tour_key = None           # what the card on screen was drawn for, None while it is hidden
        self.tour_hits = []
        self.tour_back = Backdrop()    # ... under the tour card
        self.anim_running = False
        self.peeked = False            # side dock: tucked into a thin sliver at the edge (peek mode)
        self.calm_t = time.monotonic() # side dock: last moment it had a reason to stay fully shown
        self.slot_anim = {}            # side dock: provider -> [from_h, to_h, t0], eased slot heights
        self.ghosts = {}               # side dock: provider -> (session, index) of a slot shrinking away
        self.words = {}                # side dock: agent -> [word, shown since, word before it]
        self.unseen = set()            # side dock: finished sessions not looked at yet (green dots)
        self.unsettled = False         # the last frame was mid-animation: draw one more
        self.last_slots = []           # side dock: slots drawn last time (to know where a ghost was)
        self.side_prev = False         # was the last render the collapsed side panel? (else heights snap)
        self.easing = False            # a side slot height ease is in progress (tick runs at 33 ms)
        self.win_rect = (0, 0, 0, 0)   # x, y, w, h of the window as last placed
        self.panel_span = (0, 0)       # side dock: screen y range of the full panel (peek reveal zone)
        self.swallow_release = False   # the press revealed the sliver: ignore its release
        self.cur_total_h = self.S(40)
        self.pop = {}                  # sessionId -> monotonic time it completed
        self.flakes = []               # festive snow particles
        self.fx = None                 # geometry snapshot the festive layer draws from
        self._eq = None                # activity-equalizer params (x_right, cy, state)
        self.sprites = Sprites()       # anti-aliased drawings, see smooth()
        self._held = []                # images on the canvas outside the per-frame redraw (Tk needs a reference)
        self._mascots = []             # Clawd instances to redraw each frame (blink / glance)
        self._overlay = []             # text drawn on TOP of the festive layer (so lights sit behind it)
        self._snow_t = time.monotonic()
        self.bursts = []               # New Year's Eve confetti bursts
        self._burst_t = time.monotonic()
        self.toggle_event = threading.Event()
        self.jump_event = threading.Event()   # Ctrl+Alt+J: jump to the agent that needs you
        self.show_event = threading.Event()   # a second launch of the app: bring the widget back
        # Tray icon (menu, show/hide), which also shows the notifications for long approval waits.
        self.notifier = Tray(self.on_notify_click, on_select=self.toggle_event.set,
                             on_menu=self.tray_menu, on_show=self.show_event.set)
        if not self.notifier.added:                  # no tray (Explorer not running): notifications only
            self.notifier.close()
            self.notifier = Notifier(self.on_notify_click)
        self.light = start_light()     # busylight / phone alerts watcher, only when light.json exists
        self.server = None             # dashboard server we started (on demand, or for the phone view)
        if self.prefs.get("phone"):
            self.start_server()
        self.notified = set()          # once per continuous approval, even across source changes
        self._update_checked = 0.0     # monotonic time of the last GitHub release check
        self._update_worker_ran = False
        self._update_thread_running = False
        self._update_info = None       # (tag, download_page) when a newer release was found, else None
        self.wait_check_t = 0.0        # last time open approvals were checked against the foreground
        self.note = None               # (text, until) short message in the footer, e.g. a failed jump
        self.row_hints = []            # settings page: what each row does, shown while hovering it
        self.row_rects = []            # expanded list: (x0, y0, x1, y1) per session row, for the hand cursor
        self._waits = (0.0, (0, 0))    # (checked at, waits_today()) — read from disk every few seconds
        r.bind("<Destroy>", lambda e: self.notifier.close() if e.widget is r else None)

        c = self.c
        c.bind("<ButtonPress-1>", self.on_press)
        c.bind("<B1-Motion>", self.on_motion)
        c.bind("<ButtonRelease-1>", self.on_release)
        c.bind("<ButtonRelease-3>", self.on_right_click)
        c.bind("<MouseWheel>", self.scroll)
        c.bind("<Enter>", self.on_enter)
        c.bind("<Leave>", self.on_leave)
        c.bind("<Motion>", self.on_hover)

        self.render()
        r.update_idletasks()
        self.apply_style()
        self.monitor.start(lambda extra: snapshot(extra, self.unseen))
        threading.Thread(target=self._hotkey_loop, daemon=True).start()
        r.after(60, self.tick)
        r.after(2000, self.keep_top)

    # -- sizes in physical pixels
    def S(self, v):
        return int(round(v * self.k))

    def T(self, v):
        # like S, for the side bar's text and the room it needs: never below medium, or it is too small to read
        return int(round(v * max(self.k, self.dpi_k)))

    def apply_size(self):
        self.k = self.dpi_k * dict(SIZES)[self.size()]
        for font, pt in ((self.f_big, 12), (self.f_meta, 9), (self.f_tiny, 8), (self.f_row, 9),
                         (self.f_rowb, 9), (self.f_icon, 11)):
            if font:
                k = max(self.k, self.dpi_k) if font is self.f_tiny else self.k      # (see T)
                font.configure(size=-round(pt * k * 96 / 72))    # negative: pixels, so in-between sizes work

    def size(self):
        v = self.prefs.get("size")
        return v if v in ("S", "M", "L") else "M"

    def set_size(self, v):
        self.prefs["size"] = v
        save_prefs(self.prefs)
        self.hide_tip()
        self.hide_toast()
        self.apply_size()
        self.row_hover = None                  # the rows moved from under the cursor
        self.render()

    def hwnd(self):
        return user32.GetParent(self.root.winfo_id())

    def apply_style(self):
        h = self.hwnd()
        if not h:
            return
        style = user32.GetWindowLongW(h, GWL_EXSTYLE)
        user32.SetWindowLongW(h, GWL_EXSTYLE, style | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)

    def keep_top(self):
        h = self.hwnd()
        if h and not self.hidden:
            user32.SetWindowPos(h, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
            self.back.restack(h)
        self.root.after(2000, self.keep_top)

    def apply_theme(self):
        light = self.prefs.get("light", False)
        theme(light)
        if self.prefs.get("festive"):
            festive_palette(light)

    def anchor(self):
        # A screen point inside the monitor the pill lives on: its drop point when side-docked,
        # else just under the top-centre of the capsule. Everything per-screen keys off this.
        p = self.prefs
        if p.get("dock") == "right":
            return p.get("mx", p.get("cx", 0)), p.get("cy", 0)
        return p.get("cx", 0), p.get("top", 0) + self.S(10)

    def area(self):
        return work_area_at(*self.anchor())

    def reset_position(self, save=True):
        l, t, rr, b = self.area()             # re-centre on the screen it is on now
        self.prefs.pop("dock", None)          # back to the top notch
        self.prefs["cx"] = (l + rr) // 2      # centered
        self.prefs["top"] = t                 # docked to the top edge (the notch)
        if save:
            save_prefs(self.prefs)

    # -- global hotkeys run on their own thread with a message loop: Ctrl+Alt+P shows/hides the
    #    widget, Ctrl+Alt+J jumps to the agent that needs you. Either may be taken by another app.
    def _hotkey_loop(self):
        ok_p = user32.RegisterHotKey(None, 1, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_P)
        ok_j = user32.RegisterHotKey(None, 2, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_J)
        if not (ok_p or ok_j):
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                (self.jump_event if msg.wParam == 2 else self.toggle_event).set()

    # -- fullscreen app in the foreground? (then we get out of the way / DND)
    def fullscreen_active(self):
        try:
            fg = user32.GetForegroundWindow()
            if not fg or fg == self.hwnd():
                return False
            cls = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(fg, cls, 256)
            if cls.value in ("Progman", "WorkerW", "Shell_TrayWnd", "Windows.UI.Core.CoreWindow"):
                return False
            # A maximized window is not fullscreen. With an auto-hidden taskbar the work
            # area equals the monitor, so a maximized window (whose invisible borders
            # overhang the screen) would otherwise pass the covers-the-monitor test below
            # and hide the pill behind every maximized app.
            if user32.IsZoomed(fg):
                return False
            wr = wintypes.RECT()
            if not user32.GetWindowRect(fg, ctypes.byref(wr)):
                return False
            mon = user32.MonitorFromWindow(fg, MONITOR_DEFAULTTONEAREST)
            if mon != monitor_at(*self.anchor())[0]:
                return False                  # fullscreen on another screen: stay visible here
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            if not user32.GetMonitorInfoW(mon, ctypes.byref(mi)):
                return False
            m = mi.rcMonitor
            return wr.left <= m.left and wr.top <= m.top and wr.right >= m.right and wr.bottom >= m.bottom
        except Exception:
            return False

    def clock(self):
        # what every looping animation is timed by; "Reduce motion" stops it on a calm pose
        return 1.3 if self.pref("calm") else time.monotonic()

    def pop_progress(self, sid):
        pt = self.pop.get(sid)
        if not pt or self.pref("calm"):
            return 0.0
        e = time.monotonic() - pt
        if e >= POP_SEC:
            return 0.0
        return 1.0 - e / POP_SEC

    # -- what to say: a dim detail line (top) and a bold state word (bottom)
    def describe(self):
        sn = self.snap
        b, t = sn["best"], sn["t"]
        st = b.get("state", "idle")
        has = bool(b.get("sessionId"))
        mascot = mascot_kind(b) if has else None
        proj = clip(b.get("project", ""), 24)
        if st == "permission":
            word, color, parts = "Needs approval", AMBER, [proj, fmt_dur(t - self.wait_since(b))]
        elif b.get("stuck") and st in BUSY:
            word, color, parts = "Looks stuck", AMBER, [proj, clip(b["stuck"], 34)]
        elif st in FAIL:
            word, color, parts = "Failed", RED, [proj, clip(b.get("label", ""), 30)]
        elif st in BUSY:
            word = "Thinking…" if st == "thinking" else "Working"
            color = TEXT
            lab = "" if self.prefs.get("privacy") else clip(b.get("label", ""), 40)
            if lab.rstrip("….") == word.rstrip("…"):
                lab = ""                    # don't say "Thinking" twice
            n = b.get("subagentCount") or 0
            parts = [lab, proj, f"{n} subagent{'s' if n != 1 else ''}" if n else "",
                     fmt_dur(t - b["startedAt"]) if b.get("startedAt") else ""]
        elif st == "done":
            word, color, parts = "Done", OK, [proj, fmt_dur((b.get("turnMs") or 0) / 1000)]
        elif b.get("label") == "Interrupted":
            word, color, parts = "Interrupted", DIM, [proj]
        else:
            word, color, parts = ("Idle" if sn["count"] else "No sessions"), DIM, []
        if has and not mascot:              # agents without a mascot keep a text name
            parts = [agent(b)] + parts
        return st, word, color, "  ·  ".join(p for p in parts if p), mascot

    def mascot_fn(self, kind):
        fn = {"codex": self.draw_codex, "gemini": self.draw_gemini}.get(kind, self.draw_claude)
        color = {"codex": "#8fd0ff", "gemini": "#e0a8ff"}.get(kind, "#ffc45c")

        def draw(cx, cy, r, st, festive, behind=None, pop=0.0):
            # `pop` runs 1 -> 0 as a task finishes: two little hops in a green glow
            # `behind`: the colour under the mascot, to blend a glow into; None for no glow
            if behind:
                pulse = 0.5 + 0.5 * math.sin(self.clock() * 3.2) if st in ATTENTION else 0
                self.smooth(self._halo, cx, cy, r, HOLLY if pop else AMBER if st == "permission" else
                            RED if st in FAIL else color, behind, math.sin(pop * math.pi) ** 0.5 if pop else pulse)
            if pop:
                cy -= self.S(5) * pop * abs(math.sin((1 - pop) * 2 * math.pi))
            self.smooth(fn, cx, cy, r, st, festive)
        return draw

    def smooth(self, draw, *args, canvas=None):
        # Run draw(*args), which paints on self.c, with anti-aliased edges. Without Pillow it
        # simply draws straight onto the canvas as before.
        real = self.c
        if Image is None:
            self.c = canvas or real
            try:
                draw(*args)
            finally:
                self.c = real
            return
        self.c = rec = Recorder()
        try:
            draw(*args)
        finally:
            self.c = real
        if not rec.ops:
            return
        img, x, y = self.sprites.get(rec.ops)
        tags = rec.ops[0][2].get("tags") or ()
        (canvas or real).create_image(x, y, image=img, anchor="nw", tags=tags)
        if "motion" not in tags:
            self._held.append(img)

    def solid(self, canvas, flat, fill, smooth, back):
        inset = back.hwnd is not None
        canvas.create_polygon(grow_poly(flat, -1.0) if inset else flat, fill=fill, outline="", width=0,
                              smooth=smooth and not inset, tags="body")

    def fill_poly(self, flat, fill, tags=()):
        self.smooth(lambda: self.c.create_polygon(flat, fill=fill, outline="", width=0, tags=tags))

    def glyph(self, *args):
        self.smooth(self._glyph, *args)

    def _glyph(self, cx, cy, st, r, pop=0.0, ring=None):
        c, S = self.c, self.S
        w = max(2, S(2.4))
        if ring:
            c.create_oval(cx - r - S(3), cy - r - S(3), cx + r + S(3), cy + r + S(3),
                          tags="motion", outline=ring, width=max(1, S(1.4)))
        if st in BUSY:
            c.create_oval(cx - r, cy - r, cx + r, cy + r, tags="motion", outline=PANEL2 if r > S(5) else LINE, width=w)
            c.create_arc(cx - r, cy - r, cx + r, cy + r, start=-(int(self.clock() * 85) * 3) % 360, extent=110,
                         style="arc", tags="motion", outline=ACCENT, width=w)
        elif st == "permission":
            p = 0.72 + 0.28 * (0.5 + 0.5 * math.sin(self.clock() * 3.2))
            rr = r * p
            c.create_oval(cx - r, cy - r, cx + r, cy + r, tags="motion", outline=AMBER, width=1)
            c.create_oval(cx - rr * 0.7, cy - rr * 0.7, cx + rr * 0.7, cy + rr * 0.7, tags="motion", fill=AMBER, width=0)
        elif st in FAIL:
            c.create_oval(cx - r, cy - r, cx + r, cy + r, tags="motion", fill=RED, width=0)
            q = r * 0.42
            c.create_line(cx - q, cy - q, cx + q, cy + q, tags="motion", fill=PANEL, width=max(2, S(1.8)), capstyle="round")
            c.create_line(cx - q, cy + q, cx + q, cy - q, tags="motion", fill=PANEL, width=max(2, S(1.8)), capstyle="round")
        elif st == "done":
            if pop > 0:  # expanding flash ring on the moment of completion
                fr = r * (1.0 + (1.0 - pop) * 1.6)
                c.create_oval(cx - fr, cy - fr, cx + fr, cy + fr, tags="motion",
                              outline=lerp_color(OK, PANEL, 1.0 - pop), width=max(1, S(1.6)))
            rr = r * (1.0 + 0.18 * math.sin(pop * math.pi))
            c.create_oval(cx - rr, cy - rr, cx + rr, cy + rr, tags="motion", fill=OK, width=0)
            c.create_line(cx - rr * 0.45, cy + rr * 0.02, cx - rr * 0.1, cy + rr * 0.38, cx + rr * 0.5, cy - rr * 0.32,
                          tags="motion", fill=PANEL, width=max(2, S(2)), capstyle="round", joinstyle="round")
        else:
            rr = r * 0.5
            c.create_oval(cx - rr, cy - rr, cx + rr, cy + rr, tags="motion", outline=FAINT, width=max(1, S(1.6)))

    def draw_claude(self, cx, cy, r, st="idle", festive=False):
        # "Clawd" — the pixel mascot: clay block body, two tall eyes, little legs and stubby arms.
        # Reacts to state: blinks on a timer, glances toward the alert when approval is pending, and
        # wears a tiny santa hat in festive mode. Tagged "motion" so it rides the per-frame redraw.
        c, S = self.c, self.S
        clay, eye = "#c0714e", "#141414"
        cyc = cy - r * 0.18                                 # lift so the legs don't drag the mass down
        bw, bh = r * 1.2, r * 0.82
        t = max(1.0, r * 0.3)                               # limb thickness
        tn = self.clock()
        c.create_rectangle(cx - bw - t * 1.2, cyc - r * 0.2, cx - bw + 1, cyc - r * 0.2 + t, fill=clay, width=0, tags="motion")  # left arm
        c.create_rectangle(cx + bw - 1, cyc + r * 0.1, cx + bw + t * 1.2, cyc + r * 0.1 + t, fill=clay, width=0, tags="motion")  # right arm
        span, n = bw * 1.5, 4                               # legs
        for i in range(n):
            lx = cx - span / 2 + i * (span / (n - 1)) - t / 2
            c.create_rectangle(lx, cyc + bh - 1, lx + t, cyc + bh + r * 0.62, fill=clay, width=0, tags="motion")
        c.create_rectangle(cx - bw, cyc - bh, cx + bw, cyc + bh, fill=clay, width=0, tags="motion")              # body
        eox = 0.0                                           # eye glance offset
        if st == "permission":
            eox = -r * 0.24                                 # look toward the pulsing alert (on the left)
        elif st in BUSY:
            eox = r * 0.12 * math.sin(tn * 1.4)            # glance around while working
        ew, eh = r * 0.34, r * 0.74                         # eyes (tall blocks)
        ey = cyc - bh * 0.3
        blink = (tn % 3.4) < 0.12                           # a quick blink roughly every 3.4s
        for ex in (-r * 0.5, r * 0.52):
            if blink:
                c.create_rectangle(cx + ex + eox - ew / 2, ey - S(0.6), cx + ex + eox + ew / 2, ey + S(0.8),
                                   fill=eye, width=0, tags="motion")
            else:
                c.create_rectangle(cx + ex + eox - ew / 2, ey - eh / 2, cx + ex + eox + ew / 2, ey + eh / 2,
                                   fill=eye, width=0, tags="motion")
        if festive:
            self._santa_hat(cx, cyc - bh, bw, r)

    def _halo(self, cx, cy, r, color, behind, pulse):
        # Soft glow behind a mascot, blended from the colour already there. It breathes while the
        # agent is busy or needs you, and stays faint and still (pulse 0) otherwise.
        pulse = round(pulse * 16) / 16
        peak = 0.12 + 0.5 * pulse
        for i in range(14):
            f = (i + 1) / 14                                # 0 at the rim, 1 in the middle
            gr = r * (1.7 - 0.9 * f) * (0.9 + 0.1 * pulse)     # (stays clear of the words below)
            self.c.create_oval(cx - gr, cy - gr, cx + gr, cy + gr,
                               fill=lerp_color(behind, color, peak * f * f * (3 - 2 * f)), width=0, tags="motion")

    def _santa_hat(self, cx, by, bw, r):
        # tiny santa hat sitting on a mascot whose head top is at y=by and half-width is bw
        c, t = self.c, max(1.0, r * 0.3)
        tipx, tipy = cx + bw * 0.5, by - r * 0.95
        c.create_polygon(cx - bw * 0.4, by, cx + bw * 0.4, by, tipx, tipy,
                         fill=BERRY, width=0, smooth=1, tags="motion")
        c.create_rectangle(cx - bw * 0.46, by - t * 0.3, cx + bw * 0.46, by + t * 0.7,
                           fill="#ffffff", width=0, tags="motion")
        pr = t * 0.8
        c.create_oval(tipx - pr, tipy - pr, tipx + pr, tipy + pr, fill="#ffffff", width=0, tags="motion")

    def draw_codex(self, cx, cy, r, st="idle", festive=False):
        # "Cody" — an original little terminal-bot for Codex sessions (not OpenAI's logo): a blue
        # case with a dark screen face, two blinking eyes, a typing cursor for a mouth and an
        # antenna whose tip lights up while it works. Blocky like Clawd so the two read as a pair.
        c, S = self.c, self.S
        case, screen, ink = "#4a7dff", "#0d1424", "#e8f0ff"
        tn = self.clock()
        bw, bh = r * 1.15, r * 0.82                         # case half-width / half-height
        cyc = cy + r * 0.14                                 # drop a touch: the antenna sits above
        k = max(1.0, r * 0.22)                              # chamfered (pixel-rounded) corners
        x0, x1, y0, y1 = cx - bw, cx + bw, cyc - bh, cyc + bh
        ft, fw = max(1.0, r * 0.26), max(1.0, r * 0.34)     # feet
        for fx in (cx - bw * 0.55, cx + bw * 0.55):
            c.create_rectangle(fx - fw / 2, y1 - 1, fx + fw / 2, y1 + ft, fill=case, width=0, tags="motion")
        c.create_rectangle(x0 + k, y0, x1 - k, y1, fill=case, width=0, tags="motion")
        c.create_rectangle(x0, y0 + k, x1, y1 - k, fill=case, width=0, tags="motion")
        m = max(1.5, r * 0.26)                              # screen inset (thicker chin)
        sx0, sx1, sy0, sy1 = x0 + m, x1 - m, y0 + m, y1 - m * 1.5
        c.create_rectangle(sx0, sy0, sx1, sy1, fill=screen, width=0, tags="motion")
        eye = AMBER if st == "permission" else RED if st in FAIL else ink
        eox = 0.0
        if st == "permission":
            eox = -r * 0.18                                 # look toward the pulsing alert
        elif st in BUSY:
            eox = r * 0.1 * math.sin(tn * 1.4)
        es = max(1.5, r * 0.26)                             # square eyes
        ey = sy0 + (sy1 - sy0) * 0.4
        blink = (tn % 3.9) < 0.12                           # out of step with Clawd's blink
        for ex in (-r * 0.4, r * 0.4):
            exx = cx + ex + eox
            if blink:
                c.create_rectangle(exx - es / 2, ey - S(0.6), exx + es / 2, ey + S(0.8),
                                   fill=eye, width=0, tags="motion")
            else:
                c.create_rectangle(exx - es / 2, ey - es / 2, exx + es / 2, ey + es / 2,
                                   fill=eye, width=0, tags="motion")
        cw_, ch_ = max(2.0, r * 0.34), max(1.0, r * 0.14)   # the cursor mouth
        my = sy1 - (sy1 - sy0) * 0.2
        if st in BUSY:                                      # typing: the cursor hops along
            mx = cx - r * 0.3 + (int(tn * 5) % 3) * r * 0.3
            on = True
        else:
            mx = cx
            on = st in ("done", "permission") or st in FAIL or (tn % 1.0) < 0.6   # idle: blinks
        if on:
            mc = OK if st == "done" else eye
            c.create_rectangle(mx - cw_ / 2, my - ch_ / 2, mx + cw_ / 2, my + ch_ / 2,
                               fill=mc, width=0, tags="motion")
        if festive:                                         # santa hat replaces the antenna
            self._santa_hat(cx, y0, bw, r)
        else:                                               # antenna; the tip lights up with activity
            ah, tr = r * 0.42, max(1.5, r * 0.17)
            c.create_line(cx, y0, cx, y0 - ah, fill=case, width=max(1, S(1.4)), tags="motion")
            if st in BUSY:
                tip = lerp_color("#2b3f73", "#8fd3ff", round((0.5 + 0.5 * math.sin(tn * 6)) * 8) / 8)
            elif st == "permission":
                tip = AMBER
            elif st in FAIL:
                tip = RED
            else:
                tip = "#8ea6d8"
            c.create_oval(cx - tr, y0 - ah - tr, cx + tr, y0 - ah + tr, fill=tip, width=0, tags="motion")

    def draw_gemini(self, cx, cy, r, st="idle", festive=False):
        # "Gem" — an original faceted-gem buddy for Gemini sessions (not Google's logo): a violet
        # cut gem with a pale crown, two tall eyes, stubby feet and a glint that sweeps across the
        # crown while it works. Same blocky family as Clawd and Cody.
        c, S = self.c, self.S
        body, crown, shade, dark = "#8b6cf0", "#c4b3ff", "#6a4fd1", "#141414"
        tn = self.clock()
        w = r * 1.2                                         # half-width at the girdle
        ty, gy, by = cy - r * 0.85, cy - r * 0.3, cy + r * 0.85   # table / girdle / bottom
        fw, ft = max(1.0, r * 0.3), max(1.0, r * 0.28)      # feet
        for fx in (cx - w * 0.28, cx + w * 0.28):
            c.create_rectangle(fx - fw / 2, by - 1, fx + fw / 2, by + ft, fill=shade, width=0, tags="motion")
        c.create_polygon(cx - w, gy, cx + w, gy, cx + w * 0.42, by, cx - w * 0.42, by,
                         fill=body, width=0, tags="motion")                       # pavilion (face)
        c.create_polygon(cx + w * 0.25, gy, cx + w, gy, cx + w * 0.42, by,
                         fill=shade, width=0, tags="motion")                      # shaded facet
        c.create_polygon(cx - w * 0.58, ty, cx + w * 0.58, ty, cx + w, gy, cx - w, gy,
                         fill=crown, width=0, tags="motion")                      # crown
        eye = AMBER if st == "permission" else RED if st in FAIL else dark
        eox = -r * 0.2 if st == "permission" else (r * 0.1 * math.sin(tn * 1.4) if st in BUSY else 0.0)
        ew, eh = max(1.5, r * 0.24), max(2.0, r * 0.46)
        ey = gy + r * 0.42
        blink = (tn % 4.4) < 0.12                           # out of step with the other two
        for ex in (-r * 0.36, r * 0.36):
            exx = cx + ex + eox
            if blink:
                c.create_rectangle(exx - ew / 2, ey - S(0.6), exx + ew / 2, ey + S(0.8),
                                   fill=eye, width=0, tags="motion")
            else:
                c.create_rectangle(exx - ew / 2, ey - eh / 2, exx + ew / 2, ey + eh / 2,
                                   fill=eye, width=0, tags="motion")

        def sparkle(sx, sy, sr, col):                       # a little four-point glint
            c.create_polygon(sx, sy - sr, sx + sr * 0.3, sy - sr * 0.3, sx + sr, sy, sx + sr * 0.3, sy + sr * 0.3,
                             sx, sy + sr, sx - sr * 0.3, sy + sr * 0.3, sx - sr, sy, sx - sr * 0.3, sy - sr * 0.3,
                             fill=col, width=0, tags="motion")

        if festive:
            self._santa_hat(cx, ty, w * 0.75, r)
        elif st in BUSY:                                    # glint sweeps across the crown
            f = (tn * 0.9) % 1.0
            sparkle(cx - w * 0.6 + f * w * 1.2, (ty + gy) / 2, max(2.0, r * 0.3), "#ffffff")
        elif st == "done":
            sparkle(cx + w * 0.75, ty - r * 0.1, max(2.0, r * 0.32), GOLD)   # gold reads on light + dark

    def _draw_eq(self, x_r, cy, st):
        # A tiny activity equalizer, right-anchored at x_r, that fills the pill's blank tail and
        # reflects state: dancing bars while busy, an amber pulse on approval, a flat red on
        # failure, a little rising staircase when done, dim flat bars when idle. Tagged "motion".
        c, S = self.c, self.S
        bars, bw, gap, maxh = 4, max(2, S(2.6)), S(2.4), S(14)
        left = x_r - (bars * bw + (bars - 1) * gap)
        t = self.clock()
        if st in BUSY:
            col, base, speed = prov_color(self.snap["best"]), 0.28, 6.0
        elif st == "permission":
            col, base, speed = AMBER, 0.40, 3.0
        elif st in FAIL:
            col = RED
        elif st == "done":
            col = OK
        else:
            col = FAINT
        for i in range(bars):
            if st in BUSY or st == "permission":
                f = base + (1 - base) * (0.5 + 0.5 * math.sin(t * speed + i * 1.1))
            elif st == "done":
                f = 0.30 + 0.20 * i                 # rising staircase
            elif st in FAIL:
                f = 0.45
            else:
                f = 0.22                            # idle: low flat bars
            h = max(S(2), maxh * f)
            bx = left + i * (bw + gap)
            c.create_rectangle(bx, cy - h / 2, bx + bw, cy + h / 2, fill=col, width=0, tags="motion")

    # -- festive layer: snow, string lights, a snowman and a santa hat ------------
    # Everything here is tagged "motion" so it rides the same fast per-frame redraw
    # path as the spinner (delete("motion") + redraw), and reads self.fx (set during
    # render) so the collapsed and expanded layouts both get the same scene.
    def _seed_snow(self, W, H):
        self.flakes = []
        for _ in range(SNOW_FLAKES):
            self.flakes.append({
                "x": random.random(),                       # horizontal position, 0..1 of W
                "y": random.random() * H,                   # vertical, pixels
                "vy": self.S(random.uniform(*SNOW_SPEED)),  # fall speed, px/s
                "r": max(1, self.S(random.choice((1, 1, 1, 1.5)))),
                "amp": self.S(random.uniform(2, 6)),        # sideways sway
                "w": random.uniform(0.4, 1.1),              # sway speed
                "ph": random.uniform(0, 6.28),              # sway phase
                "col": random.choice((SNOWC, FLURRY, FLURRY)),
                "conf": random.choice(BULBS),               # colour used on New Year's Eve
            })
        self._snow_wh = (W, H)

    def _draw_overlay(self):
        # text drawn last, over the festive back-layer, so the lights sit behind it
        c = self.c
        for x, y, text, fill, font, anchor in self._overlay:
            c.create_text(x, y, text=text, fill=fill, font=font, anchor=anchor, tags="motion")

    def _festive_back(self):
        if self.fx:
            self._draw_lights(self.fx, self.clock())

    def _festive_front(self):
        fx = self.fx
        if not fx:
            return
        c, S = self.c, self.S
        bx0, bx1, byTop, byBot = fx["bx0"], fx["bx1"], fx["byTop"], fx["byBot"]
        cw, ch = bx1 - bx0, byBot - byTop                    # snow lives INSIDE the capsule only
        tnow = self.clock()
        lt = time.localtime()
        nye = (lt.tm_mon == 12 and lt.tm_mday == 31) or (lt.tm_mon == 1 and lt.tm_mday == 1)
        if not self.flakes or getattr(self, "_snow_wh", None) != (cw, ch):
            self._seed_snow(cw, ch)
        dt = min(0.12, max(0.0, tnow - self._snow_t))
        self._snow_t = tnow
        vmul = 1.6 if nye else 1.0                           # confetti falls a touch faster
        for fl in self.flakes:
            fl["y"] += fl["vy"] * vmul * dt
            if fl["y"] > ch + S(2):
                fl["y"] = -S(2)
                fl["x"] = (fl["x"] + 0.37) % 1.0
        self.smooth(self._draw_snowdrift, fx, int(tnow * 2) / 2)                       # snow banked along the capsule's bottom
        self.smooth(self._draw_snowman, fx)
        trailc = lerp_color(PANEL, SNOWC, 0.18)              # soft streak each flake leaves behind
        for fl in self.flakes:                               # falling layer, drawn in front
            px = min(max(bx0 + fl["x"] * cw + math.sin(tnow * fl["w"] + fl["ph"]) * fl["amp"],
                         bx0 + fl["r"]), bx1 - fl["r"])
            py = byTop + fl["y"]
            corner = py > byBot - fx["rb"] and not bx0 + fx["rb"] < px < bx1 - fx["rb"]
            if (corner or py + fl["r"] > byBot - S(2) or py - max(S(4), fl["vy"] * 0.05) < byTop + S(2)
                    or not bx0 + S(4) < px < bx1 - S(4)):    # keep it inside the panel's edge
                continue
            if nye:                                          # confetti: tumbling colour chips
                spin = abs(math.sin(tnow * fl["w"] * 3 + fl["ph"]))
                hw, hh = fl["r"] * (0.4 + spin), fl["r"] * 1.3
                c.create_rectangle(px - hw, py - hh, px + hw, py + hh,
                                   fill=fl["conf"], width=0, tags="motion")
            else:
                r = fl["r"]
                tlen = max(S(4), fl["vy"] * 0.05)            # longer streak for faster flakes
                tags = ("motion", "flake")
                c.create_line(px, py - tlen, px, py, fill=trailc, width=max(1, r * 0.6), tags=tags)
                self.smooth(lambda: self.c.create_oval(px - r, py - r, px + r, py + r, fill=lerp_color(PANEL, fl["col"], 0.5), width=0, tags=tags))
        c.tag_raise("flake", "body")                         # snow falls behind the text, never across it
        if nye and not self.pref("calm"):
            self._draw_bursts(fx, tnow)

    def _draw_bursts(self, fx, t):
        c, S = self.c, self.S
        if t - self._burst_t > 2.0:                          # a new firework every ~2s
            self._burst_t = t
            self.bursts.append({"x": fx["bx0"] + random.uniform(0.18, 0.82) * (fx["bx1"] - fx["bx0"]),
                                "y": random.uniform(S(8), max(S(14), fx["byBot"] * 0.5)),
                                "t0": t, "hue": random.randrange(len(BULBS))})
        self.bursts = [b for b in self.bursts if t - b["t0"] < 0.9]
        for b in self.bursts:
            age = (t - b["t0"]) / 0.9
            rad = S(4) + age * S(28)
            rr = max(1, int(S(2.4) * (1 - age)))
            for k in range(12):
                a = k / 12.0 * 2 * math.pi
                dx = math.cos(a) * rad
                dy = math.sin(a) * rad * 0.85 + age * age * S(14)   # a little gravity on the spray
                col = BULBS[(b["hue"] + k) % len(BULBS)]
                c.create_oval(b["x"] + dx - rr, b["y"] + dy - rr,
                              b["x"] + dx + rr, b["y"] + dy + rr, fill=col, width=0, tags="motion")

    def _draw_lights(self, fx, t):
        # string lights draped INSIDE, just under the panel's top edge, gently sagging
        S = self.S
        x0, x1 = fx["bx0"] + S(12), fx["bx1"] - S(12)
        if x1 - x0 < S(20):
            return
        y = fx["byTop"] + S(3)                               # hugs the top edge, clear of the text
        n = max(5, int((x1 - x0) / S(28)))
        pts = [(x0 + (i / n) * (x1 - x0), y + math.sin((i / n) * math.pi) * S(2)) for i in range(n + 1)]
        self.smooth(lambda: self.c.create_line(*[v for p in pts for v in p], fill=WIRE, width=max(1, S(1)), tags="motion"))
        r = max(2, S(2.4))

        def bulb(lx, ly, col, tw):
            c = self.c
            if tw > 0.62:                                          # soft glow when bright
                gr = r + S(2)
                c.create_oval(lx - gr, ly - gr, lx + gr, ly + gr,
                              fill=lerp_color(PANEL, col, 0.22), width=0, tags="motion")
            c.create_oval(lx - r, ly - r, lx + r, ly + r, fill=lerp_color("#2a3630", col, 0.35 + 0.65 * tw),
                          width=0, tags="motion")
        for i, (lx, ly) in enumerate(pts):
            tw = round((0.5 + 0.5 * math.sin(t * 1.8 - i * 0.8)) * 12) / 12   # chase: a wave rippling left→right
            self.smooth(bulb, round(lx), round(ly + S(2)), BULBS[i % len(BULBS)], tw)

    def _draw_snowdrift(self, fx, t):
        # snow banked along the bottom of the capsule, with an uneven crest, clipped to its
        # rounded bottom corners so it never pokes outside the shape. Collapsed view only.
        if fx["expanded"]:
            return
        c, S = self.c, self.S
        e = 1.5                                         # stay inside the body, which is drawn 1 px in
        bx0, bx1, byBot, rb = fx["bx0"] + e, fx["bx1"] - e, fx["byBot"] - e, fx["rb"] - e
        Wd = bx1 - bx0
        if Wd < S(34):
            return

        def span(y):                                    # interior left/right x of the capsule at height y
            if y <= byBot - rb:
                return bx0, bx1
            dy = y - (byBot - rb)
            o = math.sqrt(max(0.0, rb * rb - dy * dy))
            return bx0 + rb - o, bx1 - rb + o

        depth = S(3)
        base = byBot - depth
        n = max(14, int(Wd / S(10)))
        crest = []
        for i in range(n + 1):
            f = i / n
            x = bx0 + f * Wd
            bump = (math.sin(f * 3.3 + 0.5) * S(1.8)      # slow rolling dunes
                    + math.sin(f * 7.7 + 2.1) * S(1.0)
                    + math.sin(f * 17.0 - t * 0.3) * S(0.5))
            y = base - bump
            xl, xr = span(y)
            crest.append((min(max(x, xl), xr), y))
        pts = list(crest)                               # top edge (uneven), left → right
        steps = 6
        for s in range(1, steps + 1):                   # down the right rounded corner
            y = crest[-1][1] + (byBot - crest[-1][1]) * s / steps
            pts.append((span(y)[1], y))
        for s in range(steps + 1):                      # across the bottom + up the left corner
            y = byBot - (byBot - crest[0][1]) * s / steps
            pts.append((span(y)[0], y))
        c.create_polygon(pts, fill=SNOWC, outline="", width=0, tags="motion")
        c.create_line(*[v for p in crest for v in p],   # soft highlight along the crest
                      fill="#eef4fb", width=max(1, S(1)), smooth=True, tags="motion")

    def _draw_snowman(self, fx):
        # collapsed: a tiny snowman in the right corner; expanded: tucked into the header center
        c, S = self.c, self.S
        if fx["expanded"]:
            baseY = fx["byTop"] + S(37)
            cx = (fx["bx0"] + fx["bx1"]) / 2
            rb_, rm, rh = S(6), S(4), S(3)
        else:
            cx = fx["bx1"] - S(15)
            baseY = fx["byBot"] - S(5)
            rb_, rm, rh = S(5), max(2, S(4)), max(2, S(3))
        by = baseY - rb_
        my = by - rb_ - rm + S(2)
        hy = my - rm - rh + S(2)
        for ccy, rr in ((by, rb_), (my, rm), (hy, rh)):
            c.create_oval(cx - rr, ccy - rr, cx + rr, ccy + rr,
                          fill=SNOWC, outline="#cfe0d6", width=max(1, S(1)), tags="motion")
        e = max(1, S(1.0))
        for ex in (-S(2), S(2)):             # eyes
            c.create_oval(cx + ex - e, hy - e, cx + ex + e, hy + e, fill=COAL, width=0, tags="motion")
        c.create_polygon(cx, hy + S(1), cx + S(5), hy + S(2), cx, hy + S(3),
                         fill=CARROT, width=0, tags="motion")                     # nose
        c.create_line(cx - rm, my + rm - S(1), cx + rm, my + rm - S(1),
                      fill=BERRY, width=max(2, S(2)), tags="motion")              # scarf
        c.create_rectangle(cx - rh, hy - rh + S(1), cx + rh, hy - rh + S(3),
                           fill=BERRY, width=0, tags="motion")                    # hat brim
        c.create_rectangle(cx - rh + S(1), hy - rh - S(3), cx + rh - S(1), hy - rh + S(2),
                           fill=BERRY, width=0, tags="motion")                    # hat crown
        c.create_oval(cx - rh + S(1), hy - rh - S(5), cx + rh - S(1), hy - rh - S(1),
                      fill=SNOWC, outline="", width=0, tags="motion")            # snow cap

    # -- layout + draw everything (notch dropdown that hangs from the top edge)
    def render(self):
        S, c = self.S, self.c
        ease = self.exp
        st, word, color, detail, mascot = self.describe()
        best = self.snap["best"]
        festive = self.prefs.get("festive")
        l, top, right_wa, bottom = self.area()
        max_width = min(right_wa - l - S(8), S(640))

        side_dock = self.prefs.get("dock") == "right"   # vertical panel on the right screen edge
        docked = not side_dock and self.prefs["top"] <= top + S(16)   # flush at the top edge → notch dropdown
        fest_layer = festive and not side_dock          # snow/lights are laid out for the horizontal shapes

        opening = ease > 0.001
        expanded = ease > 0.02

        CW, CH = S(340), S(56)                         # collapsed capsule size (compact)
        # Side dock: clicking an agent's slot opens just that agent's sessions in a narrower
        # panel with no footer (right-click or "All sessions" opens the full list + settings).
        agent_view = self.filter_provider if side_dock else None
        EW = min(max_width, S(400) if agent_view else S(560))
        row_h, head_h, foot_h = S(40), S(42), (0 if agent_view else S(40))
        rows_all = self.snap["visible"]
        if agent_view:
            rows_all = [s for s in rows_all if s.get("provider", "claude") == agent_view]
        page = self.settings and expanded
        if page:
            EW = min(max_width, S(400))
        limit = max(1, (bottom - top - CH - head_h - foot_h - S(30)) // row_h)
        if page:
            rows_all = self.settings_items()
            room = bottom - top - 2 * S(14) - head_h - foot_h - S(6)
            most = len(rows_all)                       # furthest scroll that still fills the page
            while most and sum(S(it[0]) for it in rows_all[most - 1:]) <= room:
                most -= 1
            self.offset = max(0, min(self.offset, most))
            rows = rows_all[self.offset:]
            while len(rows) > 1 and sum(S(it[0]) for it in rows) > room:
                rows.pop()
            EH = head_h + sum(S(it[0]) for it in rows) + foot_h + S(6)
        else:
            self.offset = max(0, min(self.offset, max(0, len(rows_all) - limit)))
            rows = rows_all[self.offset:self.offset + limit]
            EH = head_h + max(1, len(rows)) * row_h + foot_h + S(6)

        slots = self.side_slots() if side_dock else []
        ear = S(12)                                      # concave ear size (side dock)
        peek = side_dock and not opening and self.peeked  # tucked into the edge sliver
        side_rows = None
        if side_dock:
            # One slot per agent stacked vertically;
            # the list opens as a wide panel still hugging the right edge.
            cy = self.prefs.get("cy", (top + bottom) // 2)
            if opening:
                bodyW, bodyH, rb = EW, EH, S(20)
                W, total_h = bodyW, bodyH + 2 * ear
                x = right_wa - W
                y = int(cy - total_h / 2)
                y = max(top, min(y, bottom - total_h))
                bx0, bx1, byTop, byBot = 0, W, ear, ear + bodyH
                self.easing = False
            else:
                bodyW, rb = self.T(54), S(18)
                # Heights snap (no ease) on the first collapsed frame after the list, the sliver or
                # the capsule, so opening/closing stays an instant snap; after that they ease.
                side_rows, bodyH, bodyH_max, bodyH_fin = self.side_layout(slots, snap=not self.side_prev or peek or self.pref("calm"))
                # Each end melts into the edge with a long S-curve (edge_wave_flat) reaching `ear`
                # beyond the body, so the window is just the panel: nothing hangs below it.
                ear = S(34)
                panel_h, max_h, fin_h = bodyH + 2 * ear, bodyH_max + 2 * ear, bodyH_fin + 2 * ear
                # The panel stays centred on cy, kept inside the work area. While easing, the window is sized for the larger of old/new heights
                # (resizing a transparent topmost window every frame flickers) and the panel is
                # drawn at its eased height inside it; the window shrinks to fit when the ease ends.
                fy = int(max(top, min(cy - fin_h / 2, bottom - fin_h)))
                self.panel_span = (fy, fy + fin_h)
                if peek:
                    # Peek: a slim bar flush with the edge, same centre, about the body's height.
                    # It stays inside this monitor's work area (another screen may sit to the right).
                    W, total_h = S(6), max(S(36), bodyH_fin)
                    x = right_wa - W
                    y = int(fy + fin_h / 2 - total_h / 2)
                    bx0, bx1, byTop, byBot = 0, W, 0, total_h
                else:
                    W, total_h = bodyW, max_h
                    x = right_wa - W
                    y = int(max(top, min(cy - max_h / 2, bottom - total_h)))
                    py = int(max(top, min(cy - panel_h / 2, bottom - panel_h)))
                    bx0, bx1, byTop, byBot = 0, W, py - y + ear, py - y + ear + bodyH
        else:
            self.easing = False
            bodyW = EW if opening else CW
            bodyH = EH if opening else CH
            # big, smooth bottom radius when docked (notch look); gently rounded all over when floating
            rb = min(S(26), bodyH - S(8)) if docked else min(S(20), bodyH / 2 - S(2))
            side, below = S(7), S(7)                     # room for the soft shadow at the sides + bottom
            above = 0 if docked else S(7)                # flush to the screen top when docked
            W = bodyW + 2 * side
            total_h = bodyH + above + below
            x = int(self.prefs["cx"] - W / 2)
            y = int(self.prefs["top"])
            x = max(l, min(x, right_wa - W))
            y = max(top, min(y, bottom - total_h))
            bx0, byTop = side, above                     # body inset from the window (shadow lives in the gap)
            bx1, byBot = side + bodyW, above + bodyH
        self.cur_total_h, self.cur_W = total_h, W
        self.side_prev = side_dock and not opening and not peek
        self.win_rect = (x, y, W, total_h)

        geom = f"{W}x{total_h}+{x}+{y}"
        if geom != self.geom:
            self.c.config(width=W, height=total_h)   # (the window itself changes in commit_frame)

        # A permission in focus → bypass the layout cache so the amber glow keeps pulsing.
        pops = any(self.pop_progress(s.get("sessionId")) > 0 for s in self.snap["visible"]) or st == "permission"
        words = [self.side_word(s) for s, _ in slots]
        fading = any(w[2] < 1 for w in words)
        self.unsettled = fading or any(self.pop_progress(s.get("sessionId")) > 0 for s in self.snap["visible"])
        layout = (geom, st, word, detail, expanded, self.offset, repr(self.prefs), docked, self.dock_hint,
                  agent_view, page, self.autostart, () if page else tuple(s.get("sessionId") for s in rows),
                  self.snap["t"] if (expanded or side_dock) else 0,   # side slots show elapsed time
                  self.snap["count"], self.snap["active"],
                  # the notch's mini mascots carry their agent's state in their cached args
                  tuple((s.get("provider"), s.get("state")) for s in self.other_agents()),
                  tuple(w[1] for w in words), tuple(tuple(self.agent_dots(s.get("provider", "claude"))) for s, _ in slots))
        # A side height ease also bypasses it: the window size is fixed during the ease, so the
        # cache key alone would freeze the panel at its first eased frame.
        # (and a backdrop that isn't up yet, e.g. right after the widget was shown again, forces a full draw)
        if (not pops and not fading and not self.anim_running and not self.easing and layout == getattr(self, "layout", None)
                and (self.back.shown or not self.back.hwnd)):
            c.delete("motion")
            if fest_layer:
                self._festive_back()          # lights behind everything
            for args in self.moving:
                self.glyph(*args)
            for fn, args in self._mascots:
                fn(*args)
            if self._eq:
                self._draw_eq(*self._eq)
            self._draw_overlay()              # text on top of the lights
            self._draw_foot_hover()
            if fest_layer:
                self._festive_front()         # snow / snowman in front
            return
        self.layout = None if (pops or fading or self.anim_running or self.easing) else layout
        self.moving, self._mascots, self._eq, self._overlay = [], [], None, []
        self._held = []
        c.delete("all")
        self.hits = []
        self.foot_btns, self.foot_label = [], None
        self.fx = {"W": W, "H": total_h, "bx0": bx0, "bx1": bx1, "byTop": byTop,
                   "byBot": byBot, "foot": foot_h, "expanded": expanded,
                   "docked": docked, "rb": rb}
        if peek:
            self.slot_rects = []              # nothing to hover while tucked away
            self.commit_frame(geom, x, y, [self._draw_sliver(W, total_h)], PANEL, shadow=False, edge=EDGE)
            return

        # the body shape: square-top / round-bottom notch when docked, fully-rounded card when floating
        def shape(x0, y0, x1, y1, r):
            if side_dock and not opening:
                return edge_wave_flat(x1, y0, y1, x1 - x0, ear, S(16))
            if side_dock:
                return edge_notch_flat(x1, y0, y1, x1 - x0, r, ear)
            return (rbottom_flat(x0, y0, x1, y1, r) if docked
                    else rr_flat(x0, y0, x1, y1, r))

        # The panel is ONE solid filled polygon with NO outline. tkinter's canvas has no
        # anti-aliasing, so a stroked border traces every pixel stair-step on the rounded
        # corners and looks ragged — a fill-only edge reads much cleaner. Attention states
        # recolour the whole panel instead of adding a border.
        # On the side dock only the slot/row that needs you lights up (see _draw_side), so the
        # panel itself stays neutral and it is obvious WHICH agent is waiting.
        # The open list does the same per row, so there the panel stays neutral too.
        edge = AMBER if st == "permission" else RED if st in FAIL else EDGE
        if side_dock or expanded:
            body = PANEL
            edge = EDGE
        elif st == "permission":
            body = lerp_color(PANEL, AMBER, 0.14 + 0.12 * (0.5 + 0.5 * math.sin(self.clock() * 3.2)))
        elif st in FAIL:
            body = lerp_color(PANEL, RED, 0.16)
        else:
            body = PANEL
        # (the side shape is traced point-for-point: smoothing would round off its sharp ear tips)
        body_poly = shape(bx0, byTop, bx1, byBot, rb)
        # Its own edge is stair-stepped, so it sits 1 px inside the backdrop's anti-aliased one.
        self.solid(c, body_poly, body, not side_dock, self.back)

        if fest_layer:
            self._festive_back()              # lights behind everything
        if page:
            self._draw_settings(bx0, bx1, byTop, byBot, head_h, foot_h, rows)
        elif expanded:
            self._draw_expanded(bx0, bx1, byTop, byBot, head_h, foot_h, row_h, rows,
                                agent_view=agent_view)
        elif side_dock:
            self._draw_side(bx0, bx1, byTop, byBot, side_rows, body, festive)
        else:
            self._draw_collapsed(bx0, bx1, byTop, byBot, st, word, color, detail, mascot, best, festive, body)
        self._draw_overlay()                  # text on top of the lights
        self._draw_foot_hover()
        if fest_layer:
            self._festive_front()             # snow / snowman in front
        if self.dock_hint and not side_dock:  # "release to dock": a lit bar on the right edge
            bw_ = max(3, S(4))
            c.create_rectangle(bx1 - bw_ - S(5), byTop + rb * 0.6, bx1 - S(5), byBot - rb * 0.6,
                               fill=ACCENT, width=0)
        self.commit_frame(geom, x, y, [body_poly], body, edge=edge)

    def commit_frame(self, geom, x, y, polys, color, shadow=True, edge=None):
        # End of a full redraw. Order matters for a flicker-free change: draw the backdrop's new
        # shape first (the slow part), then move/resize the window and paint the finished frame
        # in one go, then swap the backdrop straight after, so the two never sit out of step.
        ready = self.back.prepare(x, y, polys, color, self.area(), self.k, shadow, edge)
        if geom != self.geom:
            self.root.geometry(geom)
            self.geom = geom
        self.root.update_idletasks()
        self.back.commit(self.hwnd(), ready)

    def side_slots(self):
        # One slot per agent: its most urgent visible session (the list is already sorted by
        # urgency) and how many sessions it has. Fixed order so slots don't jump around.
        by = {}
        for s in self.snap["visible"]:
            by.setdefault(s.get("provider", "claude"), []).append(s)
        known = ("claude", "codex", "gemini")
        order = [p for p in known if p in by] + [p for p in by if p not in known]
        if not order:
            return [({"state": "idle", "provider": "claude"}, 0)]
        return [(by[p][0], len(by[p])) for p in order]

    def agent_sessions(self, prov):
        # an agent's sessions in the order of its dots, as (dot kind, session)
        return sorted(((dot_kind(s, self.unseen), s) for s in self.snap["visible"]
                       if s.get("provider", "claude") == prov), key=lambda d: DOT_RANK[d[0]])

    def agent_dots(self, prov):
        # one dot per session; a lone session only gets one while its result is unseen
        kinds = [k for k, _ in self.agent_sessions(prov)]
        return kinds if len(kinds) > 1 or "new" in kinds else []

    def mark_seen(self):
        # opening an agent's list (or the full one) counts as having seen what finished
        self.unseen -= {s.get("sessionId") for s in self.snap["visible"]
                        if self.filter_provider in (None, s.get("provider", "claude"))}

    def _draw_dots(self, x, cy, kinds, behind):
        S, light = self.S, bool(self.prefs.get("light"))
        shown = kinds[:3]
        r, step = (S(3), S(8)) if len(kinds) <= 3 else (2.7 * self.k, 6.5 * self.k)
        y = cy - step * (len(shown) - 1) / 2 - (S(5) if len(kinds) > 3 else 0)       # (room for "+2")
        for kind in shown:
            col = DOTS[DOT_RANK[kind]][2 if light else 1]
            rr = r + S(1) if kind == "ask" else r - S(0.5) if kind == "idle" else r
            if kind == "busy":                          # breathes, so it never looks finished
                pulse = round((0.5 + 0.5 * math.sin(self.clock() * 3.2)) * 8) / 8
                col = lerp_color(behind, col, 0.45 + 0.55 * pulse)
            self.c.create_oval(x - rr, y - rr, x + rr, y + rr, fill=col, width=0, tags="motion")
            y += step

    def slot_loud(self, s):
        # A slot shows its state word only while it matters: working, waiting on you, failed,
        # or finished in the last 30s. Calm slots shrink to just the mascot, keeping the dock slim.
        st = s.get("state", "idle")
        return st in ATTENTION or ((st == "done" or s.get("label") == "Interrupted")
                                   and self.snap["t"] - s.get("ts", 0) <= 30)

    def side_word(self, s):
        # What a slot says, as (word before, word now, fade 0..1). Tools can change several times a
        # second, so an activity word is held for WORD_HOLD before the next one fades in. Anything
        # that matters (approve, failed, stuck, done) shows at once.
        st, prov, now = s.get("state", "idle"), s.get("provider", "claude"), time.monotonic()
        if st not in BUSY or s.get("stuck"):
            self.words.pop(prov, None)
            word = ("Stuck" if st in BUSY else "Stopped" if s.get("label") == "Interrupted" else
                    {"permission": "Approve", "done": "Done", "error": "Failed", "failed": "Failed"}.get(st, "Idle"))
            return "", word, 1.0
        hide = self.prefs.get("privacy")
        word = "Thinking" if st == "thinking" else "Working" if hide else tool_word(s)
        w = self.words.setdefault(prov, [word, now - WORD_FADE, ""])
        # ("Hide tasks" takes effect straight away)
        if word != w[0] and (now - w[1] >= WORD_HOLD or (hide and w[0] not in ("Thinking", "Working"))):
            w[:] = [word, now, w[0]]
        return w[2], w[0], 1.0 if self.pref("calm") else min(1.0, (now - w[1]) / WORD_FADE)

    def slot_h(self, s):
        return self.S(17) + self.T(39) if self.slot_loud(s) else self.S(32)

    def side_layout(self, slots, snap=False):
        # Eased slot heights for the collapsed side panel. Each agent's slot eases (ease-out) from
        # the height it is drawn at now to its new one over SIDE_EASE: growing when it turns loud,
        # shrinking back, growing in from 0 when an agent appears, and shrinking to 0 as an empty
        # "ghost" when one goes away. Returns (rows, body_h now, body_h max during the ease,
        # body_h final); rows are (session, count, drawn height, is_ghost).
        S = self.S
        now = time.monotonic()

        def cur(a):
            t = min(1.0, max(0.0, (now - a[2]) / SIDE_EASE))
            return a[0] + (a[1] - a[0]) * (1 - (1 - t) ** 3)

        prov = lambda s: s.get("provider", "claude")
        targets = {prov(s): self.slot_h(s) for s, _ in slots}
        if snap:
            self.slot_anim = {p: [h, h, now - SIDE_EASE] for p, h in targets.items()}
            self.ghosts = {}
        else:
            for a in self.slot_anim.values():
                if now - a[2] >= SIDE_EASE:
                    a[0] = a[1]                              # finished: settle so max() below is exact
            for p, h in targets.items():
                a = self.slot_anim.get(p)
                if a is None:
                    self.slot_anim[p] = [0, h, now]          # a new agent grows in
                elif a[1] != h:
                    self.slot_anim[p] = [cur(a), h, now]     # restart from where it is drawn now
                self.ghosts.pop(p, None)
            for i, (q, _) in enumerate(self.last_slots):
                p = prov(q)
                if p not in targets and p in self.slot_anim and p not in self.ghosts:
                    self.slot_anim[p] = [cur(self.slot_anim[p]), 0, now]
                    self.ghosts[p] = (q, i)
            for p, a in list(self.slot_anim.items()):
                if p in self.ghosts and now - a[2] >= SIDE_EASE:
                    del self.ghosts[p]                       # fully shrunk away
                if p not in targets and p not in self.ghosts:
                    del self.slot_anim[p]
        self.last_slots = slots
        rows = [(s, n, prov(s), False) for s, n in slots]
        for p, (q, i) in sorted(self.ghosts.items(), key=lambda kv: kv[1][1]):
            rows.insert(min(i, len(rows)), (q, 0, p, True))
        out = [(s, n, int(round(cur(self.slot_anim[p]))), g) for s, n, p, g in rows]
        self.easing = any(now - a[2] < SIDE_EASE for a in self.slot_anim.values())
        pad = S(6) + S(6)                                    # breathing room above the first / below the last slot
        body = pad + sum(h for _, _, h, _ in out)
        body_max = pad + sum(max(a[0], a[1]) if now - a[2] < SIDE_EASE else a[1] for a in self.slot_anim.values())
        return out, body, max(body, int(math.ceil(body_max))), pad + sum(targets.values())

    def slot_elapsed(self, s):
        # how long it has been at it: working since start, waiting since the request, last turn's length
        st, t = s.get("state"), self.snap["t"]
        if st in BUSY and s.get("startedAt"):
            return fmt_short(t - s["startedAt"])
        if st == "permission":
            return fmt_short(t - self.wait_since(s))
        if st == "done" and s.get("turnMs"):
            return fmt_short(s["turnMs"] / 1000)
        return ""

    def _draw_side(self, bx0, bx1, byTop, byBot, rows, body, festive):
        # Right-edge dock: each agent's mascot (or glyph), stacked top to bottom. A slot that needs
        # a look (see slot_loud) adds its state word and elapsed time; one waiting on approval gets
        # a pulsing amber backing (a failed one a faint red) so it is obvious WHICH agent it is.
        # Click a slot for that agent's sessions, hover it for details; right-click opens everything.
        # rows come from side_layout with eased heights: while a slot is still growing its extra
        # lines stay hidden until there is room, then fade in from the panel colour.
        S, c = self.S, self.c
        cx = (bx0 + bx1) / 2
        colors = {"permission": AMBER, "thinking": TEXT, "tool": TEXT, "done": OK, "error": RED, "failed": RED}
        self.slot_rects = []
        y = byTop + S(6)
        for s, n, h, ghost in rows:
            if ghost:                                   # an agent that went away, shrinking to nothing
                y += h
                continue
            sst = s.get("state", "idle")
            loud = self.slot_loud(s)
            prov = s.get("provider", "claude")
            tint = PANEL
            if (sst == "permission" or sst in FAIL) and h > S(16):
                if sst == "permission":
                    tint = lerp_color(PANEL, AMBER, 0.16 + 0.12 * (0.5 + 0.5 * math.sin(self.clock() * 3.2)))
                else:
                    tint = lerp_color(PANEL, RED, 0.16)
                self.fill_poly(rr_flat(bx0 + S(2), y + S(1), bx1 - S(2), y + h - S(1), S(13)), tint)
            if h >= S(24):                              # (a slot growing in shows its mascot once it fits)
                icy = y + (S(17) if loud else S(16))
                kind, dots = mascot_kind(s), self.agent_dots(prov)
                # any of this agent's sessions finishing counts, unless the slot needs you
                pop = 0.0 if sst == "permission" or sst in FAIL else max(
                    (self.pop_progress(q.get("sessionId")) for q in self.snap["visible"]
                     if q.get("provider", "claude") == prov), default=0.0)
                if kind:
                    fn, args = self.mascot_fn(kind), (cx - (S(5) if dots else 0), icy, S(8), sst, festive,
                                                      tint if sst in ATTENTION or pop else None, pop)
                    self._mascots.append((fn, args))
                    fn(*args)
                else:
                    self.moving.append((cx, icy, sst, S(7), self.pop_progress(s.get("sessionId")), None))
                    self.glyph(*self.moving[-1])
            if loud and h >= S(17) + self.T(25):
                fade = (h - S(32)) / max(1, self.slot_h(s) - S(32))
                old, word, turn = self.side_word(s)
                if turn < 1:                            # the old word fades out, then the new one in
                    word, turn = (old, 1 - 2 * turn) if turn < 0.5 else (word, 2 * turn - 1)
                col = AMBER if word == "Stuck" else colors.get(sst, FAINT)
                c.create_text(cx, icy + self.T(19), text=word, fill=lerp_color(tint, col, fade * turn), font=self.f_tiny)
                el = self.slot_elapsed(s)
                if el and h >= S(17) + self.T(35):
                    c.create_text(cx, icy + self.T(30), text=el, fill=lerp_color(tint, DIM, fade), font=self.f_tiny)
                if dots:
                    args = (bx1 - S(9), icy, dots, tint)
                    self._mascots.append((lambda *a: self.smooth(self._draw_dots, *a), args))
                    self.smooth(self._draw_dots, *args)
                    if len(dots) > 3:
                        c.create_text(bx1 - S(9), icy + S(8), text=f"+{len(dots) - 3}", fill=DIM, font=self.f_tiny)
            if n:                                       # (the placeholder slot has no sessions to open)
                self.hits.append((bx0, y, bx1, y + h, lambda p=prov: self.open_agent(p)))
                self.slot_rects.append((y, y + h, prov))
            y += h
    def _draw_sliver(self, W, H):
        # Peek mode: a slim panel-coloured bar flush with the right edge, rounded on its left side,
        # with a faint accent line so it still reads as "Watchwick is here". Hovering the edge
        # (or the bar) or clicking it brings the full panel back; it never opens the list.
        S, c = self.S, self.c
        r = min(W, S(4))
        pts = [(W, 0)]
        for i in range(9):                              # top-left corner, then bottom-left corner
            a = math.pi * 1.5 - (math.pi / 2) * i / 8
            pts.append((r + r * math.cos(a), r + r * math.sin(a)))
        for i in range(9):
            a = math.pi - (math.pi / 2) * i / 8
            pts.append((r + r * math.cos(a), H - r + r * math.sin(a)))
        pts.append((W, H))
        flat = [v for p in pts for v in p]
        c.create_polygon(flat, fill=PANEL, outline="", width=0)
        lx = W / 2
        c.create_line(lx, H * 0.3, lx, H * 0.7, fill=lerp_color(PANEL, ACCENT, 0.5),
                      width=max(1, S(1.5)), capstyle="round")
        return flat

    def other_agents(self):
        # The most urgent attention session of each agent OTHER than the one the notch is
        # following, in a fixed order (claude, codex, gemini, then the rest) so the minis don't
        # swap places; at most 3. The visible list is sorted by urgency, so the first one wins.
        best = self.snap["best"]
        focus = best.get("provider", "claude") if best.get("sessionId") else None
        by = {}
        for s in self.snap["visible"]:
            p = s.get("provider", "claude")
            if p != focus and s.get("state") in ATTENTION:
                by.setdefault(p, s)
        known = ("claude", "codex", "gemini")
        order = [p for p in known if p in by] + [p for p in by if p not in known]
        return [by[p] for p in order[:3]]

    def _draw_collapsed(self, bx0, bx1, byTop, byBot, st, word, color, detail, mascot, best, festive, body):
        # Clean, Dynamic-Island layout: focal icon (left) · two text lines (middle) · indicator (right)
        S = self.S
        cy = (byTop + byBot) / 2
        icx = bx0 + S(28)
        if mascot:
            fn, args = self.mascot_fn(mascot), (icx, cy, S(11), st, festive, body,
                                                  self.pop_progress(best.get("sessionId")))
            self._mascots.append((fn, args))
            fn(*args)
        else:
            self.moving.append((icx, cy, st, S(9), self.pop_progress(best.get("sessionId")), None))
            self.glyph(*self.moving[-1])
        # right-side indicator: a mini mascot per OTHER agent that is busy / waiting / failed (so
        # you can see Codex is still working while the notch follows Claude), else the equalizer
        others = self.other_agents()
        right = bx1 - (S(34) if festive else S(16))   # leave the corner for the snowman when festive
        if others:
            mr, sw = S(8), S(30)                       # mini radius; slot width (Clawd's arms need ~3.2r)
            tot = len(others) * sw
            dx = right - tot + sw / 2
            for s in others:
                kind = mascot_kind(s)
                if kind:
                    fn, args = self.mascot_fn(kind), (dx, cy, mr, s.get("state"), festive)
                    self._mascots.append((fn, args))
                    fn(*args)
                else:                                  # no mascot: keep its glyph, ringed in its colour
                    self.moving.append((dx, cy, s.get("state"), S(4.5),
                                        self.pop_progress(s.get("sessionId")), prov_color(s)))
                    self.glyph(*self.moving[-1])
                dx += sw
            text_right = right - tot - S(12)
            self.c.create_line(text_right + S(6), cy - S(12), text_right + S(6), cy + S(12), fill=EDGE)
            self._eq = None
        else:
            self._eq = (right, cy, st)
            self._draw_eq(*self._eq)
            text_right = right - S(42)
        # two text lines between the icon and the indicator (overlay → above the lights)
        tx = bx0 + S(54)
        maxw = max(S(30), text_right - tx)
        ty, wordw = (cy - S(9) if detail else cy), maxw
        if self.snap["count"] > 1:             # the notch follows one of several: say so, quietly
            many = f"{self.snap['count']} sessions"
            wordw = maxw - self.f_meta.measure(many) - S(10)
            self._overlay.append((text_right, ty + S(1), many, FAINT, self.f_meta, "e"))
        self._overlay.append((tx, ty, fit(word, self.f_big, wordw), color, self.f_big, "w"))
        if detail:
            self._overlay.append((tx, cy + S(10), fit_tail(detail, self.f_meta, maxw), DIM, self.f_meta, "w"))

    def _draw_expanded(self, bx0, bx1, byTop, byBot, head_h, foot_h, row_h, rows, agent_view=None):
        S, c = self.S, self.c
        sn = self.snap
        self.row_rects, self.row_hints = [], []
        hy = byTop + head_h / 2
        if agent_view:                               # one agent's sessions (opened from its side slot)
            title = agent({"provider": agent_view})
            self._overlay.append((bx0 + S(16), hy, title, prov_color({"provider": agent_view}), self.f_rowb, "w"))
            back = "All sessions  ›"
            bw_ = self.f_row.measure(back)
            self._overlay.append((bx1 - S(16), hy, back, DIM, self.f_row, "e"))
            self.hits.append((bx1 - S(20) - bw_, hy - S(11), bx1 - S(12), hy + S(11), self.open_all))
        else:
            self._overlay.append((bx0 + S(16), hy, "Watchwick", ACCENT, self.f_rowb, "w"))
            self._overlay.append((bx1 - S(16), hy,
                                  f"{sn['count']} session{'s' if sn['count'] != 1 else ''}  ·  {sn['active']} active",
                                  FAINT, self.f_row, "e"))
        c.create_line(bx0 + S(12), byTop + head_h, bx1 - S(12), byTop + head_h, fill=LINE)
        y0 = byTop + head_h
        if not rows:
            c.create_text(bx0 + S(16), y0 + row_h / 2, text="No live sessions", anchor="w", fill=FAINT, font=self.f_row)
        for i, s in enumerate(rows):
            cy = y0 + i * row_h + row_h / 2
            if i:
                c.create_line(bx0 + S(12), y0 + i * row_h, bx1 - S(12), y0 + i * row_h, fill=LINE)
            sst = s.get("state", "idle")
            if sst == "permission" or sst in FAIL:           # light up just the row that needs you
                if sst == "permission":
                    tint = lerp_color(PANEL, AMBER, 0.14 + 0.10 * (0.5 + 0.5 * math.sin(self.clock() * 3.2)))
                else:
                    tint = lerp_color(PANEL, RED, 0.14)
                self.fill_poly(rr_flat(bx0 + S(6), y0 + i * row_h + S(3), bx1 - S(6), y0 + (i + 1) * row_h - S(3), S(8)), tint)
                c.create_line(bx0 + S(9), y0 + i * row_h + S(11), bx0 + S(9), y0 + (i + 1) * row_h - S(11),
                              fill=AMBER if sst == "permission" else RED, width=max(2, S(3)), capstyle="round")
            row = (bx0 + S(6), y0 + i * row_h, bx1 - S(6), y0 + (i + 1) * row_h)
            self.row_rects.append(row)
            self.hits.append(row + ((lambda s=s: self.jump(s)),))   # click a session: open its window
            self.moving.append((bx0 + S(22), cy, sst, S(6), self.pop_progress(s.get("sessionId")), None))
            self.glyph(*self.moving[-1])
            if sst == "permission":
                rtext, rc = "needs approval  ·  " + fmt_short(sn["t"] - self.wait_since(s)), AMBER
            elif s.get("stuck") and sst in BUSY:
                rtext, rc = "looks stuck  ·  " + clip(s["stuck"], 30), AMBER
            elif sst in FAIL:
                rtext, rc = "failed", RED
            elif sst in BUSY:
                d = fmt_dur(sn["t"] - s["startedAt"]) if s.get("startedAt") else ""
                n = s.get("subagentCount") or 0
                rtext, rc = "  ·  ".join(xx for xx in ("Working" if self.prefs.get("privacy") else clip(s.get("label", ""), 24),
                                                      f"{n} sub" if n else "", d) if xx), ACCENT
            elif sst == "done":
                rtext, rc = "done" + (f"  ·  {fmt_dur((s.get('turnMs') or 0) / 1000)}" if s.get("turnMs") else ""), OK
            else:
                rtext, rc = ("interrupted" if s.get("label") == "Interrupted" else "idle"), FAINT
            if s.get("tokens"):
                tok = fmt_tok(s["tokens"]) + " tok"
                rtext = (rtext + "  ·  " + tok) if rtext else tok
            rwid = self.f_row.measure(rtext)
            # the state carries the colour; time and tokens stay quiet beside it
            word, sep, rest = rtext.partition("  ·  ")
            c.create_text(bx1 - S(14), cy, text=rest, anchor="e", fill=DIM, font=self.f_row)
            c.create_text(bx1 - S(14) - rwid, cy, text=word + sep, anchor="w", fill=rc, font=self.f_row)
            avail = (bx1 - S(14)) - (bx0 + S(36)) - rwid - S(14)
            nx = bx0 + S(36)
            kind = mascot_kind(s)
            if kind:                                        # Clawd / Cody instead of "Claude Code /"
                fn, args = self.mascot_fn(kind), (nx + S(11), cy, S(7), sst, self.prefs.get("festive"))
                self._mascots.append((fn, args))
                fn(*args)
                nx += S(26)
                proj = s.get("project") or "session"
            else:
                proj = agent(s) + "  /  " + (s.get("project") or "session")
            avail -= nx - (bx0 + S(36))
            name = fit(proj or "session", self.f_rowb, avail)
            c.create_text(nx, cy, text=name, anchor="w", fill=TEXT, font=self.f_rowb)
            title = "" if self.prefs.get("privacy") else s.get("name", "")
            rest = avail - self.f_rowb.measure(name) - S(8)
            if title and rest > S(40):
                c.create_text(nx + self.f_rowb.measure(name) + S(8), cy, anchor="w", fill=FAINT,
                              font=self.f_row, text=fit(title, self.f_row, rest))
        self._draw_row_hover()
        if not foot_h:                               # agent view: no settings footer
            return
        fy = byBot - foot_h / 2 - S(2)
        c.create_line(bx0 + S(12), byBot - foot_h - S(2), bx1 - S(12), byBot - foot_h - S(2), fill=LINE)
        on = self.pref
        if self.f_icon:
            self._draw_footer_icons(bx0, bx1, fy)
            return
        # No icon font on this system: the same four as text buttons.
        ax = bx0 + S(16)
        for text, cb in (("Sound " + ("on" if on("sound") else "off"), lambda: self.option("sound")),
                         ("Show tasks" if on("privacy") else "Hide tasks", lambda: self.option("privacy")),
                         ("Settings", self.open_settings), ("Quit", self.root.destroy)):
            tw = self.f_row.measure(text)
            c.create_text(ax, fy, text=text, anchor="w", fill=DIM, font=self.f_row)
            self.hits.append((ax - S(4), fy - S(11), ax + tw + S(4), fy + S(11), cb))
            ax += tw + S(22)

    # -- settings page: (height, cells) per line, two cells side by side. A cell is
    #    (label, on?, callback, what it does); a heading has only a label.
    def settings_items(self):
        def opt(label, key, hint):
            return label, self.pref(key), lambda: self.option(key), hint

        def head(*labels):
            return 24, [(label, None, None, "") for label in labels]
        return [
            head("LOOK", "ALERTS"),
            (28, [opt("Light theme", "light", "Warm ivory instead of dark"),
                  opt("Sound", "sound", "Plays when a task finishes")]),
            (28, [opt("Festive", "festive", "Snow, string lights and Santa hats"),
                  opt("Finish card", "toasts", "Shows a card when a task finishes")]),
            (28, [opt("Reduce motion", "calm", "Stops animations and uses less CPU"),
                  opt("Approval reminder", "notify", "Notifies you after a 30s wait")]),
            (28, [("Pill size", self.size(), self.next_size, "Small, medium or large"),
                  opt("Do not disturb", "dnd", "Hides it. Ctrl+Alt+P brings it back")]),
            head("BEHAVIOUR"),
            (28, [opt("Hide task names", "privacy", "Keeps what agents work on private"),
                  ("Start with Windows", self.autostart, self.toggle_autostart, "Opens when you sign in")]),
            (28, [opt("Hide when idle", "autohide", "Hides the pill when nothing is running"),
                  opt("Update check", "updates", "Asks GitHub once a day")]),
            (28, [opt("Tuck side bar", "peek", "Slides it to the edge when idle"),
                  ("Show tour", None, self.start_tour, "A quick guide to the pill")]),
        ]

    def next_size(self):
        names = [n for n, _ in SIZES]
        self.set_size(names[(names.index(self.size()) + 1) % len(names)])

    def _sizes(self, x1, cy):
        # S | M | L, the current one filled; each letter is its own click target
        c, S = self.c, self.S
        w, h = S(20), S(18)
        x0 = x1 - w * len(SIZES)
        self.fill_poly(rr_flat(x0, cy - h / 2, x1, cy + h / 2, S(6)), LINE)
        for i, (name, _) in enumerate(SIZES):
            x, on = x0 + i * w, name == self.size()
            if on:
                self.fill_poly(rr_flat(x + S(1), cy - h / 2 + S(1), x + w - S(1), cy + h / 2 - S(1), S(5)), ACCENT)
            c.create_text(x + w / 2, cy, text=name, fill=PANEL if on else DIM, font=self.f_tiny)
            self.hits.append((x, cy - S(14), x + w - 1, cy + S(14), lambda n=name: self.set_size(n)))

    def _switch(self, x1, cy, on):
        c, S = self.c, self.S
        w, h = S(28), S(16)
        c.create_polygon(rr_flat(x1 - w, cy - h / 2, x1, cy + h / 2, h / 2), outline="", width=0,
                         fill=ACCENT if on else EDGE)
        kx, k = (x1 - h / 2 if on else x1 - w + h / 2), h / 2 - S(2)
        c.create_oval(kx - k, cy - k, kx + k, cy + k, fill=PANEL if on else "#ffffff", width=0)

    def _draw_settings(self, bx0, bx1, byTop, byBot, head_h, foot_h, rows):
        S, c = self.S, self.c
        self.row_rects, self.row_hints = [], []
        hy = byTop + head_h / 2
        self.hint_at = (bx1 - S(16), hy, bx1 - bx0 - S(48) - self.f_rowb.measure("‹  Settings"))
        self._overlay.append((bx0 + S(16), hy, "‹  Settings", TEXT, self.f_rowb, "w"))
        self.hits.append((bx0 + S(6), hy - S(14), bx0 + S(30) + self.f_rowb.measure("‹  Settings"), hy + S(14), self.open_all))
        c.create_line(bx0 + S(12), byTop + head_h, bx1 - S(12), byTop + head_h, fill=LINE)
        y = byTop + head_h
        half = (bx1 - bx0 - S(12)) / 2
        for h, cells in rows:
            h = S(h)
            for i, (label, on, cb, hint) in enumerate(cells):
                x0 = bx0 + S(6) + i * half
                if cb is None:
                    c.create_text(x0 + S(10), y + h - S(8), text=label, anchor="w", fill=FAINT, font=self.f_tiny)
                    continue
                box = (x0, y, x0 + half, y + h)
                self.row_rects.append(box)
                self.row_hints.append(hint)
                c.create_text(x0 + S(10), y + h / 2, text=label, anchor="w", fill=TEXT, font=self.f_row)
                x1 = x0 + half - S(10)
                if isinstance(on, str):
                    self._sizes(x1, y + h / 2)              # (before the row's own hit: first match wins)
                elif on is None:
                    c.create_text(x1 - S(2), y + h / 2, text="›", anchor="e", fill=ACCENT, font=self.f_rowb)
                else:
                    self.smooth(self._switch, x1, y + h / 2, on)
                self.hits.append(box + (cb,))
            y += h
        self.hits.append((bx0, byTop + head_h, bx1, y, lambda: None))   # a near miss doesn't close the page
        self._draw_row_hover()
        fy = byBot - foot_h / 2 - S(2)
        c.create_line(bx0 + S(12), byBot - foot_h - S(2), bx1 - S(12), byBot - foot_h - S(2), fill=LINE)
        c.create_text(bx0 + S(16), fy, text="Reset position", anchor="w", fill=ACCENT, font=self.f_row)
        self.hits.append((bx0 + S(8), fy - S(13), bx0 + S(24) + self.f_row.measure("Reset position"), fy + S(13),
                          lambda: (self.reset_position(), self.render())))
        c.create_text(bx1 - S(16), fy, text=f"Watchwick {VERSION}", anchor="e", fill=FAINT, font=self.f_row)

    # -- footer: the few things worth one click (the rest is on the settings page), right-aligned; the free space on the left shows the
    #    label of the icon under the cursor (see _draw_foot_hover), so nothing has to be guessed
    def _draw_footer_icons(self, bx0, bx1, fy):
        S, c, on = self.S, self.c, self.pref
        # (glyph, on?, hover label, callback). on? is None for actions, which have no
        # on/off state and are drawn neutral. Glyphs were picked by rendering them from both
        # Segoe Fluent Icons and Segoe MDL2 Assets (same codepoints in each).
        def tog(key, name, g_on, g_off):
            v = on(key)
            return (g_on if v else g_off, v,
                    f"{name}: {'on' if v else 'off'}", lambda: self.option(key))
        toggles = [
            tog("sound", "Sound", "", ""),            # speaker with waves / speaker muted
            tog("privacy", "Hide tasks", "\uE72E", "\uE785"),               # padlock / open padlock
        ]
        actions = [
            ("\uE713", None, "Settings", self.open_settings),   # gear
            ("", None, "Quit", self.root.destroy),          # power symbol
        ]
        bw, gap = S(28), S(12)                                    # click target per icon; gap before Settings/Quit
        x = bx1 - S(10) - bw * len(actions)
        sep = x - gap / 2
        x0_t = x - gap - bw * len(toggles)
        c.create_line(sep, fy - S(9), sep, fy + S(9), fill=LINE)
        for i, (g, v, label, cb) in enumerate(toggles + actions):
            ax = x0_t + i * bw + (gap if i >= len(toggles) else 0)
            col = ACCENT if v else DIM
            if v:                                       # "on" is a filled chip, not just a colour
                self.fill_poly(rr_flat(ax + S(2), fy - S(12), ax + bw - S(2), fy + S(12), S(7)),
                               lerp_color(PANEL, ACCENT, 0.18))
            c.create_text(ax + bw / 2, fy, text=g, fill=col, font=self.f_icon)
            box = (ax, fy - S(14), ax + bw, fy + S(14))
            self.foot_btns.append(box + (g, RED if label == "Quit" else (ACCENT if v else TEXT), label))
            self.hits.append(box + (cb,))
        self.foot_label = (bx0 + S(16), fy, x0_t - S(8) - (bx0 + S(16)))
        if self.foot_hover is not None and self.foot_hover >= len(self.foot_btns):
            self.foot_hover = None

    def _draw_foot_hover(self):
        # Hover feedback lives on its own tags ("motion" too, so the fast render path clears it
        # with everything else that it redraws), which lets on_hover update just these few items
        # instead of forcing a full re-render on every mouse move.
        c, S = self.c, self.S
        c.delete("foothover")
        if not self.foot_label or not self.foot_btns or self.exp <= 0.02:
            return
        lx, ly, lw = self.foot_label
        tags = ("motion", "foothover")
        if self.foot_hover is None:
            text, col = self.foot_idle_text()
            c.create_text(lx, ly, text=fit(text, self.f_row, lw), anchor="w",
                          fill=col, font=self.f_row, tags=tags)
            return
        x0, y0, x1, y1, g, col, label = self.foot_btns[self.foot_hover]
        self.fill_poly(rr_flat(x0 + S(2), y0 + S(2), x1 - S(2), y1 - S(2), S(7)), LINE, tags)
        c.create_text((x0 + x1) / 2, (y0 + y1) / 2, text=g, fill=col, font=self.f_icon, tags=tags)
        c.create_text(lx, ly, text=fit(label, self.f_rowb, lw), anchor="w",
                      fill=TEXT, font=self.f_rowb, tags=tags)

    def _draw_row_hover(self):
        # The row under the cursor lifts a little. Sits just above the panel, below all row content.
        c, S = self.c, self.S
        c.delete("rowhover", "hint")
        if self.row_hover is None or self.row_hover >= len(self.row_rects):
            return
        x0, y0, x1, y1 = self.row_rects[self.row_hover]
        self.fill_poly(rr_flat(x0, y0 + S(3), x1, y1 - S(3), S(8)), PANEL2, "rowhover")
        c.tag_raise("rowhover", "body")
        if self.row_hover < len(self.row_hints):
            x, y, room = self.hint_at
            c.create_text(x, y, text=fit(self.row_hints[self.row_hover], self.f_row, room), anchor="e",
                          fill=DIM, font=self.f_row, tags="hint")

    def set_row_hover(self, idx):
        if idx != self.row_hover:
            self.row_hover = idx
            self._draw_row_hover()

    def foot_hit(self, x, y):
        return next((i for i, b in enumerate(self.foot_btns) if b[0] <= x <= b[2] and b[1] <= y <= b[3]), None)

    def set_foot_hover(self, idx):
        if idx != self.foot_hover:
            self.foot_hover = idx
            self._draw_foot_hover()

    # -- side dock: open one agent's sessions, or everything
    def open_agent(self, provider):
        self.hide_tip()
        self.filter_provider = provider
        self.set_expand(True, pin=True)

    def open_all(self):
        self.hide_tip()
        self.filter_provider = None
        self.settings = False
        self.offset = 0
        self.row_hover = self.foot_hover = None
        if self.expanded:
            self.render()                  # already open (e.g. "All sessions" from an agent view)
        else:
            self.set_expand(True, pin=True)

    def open_settings(self):
        self.settings, self.offset = True, 0
        self.row_hover = self.foot_hover = None
        self.autostart = autostart_get()
        self.render()

    # -- expansion animation
    def set_expand(self, want, pin=None):
        if pin is not None:
            self.pinned = pin
        if want or self.expanded:                  # (on closing too: something may have finished meanwhile)
            self.mark_seen()
        self.expanded = want
        self.foot_hover = self.row_hover = None    # stale hover from the last time it was open
        if not want:
            self.filter_provider = None
            self.settings = False
        if want:
            self.offset = 0
        if not self.anim_running:
            self.anim_running = True
            self.animate()

    def animate(self):
        # Snap open/closed. Tweening a borderless, transparent, always-on-top window on
        # Windows stutters (every frame resizes the window), and sliding a full-width panel
        # behind the narrow pill pokes out around it. Snapping is instant and artifact-free;
        # the panel is simply drawn at its final place, so its buttons stay where they are.
        self.exp = 1.0 if self.expanded else 0.0
        self.anim_running = False
        self.render()

    # -- behaviour
    def should_hide(self):
        if not self.prefs.get("autohide") or self.expanded or self.tour_step is not None:
            return False
        b = self.snap["best"]
        st = b.get("state", "idle")
        return st == "idle" or (st == "done" and self.snap["t"] - b.get("ts", 0) > 30)

    def tick(self):
        changed = False
        if self.jump_event.is_set():
            self.jump_event.clear()
            self.jump_to_needed()
        if self.show_event.is_set():
            self.show_event.clear()
            self.force_hidden = True                 # the branch below flips it back to shown
            self.toggle_event.set()
        if self.toggle_event.is_set():
            self.toggle_event.clear()
            self.force_hidden = not self.force_hidden
            # Summoning it back (hotkey) must escape DND, or DND would trap it hidden.
            if not self.force_hidden and self.prefs.get("dnd"):
                self.prefs["dnd"] = False
                save_prefs(self.prefs)

        finished = []                              # sessions that completed since the last load
        current = self.monitor.latest
        if current is not None and current is not self.snap:
            previous = {s.get("sessionId"): s.get("state") for s in self.snap["visible"]}
            self.snap = current
            self.completed = {k: v for k, v in self.completed.items() if k in previous}
            for s in self.snap["visible"]:
                sid = s.get("sessionId")
                if s.get("state") != "done":
                    continue
                key = s.get("turnKey")
                duplicate = key and self.completed.get(sid) == key
                if key:
                    self.completed[sid] = key
                if not duplicate and previous.get(sid) in BUSY + ("permission",):
                    self.pop[sid] = time.monotonic()
                    finished.append(s)
            self.unseen |= {s.get("sessionId") for s in finished}
            self.unseen &= {s.get("sessionId") for s in self.snap["visible"] if s.get("state") == "done"}
            if self.prefs.get("dock") != "right":
                self.unseen.clear()                # only the side dock shows them
            if self.prefs.get("sound") and finished:
                if self.prefs.get("festive"):
                    play_jingle()                      # sleigh bells for the season
                else:
                    try:
                        winsound.PlaySound("SystemAsterisk", winsound.SND_ALIAS | winsound.SND_ASYNC)
                    except RuntimeError:
                        pass
            self.check_waits()
            if self.tip_for:                       # keep an open details card current
                self.show_tip(self.tip_for)
            changed = True

        self.pop = {k: v for k, v in self.pop.items() if time.monotonic() - v < POP_SEC}
        self.maybe_update()

        hide = self.force_hidden or self.prefs.get("dnd") or self.fullscreen_active() or self.should_hide()
        if hide and not self.hidden:
            self.root.withdraw()
            self.back.hide()
            self.hide_tip()
            self.hide_toast()                      # never leave a card floating with no widget
            self.hide_tour()                       # (comes back with the widget, at the same step)
            self.hidden = True
        elif not hide and self.hidden:
            self.root.deiconify()
            self.root.update_idletasks()
            self.apply_style()
            self.hidden = False
            changed = True
        if finished:                               # after the hide check: hidden → no toast
            self.toast_done(finished)

        if self.update_peek():
            changed = True

        pops = any(self.pop_progress(s.get("sessionId")) > 0 for s in self.snap["visible"])
        # Work that needs a fast, smooth frame: a completion pop, an open/close, a side ease, or
        # any active agent anywhere (focused, a notch mini, a side slot or a list row).
        # With "Reduce motion" on nothing loops, so it only redraws when something has changed.
        calm = self.pref("calm")
        active_anim = pops or self.anim_running or self.easing or (not calm and any(
            s.get("state") in ATTENTION for s in self.snap["visible"]))
        # Festive decoration animates on its own, but when it is the ONLY thing moving (idle, nothing
        # waiting) it ticks at ~15 fps instead of 30 so an all-December widget isn't a constant drain.
        festive_anim = bool(self.prefs.get("festive")) and not calm
        animating = active_anim or festive_anim
        if not self.hidden and (changed or animating or self.unsettled) and not self.anim_running:
            self.render()                          # (render may start a side height ease → self.easing)
        self.update_tour()
        if self.hidden:
            delay = 220
        elif active_anim:
            delay = 33 if not festive_anim or pops or self.anim_running or self.easing else 50   # (snow costs more)
        elif festive_anim:
            delay = 66
        else:
            delay = 220
        self.root.after(delay, self.tick)

    # -- side dock peek: tuck into a sliver when nothing has needed a look for a while
    def update_peek(self):
        # Returns True when the peek state flipped (the caller re-renders). Any reason to stay
        # fully shown (a loud slot, the mouse over the window or at the screen edge beside it)
        # re-arms the PEEK_AFTER timer, so after a mouse reveal it stays while hovered and the
        # countdown starts again only once the mouse has left.
        now = time.monotonic()
        if (self.prefs.get("dock") != "right" or not self.prefs.get("peek", True) or self.expanded
                or self.exp > 0 or self.press or self.dragged or self.hidden):
            self.calm_t = now
            return self.set_peek(False)
        reason = bool(self.unseen) or self.tour_step is not None or any(self.slot_loud(s) for s, _ in self.side_slots())
        pos = None if reason else cursor_pos()
        if pos:
            px, py = pos
            x, y, w, h = self.win_rect
            right = self.area()[2]                 # this monitor's work-area edge, not the primary's
            over = x <= px < x + w and y <= py < y + h
            near = right - self.S(6) <= px < right and self.panel_span[0] <= py < self.panel_span[1]
            reason = over or near
        if reason:
            self.calm_t = now
            return self.set_peek(False)
        if now - self.calm_t >= PEEK_AFTER:
            return self.set_peek(True)
        return False

    def set_peek(self, want):
        if want == self.peeked:
            return False
        self.peeked = want
        if want:
            self.hide_tip()                        # no hover card hanging off a tucked-away panel
        return True

    def reveal(self):
        # bring the full panel back at once (mouse entered / clicked the sliver)
        self.calm_t = time.monotonic()
        if self.set_peek(False):
            self.render()

    def on_right_click(self, _):
        if self.peeked:
            self.reveal()                          # a click on the sliver only reveals the panel
            return
        self.click_toggle()

    def click_toggle(self):
        if self.expanded and self.pinned:
            self.set_expand(False, pin=False)
        elif self.expanded and not self.pinned:
            self.pinned = True
        else:
            self.set_expand(True, pin=True)

    def scroll(self, event):
        if self.expanded:
            self.offset += -1 if event.delta > 0 else 1
            self.render()

    def pref(self, key):
        # A toggle's effective value: missing keys are off, except the DEFAULT_ON ones.
        return bool(self.prefs.get(key, key in DEFAULT_ON))

    def option(self, key):
        self.prefs[key] = not self.pref(key)
        if key in ("light", "festive"):
            self.apply_theme()
        if key == "updates" and self.prefs[key]:
            self._update_worker_ran = False     # check GitHub soon after it's switched on
        save_prefs(self.prefs)
        self.render()

    def on_press(self, e):
        self.hide_tip()
        self.hide_toast()                  # it is placed against the widget; a drag would strand it
        if self.peeked:
            # A click on the sliver only reveals the panel: swallow the release so it neither
            # opens the list nor starts a drag.
            self.swallow_release = True
            self.press = None
            self.reveal()
            return
        if self.prefs.get("dock") == "right":
            # dragging out of the side dock turns it back into the capsule, held under the cursor
            cx0, top0 = e.x_root, e.y_root - self.S(26)
        else:
            cx0, top0 = self.prefs["cx"], self.prefs["top"]
        self.press = (e.x_root, e.y_root, cx0, top0)
        self.dragged = False

    def on_motion(self, e):
        if not self.press:
            return
        dx, dy = e.x_root - self.press[0], e.y_root - self.press[1]
        if not self.dragged and abs(dx) + abs(dy) < self.S(4):
            return
        self.dragged = True
        self.prefs.pop("dock", None)
        self.prefs["cx"] = self.press[2] + dx
        self.prefs["top"] = self.press[3] + dy
        self.dock_hint = self.in_dock_zone(e.x_root, e.y_root)   # light the edge bar: "release to dock"
        self.render()

    def in_dock_zone(self, x_root, y_root):
        # Generous target for the side dock: the pill's right edge near the screen edge, OR the
        # cursor itself near it (the window stops at the edge, so the cursor is what people aim).
        # "The screen" is the one under the cursor, so each monitor's right edge works.
        r = work_area_at(x_root, y_root)[2]
        half = getattr(self, "cur_W", self.S(320)) / 2
        return self.prefs["cx"] + half >= r - self.S(48) or x_root >= r - self.S(80)

    def snap_to_edges(self, x_root, y_root):
        margin, thr = self.S(10), self.S(40)
        half = getattr(self, "cur_W", self.S(320)) / 2
        if self.in_dock_zone(x_root, y_root):    # dropped near the right edge → vertical side dock
            l, t, r, b = work_area_at(x_root, y_root)
            self.prefs["dock"] = "right"
            self.prefs["mx"] = r - self.S(20)    # remembers WHICH screen's edge it hugs
            self.prefs["cy"] = int(max(t + 1, min(self.prefs["top"] + self.cur_total_h / 2, b - 1)))
            return
        l, t, r, b = self.area()                 # the screen the capsule is on
        cx = self.prefs["cx"]
        for target in (l + half + margin, (l + r) / 2):
            if abs(cx - target) < thr:
                self.prefs["cx"] = int(target)
                break
        if self.prefs["top"] < t + thr:          # drop near the top edge → dock into the notch
            self.prefs["top"] = t
        else:
            self.prefs["top"] = max(t, min(self.prefs["top"], b - self.cur_total_h))

    def on_release(self, e):
        if self.swallow_release:
            self.swallow_release = False
            return
        if self.dragged:
            self.snap_to_edges(e.x_root, e.y_root)
            save_prefs(self.prefs)
            self.press, self.dragged, self.dock_hint = None, False, False
            self.render()
            return
        self.press = None
        for x0, y0, x1, y1, cb in self.hits:
            if x0 <= e.x <= x1 and y0 <= e.y <= y1:
                self.pinned = True
                cb()
                return
        self.click_toggle()

    def on_enter(self, _):
        # Hover no longer opens the pill — only a click does. We still cancel any pending
        # auto-collapse so moving the mouse onto an open panel keeps it open.
        if self.peeked:                       # the mouse reached the sliver: show the panel now
            self.reveal()
        if self.leave_job:
            self.root.after_cancel(self.leave_job)
            self.leave_job = None

    def on_leave(self, _):
        self.hide_tip()
        self.set_foot_hover(None)
        self.set_row_hover(None)
        if self.hover_job:
            self.root.after_cancel(self.hover_job)
            self.hover_job = None
        if self.expanded and not self.pinned and not self.press:
            self.leave_job = self.root.after(700, self.collapse)

    # -- side dock hover card: project, task and timing for the agent under the cursor
    def on_hover(self, e):
        # footer icons: show the label of the one under the cursor (any dock mode)
        self.set_foot_hover(self.foot_hit(e.x, e.y) if self.expanded and not self.press else None)
        row = next((i for i, (x0, y0, x1, y1) in enumerate(self.row_rects)
                    if x0 <= e.x <= x1 and y0 <= e.y <= y1), None) if self.expanded and not self.press else None
        self.set_row_hover(row)
        want = "hand2" if row is not None else ""
        if self.c.cget("cursor") != want:
            self.c.config(cursor=want)
        if self.prefs.get("dock") != "right" or self.expanded or self.press or self.peeked:
            self.hide_tip()
            return
        prov = next((p for y0, y1, p in self.slot_rects if y0 <= e.y < y1), None)
        if prov == self.tip_for:
            return
        if self.tip_job:
            self.root.after_cancel(self.tip_job)
            self.tip_job = None
        if prov is None:
            self.hide_tip()
        elif self.tip_for:                          # already showing one: switch at once
            self.show_tip(prov)
        else:                                       # small delay so passing the mouse over is quiet
            self.tip_job = self.root.after(250, lambda: self.show_tip(prov))

    def hide_tip(self):
        if self.tip_job:
            self.root.after_cancel(self.tip_job)
            self.tip_job = None
        self.tip_for = None
        if self.tip is not None:
            self.tip.withdraw()
        self.tip_back.hide()

    def show_tip(self, prov):
        self.tip_job = None
        rect = next(((y0, y1) for y0, y1, p in self.slot_rects if p == prov), None)
        every = self.agent_sessions(prov)           # same order as the dots
        kinds, sessions = [k for k, _ in every[:3]], [s for _, s in every[:3]]
        if rect is None or not sessions or self.hidden or self.expanded or self.peeked:
            self.hide_tip()
            return
        S = self.S
        if self.tip is None:
            t = self.tip = tk.Toplevel(self.root)
            t.overrideredirect(True)
            t.configure(bg=KEY)
            t.attributes("-topmost", True)
            t.attributes("-transparentcolor", KEY)
            t.withdraw()
            self.tip_c = tk.Canvas(t, bg=KEY, highlightthickness=0, bd=0)
            self.tip_c.pack(fill="both", expand=True)
        words = {"permission": ("Needs approval", AMBER), "thinking": ("Thinking", TEXT), "tool": ("Working", TEXT),
                 "done": ("Done", OK), "error": ("Failed", RED), "failed": ("Failed", RED)}
        lines = []                                  # (text, font, colour, gap above)
        lines.append((agent(sessions[0]), self.f_rowb, prov_color(sessions[0]), 0))
        for kind, s in zip(kinds, sessions):
            st = s.get("state", "idle")
            word, col = words.get(st, ("Idle", FAINT))
            if st == "tool" and not self.prefs.get("privacy"):
                word = tool_word(s)
            if kind == "new":                       # matches its green dot
                word, col = "Finished", DOTS[DOT_RANK["new"]][2 if self.prefs.get("light") else 1]
            if s.get("label") == "Interrupted":
                word = "Interrupted"
            if s.get("stuck") and st in BUSY:
                word, col = "Looks stuck: " + s["stuck"], AMBER
            elif s.get("subagentCount") and st in BUSY:
                word += f"  ·  {s['subagentCount']} subagent{'s' if s['subagentCount'] != 1 else ''}"
            el = self.slot_elapsed(s)
            lines.append((clip(s.get("project") or "session", 32) + "  ·  " + client_of(s), self.f_rowb, TEXT, S(8)))
            lines.append(("  ·  ".join(x for x in (word, el) if x), self.f_meta, col, S(2)))
            task = "" if self.prefs.get("privacy") else (s.get("label") if st in BUSY else s.get("name"))
            if task:
                lines.append((clip(task, 48), self.f_meta, DIM, S(1)))
        if len(every) > len(sessions):
            lines.append((f"+{len(every) - len(sessions)} more  ·  click to see all", self.f_meta, FAINT, S(8)))
        pad, arrow = S(12), S(7)
        tw = min(S(300), max(f.measure(txt) for txt, f, _, _ in lines))
        th = sum(f.metrics("linespace") + gap for _, f, _, gap in lines)
        W, H = int(tw + 2 * pad + arrow), int(th + 2 * pad)
        # place it to the left of the dock, centred on the slot, kept on screen
        l, top, r, b = self.area()
        cy = self.root.winfo_rooty() + (rect[0] + rect[1]) / 2
        x = int(self.root.winfo_rootx() - W - S(4))
        y = int(max(top, min(cy - H / 2, b - H)))
        c = self.tip_c
        c.delete("all")
        c.config(width=W, height=H)
        body_r = W - arrow
        tip_polys = [rr_flat(0, 0, body_r, H, S(10)), None]
        self.solid(c, tip_polys[0], PANEL2, True, self.tip_back)
        ay = max(S(14), min(cy - y, H - S(14)))     # little arrow pointing at the slot
        tip_polys[1] = [body_r - S(2), ay - arrow, W - S(1), ay, body_r - S(2), ay + arrow]
        c.create_polygon(tip_polys[1], fill=PANEL2, outline="", width=0)
        ty = pad
        for txt, f, col, gap in lines:
            ty += gap
            c.create_text(pad, ty, text=fit(txt, f, tw), anchor="nw", fill=col, font=f)
            ty += f.metrics("linespace")
        self.tip.geometry(f"{W}x{H}+{x}+{y}")
        if self.tip_for is None:
            self.tip.deiconify()
            h = user32.GetParent(self.tip.winfo_id())
            if h:
                style = user32.GetWindowLongW(h, GWL_EXSTYLE)
                user32.SetWindowLongW(h, GWL_EXSTYLE, style | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
        self.tip.update_idletasks()
        if self.tour_key:                           # the tour card sits in the same spot: go in front of it
            user32.SetWindowPos(user32.GetParent(self.tip.winfo_id()), HWND_TOPMOST, 0, 0, 0, 0,
                                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        self.tip_back.place(user32.GetParent(self.tip.winfo_id()), x, y, tip_polys, PANEL2, self.area(), self.k, edge=EDGE)
        self.tip_for = prov

    # -- done toast: "Codex finished / storefront · 2m 10s" for TOAST_MS, click to dismiss.
    # Completions that land while it is up fold into it: "2 tasks finished" + the latest project.
    def toast_done(self, finished):
        if not self.prefs.get("toasts", True) or self.hidden or self.tour_step is not None:
            return
        up = self.toast_job is not None
        self.toast_n = (self.toast_n if up else 0) + len(finished)
        self.toast_s = max(finished, key=lambda s: s.get("ts", 0))
        if self.toast_job:
            self.root.after_cancel(self.toast_job)
        self.toast_job = self.root.after(TOAST_MS, self.hide_toast)
        self.show_toast()

    def hide_toast(self):
        if self.toast_job:
            self.root.after_cancel(self.toast_job)
        self.toast_job, self.toast_n = None, 0
        self.toast_back.hide()
        if self.toast is not None:
            self._hide_card(self.toast, self.toast_hwnd)

    # Cards (the toast and the tour) are built once, like the hover card, but shown/hidden with
    # ShowWindow(SW_SHOWNOACTIVATE) rather than Tk's deiconify, which shows the window ACTIVATED
    # (it would steal focus).
    def _card(self, on_click):
        t = tk.Toplevel(self.root)
        t.overrideredirect(True)
        t.configure(bg=KEY)
        t.attributes("-topmost", True)
        t.attributes("-transparentcolor", KEY)
        t.geometry("1x1+-32000+-32000")            # first map happens off-screen
        c = tk.Canvas(t, bg=KEY, highlightthickness=0, bd=0)
        c.pack(fill="both", expand=True)
        c.bind("<ButtonRelease-1>", on_click)
        t.update_idletasks()                        # map it so its Win32 frame exists
        h = user32.GetParent(t.winfo_id()) or None
        if h:
            style = user32.GetWindowLongW(h, GWL_EXSTYLE)
            user32.SetWindowLongW(h, GWL_EXSTYLE, style | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
        self._hide_card(t, h)
        return t, c, h

    def _show_card(self, t, h, back, W, H, x, y, poly):
        t.geometry(f"{W}x{H}+{x}+{y}")
        t.update_idletasks()
        if h:
            user32.ShowWindow(h, SW_SHOWNOACTIVATE)
            user32.SetWindowPos(h, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        else:
            t.deiconify()
        back.place(h or user32.GetParent(t.winfo_id()), x, y, [poly], PANEL2, self.area(), self.k, edge=EDGE)

    def _hide_card(self, t, h):
        if h:
            user32.ShowWindow(h, SW_HIDE)
        else:
            t.withdraw()

    def show_toast(self):
        s, n, S = self.toast_s, self.toast_n, self.S
        if self.toast is None:
            self.toast, self.toast_c, self.toast_hwnd = self._card(lambda e: self.hide_toast())
        title = f"{agent(s)} finished" if n <= 1 else f"{n} tasks finished"
        dur = fmt_dur((s.get("turnMs") or 0) / 1000)
        lines = [(title, self.f_rowb, prov_color(s), 0)]   # (text, font, colour, gap above)
        sub = "  ·  ".join(x for x in (clip(s.get("project", ""), 32), dur) if x)
        if sub:
            lines.append((sub, self.f_meta, DIM, S(2)))
        task = "" if self.prefs.get("privacy") or n > 1 else s.get("name", "")
        if task:
            lines.append((clip(task, 48), self.f_meta, FAINT, S(1)))
        pad, ir = S(12), S(8)
        tx = pad + 2 * ir + S(10)                   # text starts right of the check badge
        tw = min(S(260), max(f.measure(txt) for txt, f, _, _ in lines))
        th = sum(f.metrics("linespace") + gap for _, f, _, gap in lines)
        W, H = int(tx + tw + pad), int(max(th, 2 * ir) + 2 * pad)
        x, y = self._toast_xy(W, H, s.get("provider", "claude"))
        c = self.toast_c
        c.delete("all")
        c.config(width=W, height=H)
        toast_poly = rr_flat(0, 0, W, H, S(12))
        self.solid(c, toast_poly, PANEL2, True, self.toast_back)
        icx, icy = pad + ir, H / 2                  # green check badge (static: no per-frame redraw)

        def badge():
            self.c.create_oval(icx - ir, icy - ir, icx + ir, icy + ir, fill=OK, width=0)
            self.c.create_line(icx - ir * 0.45, icy + ir * 0.02, icx - ir * 0.1, icy + ir * 0.38,
                               icx + ir * 0.5, icy - ir * 0.32,
                               fill=PANEL2, width=max(2, S(2)), capstyle="round", joinstyle="round")
        self.smooth(badge, canvas=c)
        self._toast_img = self._held[-1] if self._held else None    # outlives the pill's own redraws
        ty = (H - th) / 2
        for txt, f, col, gap in lines:
            ty += gap
            c.create_text(tx, ty, text=fit(txt, f, tw), anchor="nw", fill=col, font=f)
            ty += f.metrics("linespace")
        self._show_card(self.toast, self.toast_hwnd, self.toast_back, W, H, x, y, toast_poly)

    # -- welcome tour: three small cards beside the widget, shown once (and again from settings)
    def start_tour(self):
        self.set_expand(False, pin=False)
        self.tour_step = 0
        self.update_tour()

    def end_tour(self):
        self.tour_step = None
        self.hide_tour()
        if not self.prefs.get("toured"):
            self.prefs["toured"] = True
            save_prefs(self.prefs)

    def hide_tour(self):
        if self.tour_key:
            self.tour_key = None
            self.tour_back.hide()
            self._hide_card(self.tour[0], self.tour[2])

    def tour_next(self):
        self.tour_step += 1
        if self.tour_step > 2:
            self.end_tour()
        else:
            self.update_tour()

    def on_tour_click(self, e):
        for x0, y0, x1, y1, cb in self.tour_hits:
            if x0 <= e.x <= x1 and y0 <= e.y <= y1:
                cb()
                return

    def tour_page(self, side):
        # (title, intro, rows of (key, text)); a dot's kind stands in for the key on the first card
        if self.tour_step == 0:
            return ("What the dots mean",
                    "When an agent has several sessions, each one gets a dot beside its mascot." if side else
                    "The side bar shows a dot for each session. Drag the pill to the right edge to get it.", TOUR_DOTS)
        if self.tour_step == 1:
            return ("Getting around", "", (
                ("Click", "See that agent's sessions"), ("Hover", "See what it's working on"),
                ("Right-click", "Full list and settings"), ("Drag", "Move it, or drop it at the top")) if side else (
                ("Click", "Open the list of sessions"), ("Gear icon", "Settings, inside the list"),
                ("Drag", "Move it anywhere"), ("Right edge", "Drop it there for the side bar")))
        return ("Need it out of the way?", "", (
            ("Ctrl+Alt+P", "Hide it, or bring it back"), ("Ctrl+Alt+J", "Jump to who needs you"),
            ("Settings", "Do not disturb, and this tour")))

    def update_tour(self):
        # Runs every tick while the tour is on, so the card follows the widget; it only draws when
        # something about it changed.
        if self.tour_step is None or self.hidden:
            return
        S, step = self.S, self.tour_step
        side = self.prefs.get("dock") == "right"
        lh = self.f_row.metrics("linespace")
        pad, W = S(14), S(296)
        top = pad + lh + S(6)                       # where the page starts, under the title
        body = 2 * lh + S(8) + 5 * S(20)            # room for the first page, so every card is one size
        foot = S(26)
        H = int(top + body + S(10) + foot + pad)
        x, y = self._toast_xy(W, H, None)
        key = (step, side, x, y, W, PANEL2, ACCENT)
        if key == self.tour_key:
            return
        if self.tour is None:
            self.tour = self._card(self.on_tour_click)
        t, c, h = self.tour
        title, intro, rows = self.tour_page(side)
        c.delete("all")
        c.config(width=W, height=H)
        poly = rr_flat(0, 0, W, H, S(14))
        self.solid(c, poly, PANEL2, True, self.tour_back)
        c.create_text(pad, pad, text=title, anchor="nw", fill=TEXT, font=self.f_rowb)
        ry, rh = top, body / len(rows)
        if intro:
            c.create_text(pad, top, text=intro, anchor="nw", fill=DIM, font=self.f_row, width=W - 2 * pad)
            ry, rh = top + 2 * lh + S(8), S(20)
        light, by = bool(self.prefs.get("light")), H - pad - foot / 2
        go = "Got it" if step == 2 else "Next"
        bx = W - pad - self.f_rowb.measure(go) - S(28)

        def shapes():
            if intro:
                for i, (kind, _) in enumerate(rows):
                    r, cy = S(4), ry + (i + 0.5) * rh
                    self.c.create_oval(pad + S(5) - r, cy - r, pad + S(5) + r, cy + r, width=0,
                                       fill=DOTS[DOT_RANK[kind]][2 if light else 1])
            for i in range(3):                      # which card this is
                cx, r = W / 2 + (i - 1) * S(12), S(3)
                self.c.create_oval(cx - r, by - r, cx + r, by + r, fill=ACCENT if i == step else EDGE, width=0)
            self.c.create_polygon(rr_flat(bx, by - foot / 2, W - pad, by + foot / 2, S(9)), fill=ACCENT, outline="", width=0)
        self.smooth(shapes, canvas=c)
        self._tour_img = self._held[-1] if self._held else None     # outlives the pill's own redraws
        for i, (name, text) in enumerate(rows):
            cy = ry + (i + 0.5) * rh
            if not intro:
                c.create_text(pad, cy, text=name, anchor="w", fill=ACCENT, font=self.f_rowb)
            c.create_text(pad + (S(20) if intro else S(80)), cy, text=text, anchor="w", fill=TEXT, font=self.f_row)
        c.create_text((bx + W - pad) / 2, by, text=go, fill=PANEL, font=self.f_rowb)
        self.tour_hits = [(bx, by - foot / 2, W - pad, by + foot / 2, self.tour_next)]
        if step < 2:
            c.create_text(pad, by, text="Skip", anchor="w", fill=DIM, font=self.f_row)
            self.tour_hits.append((0, by - foot / 2, pad + self.f_row.measure("Skip") + S(10), H, self.end_tour))
        self._show_card(t, h, self.tour_back, W, H, x, y, poly)
        self.tour_key = key

    def _toast_xy(self, W, H, prov):
        # Side dock: to the LEFT of the dock, centred on that agent's slot (else the dock's centre).
        # Notch / floating: centred just below the capsule, or just above it if the open list
        # leaves no room below. Always clamped to this monitor's work area.
        gap = self.S(6)
        l, top, r, b = self.area()
        rx, ry = self.root.winfo_rootx(), self.root.winfo_rooty()
        if self.prefs.get("dock") == "right":
            rect = None if self.expanded else next(((y0, y1) for y0, y1, p in self.slot_rects if p == prov), None)
            cy = ry + ((rect[0] + rect[1]) / 2 if rect else self.cur_total_h / 2)
            x, y = rx - W - gap, cy - H / 2
        else:
            fx = self.fx
            x = rx + (fx["bx0"] + fx["bx1"]) / 2 - W / 2
            y = ry + fx["byBot"] + gap
            if y + H > b:
                y = ry + fx["byTop"] - gap - H
        return int(max(l, min(x, r - W))), int(max(top, min(y, b - H)))

    # -- approvals: how long one has waited, jump to its window, notify when it waits too long
    @staticmethod
    def wait_since(s):
        return s.get("waitSince") or s.get("ts") or 0

    def jump(self, s):
        try:
            h = find_window(s)
        except Exception:
            h = None
        if h and focus_window(h):
            if self.expanded:
                self.set_expand(False, pin=False)
            return
        try:
            winsound.MessageBeep(0x40)       # MB_ICONASTERISK
        except RuntimeError:
            pass
        why = "Can't find its window" if s.get("chain") else "Window not known yet: it is recorded at session start"
        self.note = (why, time.monotonic() + 4)
        self.root.after(4100, self._draw_foot_hover)
        self._draw_foot_hover()

    def on_notify_click(self, payload):
        # An "update available" popup carries ("update", download_page); anything else is a session id.
        if isinstance(payload, tuple) and len(payload) == 2 and payload[0] == "update":
            import webbrowser
            webbrowser.open(payload[1])
            return
        s = next((x for x in self.snap["visible"] if x.get("sessionId") == payload), None)
        if s:
            self.jump(s)

    # -- opt-in update check: ask GitHub (on a worker thread, at most daily) whether a newer
    #    release exists, and surface it once per version as a tray popup + footer note.
    def maybe_update(self):
        if not self.pref("updates"):
            return
        now = time.monotonic()
        if not self._update_thread_running and (not self._update_worker_ran or now - self._update_checked > 86400):
            self._update_worker_ran = True
            self._update_checked = now
            self._update_thread_running = True
            threading.Thread(target=self._update_worker, daemon=True).start()
        info = self._update_info
        if info and self.prefs.get("update_seen") != info[0]:
            self.prefs["update_seen"] = info[0]     # tell them once per new version, not every tick
            save_prefs(self.prefs)
            self.note = (f"Watchwick {info[0]} is available — click the popup to download", time.monotonic() + 30)
            if self.notifier.hwnd:
                self.notifier.show("Watchwick update available",
                                   f"Version {info[0]} is out. Click to download.", ("update", info[1]), sound=False)

    def _update_worker(self):
        try:
            self._update_info = latest_release()
        except Exception:
            self._update_info = None
        finally:
            self._update_thread_running = False

    def needs_you(self, s):
        # what a notification is about: "approval" after NOTIFY_AFTER seconds, "stuck", or None
        if s.get("state") == "permission":
            return "approval" if self.snap["t"] - self.wait_since(s) >= NOTIFY_AFTER else None
        return "stuck" if s.get("stuck") and s.get("state") in BUSY else None

    def check_waits(self):
        # A notification when an approval has waited NOTIFY_AFTER seconds, or a session looks stuck,
        # and you are not already looking at that agent's window. Once per prompt / per stuck spell;
        # several due at once share one.
        live = {(s.get("sessionId"), "stuck" if s.get("stuck") and s.get("state") in BUSY else "approval")
                for s in self.snap["visible"]
                if s.get("state") == "permission" or (s.get("stuck") and s.get("state") in BUSY)}
        if self.notifier.added and not live:
            self.notifier.remove()           # nothing needs you any more: no tray icon left behind
        if not self.pref("notify") or self.prefs.get("dnd") or self.force_hidden or not self.notifier.hwnd:
            return
        t, now = self.snap["t"], time.monotonic()
        self.notified &= live
        due = [(s, why) for s in self.snap["visible"] for why in (self.needs_you(s),)
               if why and (s.get("sessionId"), why) not in self.notified]
        if not due or now - self.wait_check_t < 2:
            return
        self.wait_check_t = now
        out = []
        for s, why in due:
            try:
                h = find_window(s)
            except Exception:
                h = None
            if h and is_foreground(h):
                continue                     # you're looking at it; ask again if you look away
            self.notified.add((s.get("sessionId"), why))
            out.append((s, why))
        if not out:
            return
        first, why = out[0]
        if len(out) == 1:
            title = f"{agent(first)} " + ("needs approval" if why == "approval" else "looks stuck")
        else:
            title = f"{len(out)} agents need you"
        text = "\n".join(f"{clip(s.get('project') or 'session', 40)}  ·  " +
                         (f"waiting {fmt_dur(t - self.wait_since(s))}" if w == "approval" else clip(s["stuck"], 40))
                         for s, w in out[:3])
        self.notifier.show(title, text + "\nClick to open it.", first.get("sessionId"), sound=self.pref("sound"))

    def jump_to_needed(self):
        # Ctrl+Alt+J: the approval that has waited longest, else a session that looks stuck, else a
        # recent failure, else the busiest session. Nothing live: a short beep.
        vis = self.snap["visible"]
        waiting = sorted((s for s in vis if s.get("state") == "permission"), key=self.wait_since)
        pick = (waiting[:1] or [s for s in vis if s.get("stuck") and s.get("state") in BUSY][:1]
                or [s for s in vis if s.get("state") in FAIL][:1] or [s for s in vis if s.get("sessionId")][:1])
        if pick:
            self.jump(pick[0])
        else:
            try:
                winsound.MessageBeep(0x40)
            except RuntimeError:
                pass

    def waits(self):
        if time.monotonic() - self._waits[0] > 5:
            self._waits = (time.monotonic(), waits_today())
        return self._waits[1]

    def foot_idle_text(self):
        if self.note and time.monotonic() < self.note[1]:
            return self.note[0], AMBER
        ms, n = self.waits()
        if n:
            return f"Agents waited {fmt_dur(ms // 1000) or 'under 1s'} today", FAINT
        return "Click a session to open it", FAINT

    # -- the app: tray menu, dashboard server, phone view, alerts, start with Windows
    def start_server(self, restart=False):
        # Our own dashboard server, with --phone when the phone view is on. A dashboard that
        # someone started by hand on the same port is used as it is.
        if self.server and self.server.poll() is None:
            if not restart:
                return True
            self.server.terminate()
            try:
                self.server.wait(3)
            except Exception:
                pass
            self.server = None
        elif port_open(DASHBOARD_PORT):
            return True
        args = [str(DASHBOARD_PORT)] + (["--phone"] if self.prefs.get("phone") else [])
        self.server = spawn_node("server/serve.js", *args)
        if not self.server:
            self.flash("Watchwick needs Node.js for the dashboard")
            return False
        for _ in range(25):                          # up to 2.5 s for it to listen
            if port_open(DASHBOARD_PORT) or self.server.poll() is not None:
                break
            time.sleep(0.1)
        if self.server.poll() is not None:
            self.server = None
            self.flash(f"The dashboard could not start on port {DASHBOARD_PORT}")
            return False
        return True

    def open_dashboard(self, fragment=""):
        import webbrowser
        if self.start_server():
            webbrowser.open(f"http://127.0.0.1:{DASHBOARD_PORT}/{fragment}")

    def toggle_phone(self):
        self.prefs["phone"] = not self.prefs.get("phone")
        save_prefs(self.prefs)
        mine = self.server and self.server.poll() is None
        if self.prefs["phone"] or mine:
            if not mine and port_open(DASHBOARD_PORT):
                self.flash("Close the other dashboard first: it is using port 7878")
                return
            self.start_server(restart=True)
        if self.prefs["phone"]:
            self.open_dashboard("#pair")

    def light_running(self):
        return bool(self.light and self.light.poll() is None)

    def toggle_light(self):
        if self.light_running():
            self.light.terminate()
            self.light = None
        else:
            self.light = start_light()

    def toggle_autostart(self):
        try:
            autostart_set(not autostart_get())
        except OSError:
            self.flash("Couldn't change Start with Windows")
        self.autostart = autostart_get()
        if self.settings:
            self.render()

    def flash(self, text, sec=6):
        # A problem from the tray menu: a notification (the widget may be collapsed or hidden),
        # and the footer note for when it is open.
        self.note = (text, time.monotonic() + sec)
        if isinstance(self.notifier, Tray):
            self.notifier.show("Watchwick", text, None, sound=False)
        self.render()

    def tray_menu(self):
        has_node = bool(node_exe())
        alerts = os.path.isfile(os.path.join(ROOT, "light.json"))
        items = [
            ("Open dashboard", self.open_dashboard, False, has_node),
            ("Pair a phone…", lambda: self.open_dashboard("#pair"), False, has_node and bool(self.prefs.get("phone"))),
            None,
            ("Show widget\tCtrl+Alt+P", self.toggle_event.set, not self.force_hidden, True),
            ("Jump to who needs you\tCtrl+Alt+J", self.jump_event.set, False, True),
            ("Phone view on home Wi-Fi", self.toggle_phone, bool(self.prefs.get("phone")), has_node),
        ]
        if alerts:
            items.append(("Phone alerts and light", self.toggle_light, self.light_running(), has_node))
        items += [
            ("Start with Windows", self.toggle_autostart, autostart_get(), True),
            None,
            ("Quit Watchwick", self.root.destroy, False, True),
        ]
        if not has_node:
            items.insert(0, ("Install Node.js for the dashboard and phone", lambda: None, False, False))
        self.notifier.popup(items)

    def collapse(self):
        self.leave_job = None
        if self.expanded and not self.pinned:
            self.set_expand(False, pin=False)


if __name__ == "__main__":
    single_instance()
    dpi_aware()
    pill = Pill()
    try:
        pill.root.mainloop()
    finally:
        pill.monitor.close()
