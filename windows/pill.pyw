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
import os, sys, json, time, glob, math, random, ctypes, threading
from ctypes import wintypes
import winsound
import tkinter as tk
import tkinter.font as tkfont

ROOT = os.environ.get("PULSE_DIR", os.path.join(os.path.expanduser("~"), ".claude", "pulse"))
SESSIONS_DIR = os.path.join(ROOT, "sessions.d")
PREFS_FILE = os.path.join(ROOT, "pill.json")

# ---- palette -----------------------------------------------------------------
def theme(light):
    global ACCENT, AMBER, OK, RED, PANEL, PANEL2, LINE, TEXT, DIM, FAINT
    if light:
        ACCENT, AMBER, OK, RED = "#08785c", "#985806", "#2c63b4", "#c0392b"
        PANEL, PANEL2, LINE = "#ffffff", "#edf1f4", "#c9d4df"
        TEXT, DIM, FAINT = "#172129", "#405267", "#536377"
    else:
        ACCENT, AMBER, OK, RED = "#6fe8c3", "#ffc77e", "#83b8ff", "#ff8f8f"
        PANEL, PANEL2, LINE = "#0e0f12", "#1b1d22", "#2a2d34"   # near-black notch panel
        TEXT, DIM, FAINT = "#f4f6fa", "#aab3c2", "#727a8a"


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
    global ACCENT, OK, RED, AMBER, PANEL, PANEL2, LINE, TEXT, DIM, FAINT
    if light:
        ACCENT, OK, RED, AMBER = "#0b7a4f", "#0b7a4f", "#c0392b", "#b06a06"
        PANEL, PANEL2, LINE = "#f3faf4", "#e4f0e7", "#c4dccb"
        TEXT, DIM, FAINT = "#14251b", "#3c5a47", "#577567"
    else:
        ACCENT, OK, RED, AMBER = "#5de89b", "#5de89b", "#ff7a7a", "#ffc77e"
        PANEL, PANEL2, LINE = "#101d16", "#172b20", "#2a4133"
        TEXT, DIM, FAINT = "#eef7f0", "#bcd6c6", "#8caa99"


def agent(s):
    return {"claude": "Claude Code", "codex": "Codex", "gemini": "Gemini CLI"}.get(s.get("provider"), "Claude Code")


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
PRIORITY = {"permission": 3, "error": 1, "failed": 1, "tool": 2, "thinking": 2, "waiting": 1, "idle": 0, "done": 0}
BUSY = ("tool", "thinking")
FAIL = ("error", "failed")
ATTENTION = BUSY + ("permission",) + FAIL


def pri(s):
    return PRIORITY.get(s.get("state"), 0)


def now():
    return int(time.time())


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
            s.setdefault("sessionId", os.path.basename(f))
            out.append(s)
        except (OSError, ValueError):
            pass
    return out


def effective(s, t):
    st = s.get("state")
    if st in ("thinking", "tool", "permission"):
        limit = PERMISSION_STALE_SEC if st == "permission" else STALE_SEC
        if t - s.get("ts", 0) > limit:
            s = dict(s, state="idle", label="", startedAt=0)
    return s


def snapshot():
    t = now()
    by_sid = {}
    for raw in load():
        eff = effective(raw, t)
        key = eff.get("sessionId") or id(eff)
        cur = by_sid.get(key)
        if cur is None or pri(eff) > pri(cur) or (pri(eff) == pri(cur) and eff.get("ts", 0) > cur.get("ts", 0)):
            by_sid[key] = eff
    alls = sorted(by_sid.values(), key=lambda s: (pri(s), s.get("ts", 0)), reverse=True)
    active = sum(1 for s in alls if pri(s) >= 2)

    def resting(s):
        return s.get("state") not in ("permission", "thinking", "tool")

    shown = [s for s in alls if not (s.get("entrypoint") == "claude-desktop" and not s.get("started") and resting(s))]
    visible = [s for s in shown if not (resting(s) and t - s.get("ts", 0) > HIDE_IDLE_AFTER_SEC)]
    if not visible and shown:
        visible = [max(shown, key=lambda s: s.get("ts", 0))]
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
MONITOR_DEFAULTTONEAREST = 2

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


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(MONITORINFO)]


def single_instance():
    kernel32.CreateMutexW(None, False, "Local\\WatchwickPill")
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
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
    r = wintypes.RECT()
    user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0)  # SPI_GETWORKAREA
    return r.left, r.top, r.right, r.bottom


# ---- drawing helpers ------------------------------------------------------------
def rrect(c, x0, y0, x1, y1, r, fill):
    r = max(0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
    c.create_rectangle(x0 + r, y0, x1 - r, y1, fill=fill, width=0)
    c.create_rectangle(x0, y0 + r, x1, y1 - r, fill=fill, width=0)
    for ox, oy in ((x0, y0), (x1 - 2 * r, y0), (x0, y1 - 2 * r), (x1 - 2 * r, y1 - 2 * r)):
        c.create_oval(ox, oy, ox + 2 * r, oy + 2 * r, fill=fill, width=0)


def framed(c, x0, y0, x1, y1, r, fill, border, bw):
    rrect(c, x0, y0, x1, y1, r, border)
    rrect(c, x0 + bw, y0 + bw, x1 - bw, y1 - bw, r - bw, fill)


def fit(text, font, maxw):
    if font.measure(text) <= maxw:
        return text
    while text and font.measure(text + "…") > maxw:
        text = text[:-1]
    return text + "…"


def rbottom(c, x0, y0, x1, y1, r, fill):
    # rectangle with SQUARE top corners and ROUNDED bottom corners (the hanging-notch body)
    r = max(0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
    c.create_rectangle(x0, y0, x1, y1 - r, fill=fill, width=0)
    c.create_rectangle(x0 + r, y1 - r, x1 - r, y1, fill=fill, width=0)
    c.create_oval(x0, y1 - 2 * r, x0 + 2 * r, y1, fill=fill, width=0)
    c.create_oval(x1 - 2 * r, y1 - 2 * r, x1, y1, fill=fill, width=0)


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


# ---- the pill --------------------------------------------------------------------
class Pill:
    def __init__(self):
        r = self.root = tk.Tk()
        r.title("Watchwick")
        r.overrideredirect(True)
        r.configure(bg=KEY)
        r.attributes("-topmost", True)
        r.attributes("-transparentcolor", KEY)
        self.k = r.winfo_fpixels("1i") / 96.0
        r.tk.call("tk", "scaling", r.winfo_fpixels("1i") / 72.0)   # render text at true DPI (crisp)

        self.c = tk.Canvas(r, bg=KEY, highlightthickness=0, bd=0)
        self.c.pack(fill="both", expand=True)
        self.f_label = tkfont.Font(family="Segoe UI Semibold", size=10)
        self.f_big = tkfont.Font(family="Segoe UI Semibold", size=12)   # bold state word in the notch
        self.f_meta = tkfont.Font(family="Segoe UI", size=9)
        self.f_row = tkfont.Font(family="Segoe UI", size=9)
        self.f_rowb = tkfont.Font(family="Segoe UI Semibold", size=9)

        self.prefs = load_prefs()
        if "festive" not in self.prefs:      # auto-on through December; a saved value always wins
            self.prefs["festive"] = time.localtime().tm_mon == 12
        self.apply_theme()
        self.offset = 0
        if "cx" not in self.prefs or "top" not in self.prefs:
            self.reset_position(save=False)
        self.expanded = False          # logical target (list requested)
        self.exp = 0.0                 # eased 0..1 animation progress
        self.pinned = False            # click-pinned open vs hover-peek
        self.snap = snapshot()
        self.last_load = time.time()
        self.geom = None
        self.hits = []
        self.hidden = False            # currently withdrawn (any reason)
        self.force_hidden = False      # hotkey-toggled hide
        self.press = None
        self.dragged = False
        self.leave_job = None
        self.hover_job = None
        self.anim_running = False
        self.pill_w = self.S(340)      # fixed, constant collapsed width (never resizes)
        self.cur_total_h = self.S(40)
        self.pop = {}                  # sessionId -> monotonic time it completed
        self.prev_states = {}
        self.flakes = []               # festive snow particles
        self.fx = None                 # geometry snapshot the festive layer draws from
        self._eq = None                # activity-equalizer params (x_right, cy, state)
        self._mascots = []             # Clawd instances to redraw each frame (blink / glance)
        self._overlay = []             # text drawn on TOP of the festive layer (so lights sit behind it)
        self._ground_level = 0.0       # 0..1, settled snow building along the bottom edge
        self._snow_t = time.monotonic()
        self.drift = None              # settled-snow ridge heights along the pill crown
        self._drift_w = None
        self._drift_level = 0.0        # 0..1, eases up so the drift "builds"
        self.bursts = []               # New Year's Eve confetti bursts
        self._burst_t = time.monotonic()
        self.toggle_event = threading.Event()

        c = self.c
        c.bind("<ButtonPress-1>", self.on_press)
        c.bind("<B1-Motion>", self.on_motion)
        c.bind("<ButtonRelease-1>", self.on_release)
        c.bind("<ButtonRelease-3>", lambda e: self.click_toggle())
        c.bind("<MouseWheel>", self.scroll)
        c.bind("<Enter>", self.on_enter)
        c.bind("<Leave>", self.on_leave)

        self.render()
        r.update_idletasks()
        self.apply_style()
        threading.Thread(target=self._hotkey_loop, daemon=True).start()
        r.after(60, self.tick)
        r.after(2000, self.keep_top)

    # -- sizes in physical pixels
    def S(self, v):
        return int(round(v * self.k))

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
        self.root.after(2000, self.keep_top)

    def apply_theme(self):
        light = self.prefs.get("light", False)
        theme(light)
        if self.prefs.get("festive"):
            festive_palette(light)

    def reset_position(self, save=True):
        l, t, rr, b = work_area()
        self.prefs["cx"] = (l + rr) // 2      # centered
        self.prefs["top"] = t                 # docked to the top edge (the notch)
        if save:
            save_prefs(self.prefs)

    # -- global hotkey (Ctrl+Alt+P) runs on its own thread with a message loop
    def _hotkey_loop(self):
        if not user32.RegisterHotKey(None, 1, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_P):
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                self.toggle_event.set()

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
            wr = wintypes.RECT()
            if not user32.GetWindowRect(fg, ctypes.byref(wr)):
                return False
            mon = user32.MonitorFromWindow(fg, MONITOR_DEFAULTTONEAREST)
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            if not user32.GetMonitorInfoW(mon, ctypes.byref(mi)):
                return False
            m = mi.rcMonitor
            return wr.left <= m.left and wr.top <= m.top and wr.right >= m.right and wr.bottom >= m.bottom
        except Exception:
            return False

    def pop_progress(self, sid):
        pt = self.pop.get(sid)
        if not pt:
            return 0.0
        e = time.monotonic() - pt
        if e >= 0.6:
            return 0.0
        return 1.0 - e / 0.6

    # -- what to say: a dim detail line (top) and a bold state word (bottom)
    def describe(self):
        sn = self.snap
        b, t = sn["best"], sn["t"]
        st = b.get("state", "idle")
        has = bool(b.get("sessionId"))
        is_claude = has and b.get("provider", "claude") == "claude"
        proj = clip(b.get("project", ""), 24)
        if st == "permission":
            word, color, parts = "Needs approval", AMBER, [proj]
        elif st in FAIL:
            word, color, parts = "Failed", RED, [proj, clip(b.get("label", ""), 30)]
        elif st in BUSY:
            word = "Thinking…" if st == "thinking" else "Working"
            color = TEXT
            lab = "" if self.prefs.get("privacy") else clip(b.get("label", ""), 40)
            parts = [lab, proj, fmt_dur(t - b["startedAt"]) if b.get("startedAt") else ""]
        elif st == "done":
            word, color, parts = "Done", OK, [proj, fmt_dur((b.get("turnMs") or 0) / 1000)]
        else:
            word, color, parts = ("Idle" if sn["count"] else "No sessions"), DIM, []
        if has and not is_claude:           # non-Claude agents keep a text name (Claude gets Clawd)
            parts = [agent(b)] + parts
        return st, word, color, "  ·  ".join(p for p in parts if p), is_claude

    def glyph(self, cx, cy, st, r, pop=0.0, ring=None):
        c, S = self.c, self.S
        w = max(2, S(2.4))
        if ring:
            c.create_oval(cx - r - S(3), cy - r - S(3), cx + r + S(3), cy + r + S(3),
                          tags="motion", outline=ring, width=max(1, S(1.4)))
        if st in BUSY:
            c.create_oval(cx - r, cy - r, cx + r, cy + r, tags="motion", outline=PANEL2 if r > S(5) else LINE, width=w)
            c.create_arc(cx - r, cy - r, cx + r, cy + r, start=-(time.monotonic() * 255) % 360, extent=110,
                         style="arc", tags="motion", outline=ACCENT, width=w)
        elif st == "permission":
            p = 0.72 + 0.28 * (0.5 + 0.5 * math.sin(time.monotonic() * 3.2))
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

    def draw_claude(self, cx, cy, r, st="idle", festive=False, glow=False):
        # "Clawd" — the pixel mascot: clay block body, two tall eyes, little legs and stubby arms.
        # Reacts to state: blinks on a timer, glances toward the alert when approval is pending, and
        # wears a tiny santa hat in festive mode. Tagged "motion" so it rides the per-frame redraw.
        c, S = self.c, self.S
        clay, eye = "#c0714e", "#141414"
        cyc = cy - r * 0.18                                 # lift so the legs don't drag the mass down
        bw, bh = r * 1.2, r * 0.82
        t = max(1.0, r * 0.3)                               # limb thickness
        tn = time.monotonic()
        if glow:                                            # warm halo behind the focal mascot
            pulse = 0.5 + 0.5 * math.sin(tn * 2.4)
            for gi, gf in ((1.7, 0.10), (1.35, 0.17), (1.05, 0.25)):
                gr = r * gi * (0.92 + 0.12 * pulse)
                c.create_oval(cx - gr, cy - gr, cx + gr, cy + gr,
                              fill=lerp_color(PANEL, "#ff9a5a", gf), width=0, tags="motion")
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
        if festive:                                         # tiny santa hat
            by = cyc - bh
            tipx, tipy = cx + bw * 0.5, by - r * 0.95
            c.create_polygon(cx - bw * 0.4, by, cx + bw * 0.4, by, tipx, tipy,
                             fill=BERRY, width=0, smooth=1, tags="motion")
            c.create_rectangle(cx - bw * 0.46, by - t * 0.3, cx + bw * 0.46, by + t * 0.7,
                               fill="#ffffff", width=0, tags="motion")
            pr = t * 0.8
            c.create_oval(tipx - pr, tipy - pr, tipx + pr, tipy + pr, fill="#ffffff", width=0, tags="motion")

    def _draw_eq(self, x_r, cy, st):
        # A tiny activity equalizer, right-anchored at x_r, that fills the pill's blank tail and
        # reflects state: dancing bars while busy, an amber pulse on approval, a flat red on
        # failure, a little rising staircase when done, dim flat bars when idle. Tagged "motion".
        c, S = self.c, self.S
        bars, bw, gap, maxh = 4, max(2, S(2.6)), S(2.4), S(14)
        left = x_r - (bars * bw + (bars - 1) * gap)
        t = time.monotonic()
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
        for _ in range(22):
            self.flakes.append({
                "x": random.random(),                       # horizontal position, 0..1 of W
                "y": random.random() * H,                   # vertical, pixels
                "vy": self.S(random.uniform(13, 34)),       # fall speed, px/s
                "r": max(1, self.S(random.choice((1, 1, 1.5, 2)))),
                "amp": self.S(random.uniform(3, 9)),        # sideways sway
                "w": random.uniform(0.6, 1.6),              # sway speed
                "ph": random.uniform(0, 6.28),              # sway phase
                "col": random.choice((SNOWC, SNOWC, FLURRY)),
                "conf": random.choice(BULBS),               # colour used on New Year's Eve
            })
        self._snow_wh = (W, H)
        self.drift = None                                   # re-grow the ridge for the new size
        self._drift_level = 0.0

    def _draw_overlay(self):
        # text drawn last, over the festive back-layer, so the lights sit behind it
        c = self.c
        for x, y, text, fill, font, anchor in self._overlay:
            c.create_text(x, y, text=text, fill=fill, font=font, anchor=anchor, tags="motion")

    def _festive_back(self):
        if self.fx:
            self._draw_lights(self.fx, time.monotonic())

    def _festive_front(self):
        fx = self.fx
        if not fx:
            return
        c, S = self.c, self.S
        bx0, bx1, byTop, byBot = fx["bx0"], fx["bx1"], fx["byTop"], fx["byBot"]
        cw, ch = bx1 - bx0, byBot - byTop                    # snow lives INSIDE the capsule only
        tnow = time.monotonic()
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
        self._draw_snowdrift(fx, tnow)                       # snow banked along the capsule's bottom
        self._draw_snowman(fx)
        trailc = lerp_color(PANEL, SNOWC, 0.30)              # soft streak each flake leaves behind
        for fl in self.flakes:                               # falling layer, drawn in front
            px = min(max(bx0 + fl["x"] * cw + math.sin(tnow * fl["w"] + fl["ph"]) * fl["amp"],
                         bx0 + fl["r"]), bx1 - fl["r"])
            py = byTop + fl["y"]
            if nye:                                          # confetti: tumbling colour chips
                spin = abs(math.sin(tnow * fl["w"] * 3 + fl["ph"]))
                hw, hh = fl["r"] * (0.4 + spin), fl["r"] * 1.3
                c.create_rectangle(px - hw, py - hh, px + hw, py + hh,
                                   fill=fl["conf"], width=0, tags="motion")
            else:
                r = fl["r"]
                tlen = max(S(4), fl["vy"] * 0.05)            # longer streak for faster flakes
                c.create_line(px, py - tlen, px, py, fill=trailc, width=max(1, r * 0.6), tags="motion")
                c.create_oval(px - r, py - r, px + r, py + r, fill=fl["col"], width=0, tags="motion")
        if nye:
            self._draw_bursts(fx, tnow)

    def _draw_bursts(self, fx, t):
        c, S = self.c, self.S
        W = fx["bx0"] + (fx["bx1"] - fx["bx0"])              # within the capsule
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
        c, S = self.c, self.S
        x0, x1 = fx["bx0"] + S(12), fx["bx1"] - S(12)
        if x1 - x0 < S(20):
            return
        y = fx["byTop"] + S(6)
        n = max(5, int((x1 - x0) / S(28)))
        pts = [(x0 + (i / n) * (x1 - x0), y + math.sin((i / n) * math.pi) * S(4)) for i in range(n + 1)]
        for i in range(n):
            c.create_line(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1],
                          fill=WIRE, width=max(1, S(1)), tags="motion")
        r = max(2, S(2.4))
        for i, (lx, ly) in enumerate(pts):
            col = BULBS[i % len(BULBS)]
            tw = 0.5 + 0.5 * math.sin(t * 1.8 - i * 0.8)            # chase: a wave rippling left→right
            lit = lerp_color("#2a3630", col, 0.35 + 0.65 * tw)
            bcy = ly + S(3)
            if tw > 0.62:                                          # soft glow when bright
                gr = r + S(2)
                c.create_oval(lx - gr, bcy - gr, lx + gr, bcy + gr,
                              fill=lerp_color(PANEL, col, 0.22), width=0, tags="motion")
            c.create_oval(lx - r, bcy - r, lx + r, bcy + r, fill=lit, width=0, tags="motion")

    def _draw_snowdrift(self, fx, t):
        # snow banked along the bottom of the capsule, with an uneven crest, clipped to its
        # rounded bottom corners so it never pokes outside the shape. Collapsed view only.
        if fx["expanded"]:
            return
        c, S = self.c, self.S
        bx0, bx1, byBot, rb = fx["bx0"], fx["bx1"], fx["byBot"], fx["rb"]
        Wd = bx1 - bx0
        if Wd < S(34):
            return

        def span(y):                                    # interior left/right x of the capsule at height y
            if y <= byBot - rb:
                return bx0, bx1
            dy = y - (byBot - rb)
            o = math.sqrt(max(0.0, rb * rb - dy * dy))
            return bx0 + rb - o, bx1 - rb + o

        depth = S(6)
        base = byBot - depth
        n = max(14, int(Wd / S(10)))
        crest = []
        for i in range(n + 1):
            f = i / n
            x = bx0 + f * Wd
            bump = (math.sin(f * 3.3 + 0.5) * S(3.4)      # slow rolling dunes
                    + math.sin(f * 7.7 + 2.1) * S(1.8)
                    + math.sin(f * 17.0 - t * 0.3) * S(0.9))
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
        st, word, color, detail, is_claude = self.describe()
        best = self.snap["best"]
        festive = self.prefs.get("festive")
        l, top, right_wa, bottom = work_area()
        max_width = min(right_wa - l - S(8), S(640))

        docked = self.prefs["top"] <= top + S(16)      # flush at the screen's top edge → notch dropdown

        opening = ease > 0.001
        expanded = ease > 0.02

        CW, CH = S(300), S(52)                         # collapsed capsule size (compact)
        EW = min(max_width, S(560))
        row_h, head_h, foot_h = S(40), S(42), S(40)
        rows_all = self.snap["visible"]
        limit = max(1, (bottom - top - CH - head_h - foot_h - S(30)) // row_h)
        self.offset = max(0, min(self.offset, max(0, len(rows_all) - limit)))
        rows = rows_all[self.offset:self.offset + limit]
        EH = head_h + max(1, len(rows)) * row_h + foot_h + S(6)

        bodyW = EW if opening else CW
        bodyH = EH if opening else CH
        # big, smooth bottom radius when docked (notch look); gently rounded all over when floating
        rb = min(S(26), bodyH - S(8)) if docked else min(S(20), bodyH / 2 - S(2))
        side, below = S(7), S(7)                         # room for the soft shadow at the sides + bottom
        above = 0 if docked else S(7)                    # flush to the screen top when docked
        W = bodyW + 2 * side
        total_h = bodyH + above + below
        self.cur_total_h, self.cur_W = total_h, W

        x = int(self.prefs["cx"] - W / 2)
        y = int(self.prefs["top"])
        x = max(l, min(x, right_wa - W))
        y = max(top, min(y, bottom - total_h))
        geom = f"{W}x{total_h}+{x}+{y}"
        if geom != self.geom:
            self.root.geometry(geom)
            self.c.config(width=W, height=total_h)
            self.geom = geom

        bx0, byTop = side, above                         # body inset from the window (shadow lives in the gap)
        bx1, byBot = side + bodyW, above + bodyH

        # A permission in focus → bypass the layout cache so the amber glow keeps pulsing.
        pops = any(self.pop_progress(s.get("sessionId")) > 0 for s in self.snap["visible"]) or st == "permission"
        layout = (geom, st, word, detail, expanded, self.offset, repr(self.prefs), docked,
                  tuple(s.get("sessionId") for s in rows), self.snap["t"] if expanded else 0,
                  self.snap["count"], self.snap["active"])
        if not pops and not self.anim_running and layout == getattr(self, "layout", None):
            c.delete("motion")
            if festive:
                self._festive_back()          # lights behind everything
            for args in self.moving:
                self.glyph(*args)
            for m in self._mascots:
                self.draw_claude(*m)
            if self._eq:
                self._draw_eq(*self._eq)
            self._draw_overlay()              # text on top of the lights
            if festive:
                self._festive_front()         # snow / snowman in front
            return
        self.layout = None if (pops or self.anim_running) else layout
        self.moving, self._mascots, self._eq, self._overlay = [], [], None, []
        c.delete("all")
        self.hits = []
        self.fx = {"W": W, "H": total_h, "bx0": bx0, "bx1": bx1, "byTop": byTop,
                   "byBot": byBot, "foot": foot_h, "expanded": expanded,
                   "docked": docked, "rb": rb}

        # the body shape: square-top / round-bottom notch when docked, fully-rounded card when floating
        def shape(x0, y0, x1, y1, r):
            return (rbottom_flat(x0, y0, x1, y1, r) if docked
                    else rr_flat(x0, y0, x1, y1, r))

        # soft, feathered shadow so the panel lifts off the desktop (two layers = smoother falloff)
        if st in ("permission",) + FAIL:
            halo = (lerp_color(PANEL, AMBER, 0.30 + 0.34 * (0.5 + 0.5 * math.sin(time.monotonic() * 3.2)))
                    if st == "permission" else lerp_color(PANEL, RED, 0.42))
            for sp in (S(6), S(3)):
                c.create_polygon(shape(bx0 - sp, byTop - (0 if docked else sp), bx1 + sp, byBot + sp, rb + sp),
                                 fill=halo, outline="", width=0, smooth=True)
        else:
            sh = lerp_color(PANEL, "#000000", 0.5)
            for sp in (S(6), S(3)):
                c.create_polygon(shape(bx0 - sp, byTop - (0 if docked else sp) + S(1), bx1 + sp, byBot + sp + S(2), rb + sp),
                                 fill=sh, outline="", width=0, smooth=True)

        # the panel body: one smooth polygon, with only a whisper of an edge (no heavy border)
        edge = AMBER if st == "permission" else (RED if st in FAIL else lerp_color(PANEL, "#ffffff", 0.10))
        ew = max(1, S(1)) if st in ("permission",) + FAIL else max(1, S(1))
        c.create_polygon(shape(bx0, byTop, bx1, byBot, rb),
                         fill=PANEL, outline=edge, width=ew, smooth=True)

        if festive:
            self._festive_back()              # lights behind everything
        if expanded:
            self._draw_expanded(bx0, bx1, byTop, byBot, head_h, foot_h, row_h, rows)
        else:
            self._draw_collapsed(bx0, bx1, byTop, byBot, st, word, color, detail, is_claude, best, festive)
        self._draw_overlay()                  # text on top of the lights
        if festive:
            self._festive_front()             # snow / snowman in front

    def _draw_collapsed(self, bx0, bx1, byTop, byBot, st, word, color, detail, is_claude, best, festive):
        # Clean, Dynamic-Island layout: focal icon (left) · two text lines (middle) · indicator (right)
        S = self.S
        cy = (byTop + byBot) / 2
        icx = bx0 + S(23)
        if is_claude:
            self._mascots.append((icx, cy, S(9), st, festive, True))
            self.draw_claude(*self._mascots[-1])
        else:
            self.moving.append((icx, cy, st, S(9), self.pop_progress(best.get("sessionId")), None))
            self.glyph(*self.moving[-1])
        # right-side indicator: a dot per attention session (several), else the activity equalizer
        attn = [s for s in self.snap["visible"] if s.get("state") in ATTENTION][:4]
        right = bx1 - (S(34) if festive else S(16))   # leave the corner for the snowman when festive
        if len(attn) > 1:
            dd, gp = S(9), S(6)
            tot = len(attn) * dd + (len(attn) - 1) * gp
            dx = right - tot + dd / 2
            for s in attn:
                self.moving.append((dx, cy, s.get("state"), dd / 2 - max(1, S(1.5)),
                                    self.pop_progress(s.get("sessionId")), prov_color(s)))
                self.glyph(*self.moving[-1])
                dx += dd + gp
            text_right = right - tot - S(12)
            self._eq = None
        else:
            self._eq = (right, cy, st)
            self._draw_eq(*self._eq)
            text_right = right - S(42)
        # two text lines between the icon and the indicator (overlay → above the lights)
        tx = bx0 + S(42)
        maxw = max(S(30), text_right - tx)
        self._overlay.append((tx, cy - S(8), fit(word, self.f_big, maxw), color, self.f_big, "w"))
        if detail:
            self._overlay.append((tx, cy + S(9), fit(detail, self.f_meta, maxw), DIM, self.f_meta, "w"))

    def _draw_expanded(self, bx0, bx1, byTop, byBot, head_h, foot_h, row_h, rows):
        S, c = self.S, self.c
        sn = self.snap
        self._overlay.append((bx0 + S(16), byTop + head_h / 2, "Watchwick", ACCENT, self.f_rowb, "w"))
        self._overlay.append((bx1 - S(16), byTop + head_h / 2,
                              f"{sn['count']} session{'s' if sn['count'] != 1 else ''}  ·  {sn['active']} active",
                              FAINT, self.f_row, "e"))
        c.create_line(bx0 + S(12), byTop + head_h, bx1 - S(12), byTop + head_h, fill=PANEL2)
        y0 = byTop + head_h
        if not rows:
            c.create_text(bx0 + S(16), y0 + row_h / 2, text="No live sessions", anchor="w", fill=FAINT, font=self.f_row)
        for i, s in enumerate(rows):
            cy = y0 + i * row_h + row_h / 2
            if i:
                c.create_line(bx0 + S(12), y0 + i * row_h, bx1 - S(12), y0 + i * row_h, fill=PANEL2)
            sst = s.get("state", "idle")
            self.moving.append((bx0 + S(22), cy, sst, S(6), self.pop_progress(s.get("sessionId")), None))
            self.glyph(*self.moving[-1])
            if sst == "permission":
                rtext, rc = "needs approval", AMBER
            elif sst in FAIL:
                rtext, rc = "failed", RED
            elif sst in BUSY:
                d = fmt_dur(sn["t"] - s["startedAt"]) if s.get("startedAt") else ""
                rtext, rc = "  ·  ".join(xx for xx in ("Working" if self.prefs.get("privacy") else clip(s.get("label", ""), 24), d) if xx), ACCENT
            elif sst == "done":
                rtext, rc = "done" + (f"  ·  {fmt_dur((s.get('turnMs') or 0) / 1000)}" if s.get("turnMs") else ""), OK
            else:
                rtext, rc = "idle", FAINT
            if s.get("tokens"):
                tok = fmt_tok(s["tokens"]) + " tok"
                rtext = (rtext + "  ·  " + tok) if rtext else tok
            rwid = self.f_row.measure(rtext)
            c.create_text(bx1 - S(14), cy, text=rtext, anchor="e", fill=rc, font=self.f_row)
            avail = (bx1 - S(14)) - (bx0 + S(36)) - rwid - S(14)
            nx = bx0 + S(36)
            if s.get("provider", "claude") == "claude":     # Clawd instead of "Claude Code /"
                self._mascots.append((nx + S(11), cy, S(7), sst, self.prefs.get("festive"), False))
                self.draw_claude(*self._mascots[-1])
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
        fy = byBot - foot_h / 2 - S(2)
        c.create_line(bx0 + S(12), byBot - foot_h - S(2), bx1 - S(12), byBot - foot_h - S(2), fill=PANEL2)
        actions = [
            ("Auto-hide " + ("on" if self.prefs.get("autohide") else "off"), lambda: self.option("autohide")),
            ("DND " + ("on" if self.prefs.get("dnd") else "off"), lambda: self.option("dnd")),
            ("Sound " + ("on" if self.prefs.get("sound") else "off"), lambda: self.option("sound")),
            ("Light" if not self.prefs.get("light") else "Dark", lambda: self.option("light")),
            ("Show tasks" if self.prefs.get("privacy") else "Hide tasks", lambda: self.option("privacy")),
            ("Festive on" if self.prefs.get("festive") else "Festive off", lambda: self.option("festive")),
            ("Reset", lambda: (self.reset_position(), self.render())),
            ("Quit", self.root.destroy),
        ]
        ax = bx0 + S(14)
        for text, cb in actions:
            tw = self.f_row.measure(text)
            c.create_text(ax, fy, text=text, anchor="w", fill=DIM, font=self.f_row)
            self.hits.append((ax - S(4), fy - S(11), ax + tw + S(4), fy + S(11), cb))
            ax += tw + S(19)

    # -- expansion animation
    def set_expand(self, want, pin=None):
        if pin is not None:
            self.pinned = pin
        self.expanded = want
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
        if not self.prefs.get("autohide") or self.expanded:
            return False
        b = self.snap["best"]
        st = b.get("state", "idle")
        return st == "idle" or (st == "done" and self.snap["t"] - b.get("ts", 0) > 30)

    def tick(self):
        changed = False
        if self.toggle_event.is_set():
            self.toggle_event.clear()
            self.force_hidden = not self.force_hidden
            # Summoning it back (hotkey) must escape DND, or DND would trap it hidden.
            if not self.force_hidden and self.prefs.get("dnd"):
                self.prefs["dnd"] = False
                save_prefs(self.prefs)

        if time.time() - self.last_load > 0.4:
            previous = {s.get("sessionId"): s.get("state") for s in self.snap["visible"]}
            self.snap = snapshot()
            for s in self.snap["visible"]:
                sid = s.get("sessionId")
                if s.get("state") == "done" and previous.get(sid) in ATTENTION:
                    self.pop[sid] = time.monotonic()
            if self.prefs.get("sound") and any(
                s.get("state") == "done" and previous.get(s.get("sessionId")) in ATTENTION
                for s in self.snap["visible"]
            ):
                if self.prefs.get("festive"):
                    play_jingle()                      # sleigh bells for the season
                else:
                    try:
                        winsound.PlaySound("SystemAsterisk", winsound.SND_ALIAS | winsound.SND_ASYNC)
                    except RuntimeError:
                        pass
            self.last_load = time.time()
            changed = True

        self.pop = {k: v for k, v in self.pop.items() if time.monotonic() - v < 0.6}

        hide = self.force_hidden or self.prefs.get("dnd") or self.fullscreen_active() or self.should_hide()
        if hide and not self.hidden:
            self.root.withdraw()
            self.hidden = True
        elif not hide and self.hidden:
            self.root.deiconify()
            self.root.update_idletasks()
            self.apply_style()
            self.hidden = False
            changed = True

        pops = any(self.pop_progress(s.get("sessionId")) > 0 for s in self.snap["visible"])
        animating = self.prefs.get("festive") or pops or self.anim_running or self.snap["best"].get("state") in ATTENTION or any(
            s.get("state") in ATTENTION for s in (self.snap["visible"] if self.exp > 0 else []))
        if not self.hidden and (changed or animating) and not self.anim_running:
            self.render()
        self.root.after(33 if animating and not self.hidden else 220, self.tick)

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

    def option(self, key):
        self.prefs[key] = not self.prefs.get(key)
        if key in ("light", "festive"):
            self.apply_theme()
        save_prefs(self.prefs)
        self.render()

    def on_press(self, e):
        self.press = (e.x_root, e.y_root, self.prefs["cx"], self.prefs["top"])
        self.dragged = False

    def on_motion(self, e):
        if not self.press:
            return
        dx, dy = e.x_root - self.press[0], e.y_root - self.press[1]
        if not self.dragged and abs(dx) + abs(dy) < self.S(4):
            return
        self.dragged = True
        self.prefs["cx"] = self.press[2] + dx
        self.prefs["top"] = self.press[3] + dy
        self.render()

    def snap_to_edges(self):
        l, t, r, b = work_area()
        margin, thr = self.S(10), self.S(40)
        half = getattr(self, "cur_W", self.S(320)) / 2
        cx = self.prefs["cx"]
        for target in (l + half + margin, (l + r) / 2, r - half - margin):
            if abs(cx - target) < thr:
                self.prefs["cx"] = int(target)
                break
        if self.prefs["top"] < t + thr:          # drop near the top edge → dock into the notch
            self.prefs["top"] = t
        else:
            self.prefs["top"] = max(t, min(self.prefs["top"], b - self.cur_total_h))

    def on_release(self, e):
        if self.dragged:
            self.snap_to_edges()
            save_prefs(self.prefs)
            self.press, self.dragged = None, False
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
        if self.leave_job:
            self.root.after_cancel(self.leave_job)
            self.leave_job = None

    def hover_peek(self):
        self.hover_job = None
        if not self.expanded and not self.hidden:
            self.set_expand(True, pin=False)

    def on_leave(self, _):
        if self.hover_job:
            self.root.after_cancel(self.hover_job)
            self.hover_job = None
        if self.expanded and not self.pinned and not self.press:
            self.leave_job = self.root.after(700, self.collapse)

    def collapse(self):
        self.leave_job = None
        if self.expanded and not self.pinned:
            self.set_expand(False, pin=False)


if __name__ == "__main__":
    single_instance()
    dpi_aware()
    Pill().root.mainloop()
