"""Local Codex rollout observer owned by the Windows pill. No Tk or subprocesses."""
from __future__ import annotations

import hashlib
import heapq
import json
import os
import re
import tempfile
import threading
import time
from collections import Counter
from datetime import datetime
from pathlib import Path


SOURCE = "watchwick-local-v2"
LEGACY = "watchwick-local-v1"
ID = re.compile(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,159}")
MAX_LINE = 512 * 1024
TAIL = 2 * 1024 * 1024
MAX_SESSIONS = 64
TTL = 900
APPROVAL_TTL = 7200
GRACE_MS = 1500
ACTIVE = ("thinking", "tool", "permission")
TERMINAL = ("done", "error", "idle")
TOOLS = {
    "Reading files": {"read", "read_file", "read_many_files", "list_dir", "list_directory",
                      "grep_files", "grep", "glob", "search_file_content", "view_image"},
    "Editing files": {"edit", "write", "multiedit", "apply_patch", "write_file", "replace",
                      "patch_apply_begin"},
    "Running command": {"bash", "powershell", "exec_command", "exec_command_begin", "shell",
                        "shell_command", "run_shell_command", "write_stdin", "local_shell_call"},
}
FINISH = {
    "task_complete": ("done", "Completed"), "turn_complete": ("done", "Completed"),
    "turn_completed": ("done", "Completed"), "turn_failed": ("error", "Failed"),
    "task_failed": ("error", "Failed"), "turn_aborted": ("idle", "Interrupted"),
    "turn_interrupted": ("idle", "Interrupted"), "task_aborted": ("idle", "Interrupted"),
    "turn_cancelled": ("idle", "Interrupted"), "interrupt": ("idle", "Interrupted"),
    "idle": ("idle", "Idle"),
}
APPROVAL = {"exec_approval_request", "apply_patch_approval_request", "approval_request",
            "permission_request", "request_permissions", "request_permissions_approval",
            "command_execution_request_approval", "file_change_request_approval"}


def number(value):
    return value if type(value) is int and 0 <= value < 2**53 else 0


def record(path):
    try:
        if path.is_symlink() or not path.is_file():
            return {}
        with path.open("rb") as f:
            item = json.loads(f.read(MAX_LINE))
        return item if isinstance(item, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def metadata(line, home):
    row = json.loads(line)
    if not isinstance(row, dict) or row.get("type") != "session_meta":
        return {}
    p = row.get("payload")
    if not isinstance(p, dict) or p.get("source") not in ("cli", "vscode", "exec", "appServer", "app_server", "desktop"):
        return {}
    sid, cwd = p.get("id"), p.get("cwd")
    if not isinstance(sid, str) or not ID.fullmatch(sid) or sid.endswith((".", ".tmp")):
        return {}
    if not isinstance(cwd, str) or not cwd or "\0" in cwd or p.get("agent_role") or p.get("agent_id"):
        return {}
    # Never open the workspace or follow any paths supplied in a rollout.
    wd = Path(os.path.abspath(cwd))
    if wd.is_relative_to(home):
        return {}
    origin = str(p.get("originator", "")).lower()
    client = ("Desktop" if "desktop" in origin or p["source"] == "desktop" else
              "VS Code" if "vscode" in origin or p["source"] == "vscode" else "CLI")
    return {"sessionId": "codex--" + sid, "provider": "codex", "observer": SOURCE,
            "entrypoint": client, "started": True,
            "project": "".join(c for c in wd.name if c.isprintable())[:80] or "Codex"}


def apply_event(row, state, now_ms):
    """Reduce a whitelist of structural events. Never copy payloads or tool arguments."""
    if not isinstance(row, dict) or row.get("type") not in ("event_msg", "response_item"):
        return
    p = row.get("payload")
    if not isinstance(p, dict) or not isinstance(p.get("type"), str):
        return
    kind = p["type"]
    stamp = datetime.fromisoformat(str(row.get("timestamp")).replace("Z", "+00:00"))
    ms = round(stamp.timestamp() * 1000)
    if ms <= 0 or ms < state.get("eventMs", 0) or ms > now_ms + 5000:
        return
    ts = ms // 1000
    active = state.get("state") in ACTIVE
    tid = p.get("turn_id")
    key = hashlib.sha256(tid.encode()).hexdigest()[:24] if isinstance(tid, str) and tid else ""
    if row["type"] == "event_msg" and kind == "token_count":
        info = p.get("info")
        usage = info.get("total_token_usage") if isinstance(info, dict) else None
        if isinstance(usage, dict):
            state["tokens"] = max(state.get("tokens", 0), number(usage.get("total_tokens")))
        # A usage report is neither a new turn nor an approval response.
        if active and state["state"] != "permission":
            state["ts"] = ts
        return
    if row["type"] == "event_msg" and kind in ("task_started", "turn_started", "user_message"):
        if kind == "user_message" and active:
            return
        if key and key == state.get("turnKey"):
            return
        if not key and ms == state.get("turnStartMs"):
            return
        state.pop("resolvedMs", None)
        state.update(turnStartMs=ms, startedAt=ts, turnKey=key or str(ms), turnMs=0)
        status, label = "thinking", "Thinking"
    elif key and state.get("turnKey") and not state["turnKey"].isdigit() and key != state["turnKey"]:
        return  # delayed event from a previous turn
    elif row["type"] == "event_msg" and (kind in FINISH or (kind == "error" and not p.get("will_retry"))):
        status, label = FINISH.get(kind, ("error", "Failed"))
        if p.get("status") in ("failed", "error"):
            status, label = "error", "Failed"
        elif p.get("status") in ("interrupted", "aborted", "cancelled"):
            status, label = "idle", "Interrupted"
        if state.get("state") in TERMINAL and (not key or state.get("turnKey") == key):
            return
        start = state.get("turnStartMs") or number(p.get("started_at")) * 1000
        state.update(startedAt=0, turnStartMs=start, turnKey=key or state.get("turnKey") or str(start or ms),
                     turnMs=number(p.get("duration_ms")) or (max(0, ms - start) if start else 0))
    elif state.get("state") in TERMINAL:
        return
    elif row["type"] == "event_msg" and kind in APPROVAL:
        status, label = "permission", "Needs approval"
    elif ((row["type"] == "response_item" and kind in
           ("function_call", "custom_tool_call", "local_shell_call", "web_search_call")) or
          (row["type"] == "event_msg" and kind in
           ("exec_command_begin", "patch_apply_begin", "mcp_tool_call_begin", "web_search_begin"))):
        name = p.get("name") if kind in ("function_call", "custom_tool_call") else kind
        name = name.lower() if isinstance(name, str) else ""
        status = "tool"
        label = next((text for text, names in TOOLS.items() if name in names), "Working")
    elif kind in ("function_call_output", "custom_tool_call_output", "exec_command_end",
                  "patch_apply_end", "mcp_tool_call_end", "web_search_end", "approval_response",
                  "permission_response", "exec_approval_response", "apply_patch_approval_response"):
        if not active:
            return
        if kind.endswith("_response") or kind in ("exec_command_end", "patch_apply_end"):
            state["resolvedMs"] = ms
        status, label = "thinking", "Thinking"
    elif kind in ("reasoning", "agent_reasoning", "agent_message") and active and state["state"] != "permission":
        status, label = "thinking", "Thinking"
    else:
        return
    if status in ACTIVE and not state.get("startedAt"):
        state.update(startedAt=ts, turnStartMs=ms, turnKey=key or str(ms), turnMs=0)
    if status == "permission":
        state["waitSince"] = state.get("waitSince") or ts
    else:
        state.pop("waitSince", None)
    state.update(eventMs=ms, ts=ts, state=status, label=label)


class Tail:
    """Keep offsets and reduced metadata only. Retry partial records after an append."""
    def __init__(self):
        self.offset = 0
        self.identity = self.signature = None
        self.row = {}
        self.skip = False

    def read(self, path, home, stat, now_ms):
        identity = (stat.st_dev, stat.st_ino, getattr(stat, "st_birthtime_ns", None))
        size = stat.st_size
        signature = (identity, size, stat.st_mtime_ns)
        if signature == self.signature:
            return self.row
        with path.open("rb") as f:
            if (identity != self.identity or not self.offset or size < self.offset or
                    (self.signature and size == self.signature[1])):
                self.row = {}
                self.skip = False
                line = f.readline(MAX_LINE)
                if not line.endswith(b"\n"):
                    self.offset = 0
                    return {}
                self.row = metadata(line, home)
                self.identity, self.offset = identity, f.tell()
            if not self.row:
                self.signature = signature
                return {}
            if size - self.offset > TAIL:
                self.offset = size - TAIL
                f.seek(self.offset - 1)
                self.skip = f.read(1) != b"\n"
            f.seek(self.offset)
            while f.tell() < size:
                line = f.readline(min(MAX_LINE, size - f.tell()))
                if not line:
                    break
                if not line.endswith(b"\n"):
                    if len(line) < MAX_LINE:
                        break
                    self.skip = True
                    self.offset = f.tell()
                    continue
                self.offset = f.tell()
                if self.skip:
                    self.skip = False
                    continue
                if b'"event_msg"' not in line[:256] and b'"response_item"' not in line[:256]:
                    continue
                try:
                    apply_event(json.loads(line), self.row, now_ms)
                except (ValueError, OSError, OverflowError, RecursionError):
                    continue
        self.signature = signature
        return self.row


def revision(hook):
    return f"{number(hook.get('eventMs')) or number(hook.get('ts')) * 1000}:{hook.get('state')}"


def should_fill(row, hook, now_ms):
    """A missing step can follow a good hook in the very same turn."""
    if not hook or not number(hook.get("ts")) or hook.get("state") not in (*ACTIVE, *TERMINAL, "waiting"):
        return True
    stamp = number(hook.get("eventMs")) or hook["ts"] * 1000
    start = row.get("turnStartMs", 0)
    if hook.get("turnKey") and row.get("turnKey") and not row["turnKey"].isdigit():
        if hook["turnKey"] != row["turnKey"]:
            return start > stamp
        if hook["state"] in ACTIVE and row["state"] in TERMINAL:
            return True
    if hook["state"] == "idle" and hook.get("started") is False:
        return row["eventMs"] >= stamp - GRACE_MS
    if hook["state"] not in ACTIVE:
        # A late transcript write must never resurrect a finished native turn.
        return start > stamp
    if hook["state"] == "permission" and now_ms - stamp <= APPROVAL_TTL * 1000:
        if row["state"] not in TERMINAL and start <= stamp and row.get("resolvedMs", 0) <= stamp:
            return False
    if row["state"] in TERMINAL:
        # A fast task can complete in the same second as its prompt hook.
        return row["eventMs"] >= stamp or (start and start <= stamp <= row["eventMs"] + GRACE_MS
                                            and hook.get("startedAt") == start // 1000)
    return row["eventMs"] > stamp and (row["state"] != hook["state"] or
                                        row["eventMs"] - stamp > GRACE_MS)


def merge_sessions(rows):
    """Mirror core/state.js. A new native revision invalidates a fallback immediately."""
    hooks, local = {}, {}
    for s in rows:
        sid = s.get("sessionId")
        if not isinstance(sid, str) or not sid:
            continue
        target = local if s.get("observer") in (SOURCE, LEGACY) else hooks
        if sid not in target or s.get("ts", 0) >= target[sid].get("ts", 0):
            target[sid] = s
    for sid, row in local.items():
        hook = hooks.get(sid)
        if not hook:
            if not row.get("against"):
                hooks[sid] = row
            continue
        use_local = row.get("observer") == SOURCE and row.get("against") == revision(hook)
        chosen = dict(row if use_local else hook)
        chosen["tokens"] = max(number(hook.get("tokens")), number(row.get("tokens")))
        if row.get("entrypoint"):
            chosen["entrypoint"] = row["entrypoint"]
        if not chosen.get("turnKey") and row.get("state") == hook.get("state") == "done":
            chosen["turnKey"] = row.get("turnKey")
        if use_local and hook.get("chain"):
            chosen["chain"] = hook["chain"]
        hooks[sid] = chosen
    return list(hooks.values())


def recent_files(base, cutoff, stop):
    """Stream the date tree, including resumed sessions in older directories."""
    if not base.is_dir():
        return
    root = base.resolve()
    for path in base.glob("*/*/*/rollout-*.jsonl"):
        if stop.is_set():
            break
        try:
            st = path.stat()
            if (st.st_mtime >= cutoff and path.is_file() and not path.is_symlink()
                    and path.resolve().is_relative_to(root)):
                yield st.st_mtime_ns, path
        except (OSError, RuntimeError):
            continue


class Monitor:
    """One writer per pill. Only replace files belonging to this observer."""

    def __init__(self, home, pulse):
        self.home = Path(home).absolute()
        self.folder = Path(pulse) / "sessions.d"
        self.ended = Path(pulse) / "codex-ended.d"
        self.tails = {}
        self.owned = {}
        self.memory = {}
        self.next_scan = 0
        self.stop = threading.Event()
        self.thread = None
        self.latest = None

    def _discover(self, now):
        recent = recent_files(self.home / "sessions", now - APPROVAL_TTL, self.stop)
        paths = heapq.nlargest(MAX_SESSIONS, recent)
        self.tails = {p: self.tails.get(p) or Tail() for _, p in paths}
        # Recover a previous crash, including the original standalone reader.
        # Do this once, not on every discovery pass.
        if self.next_scan:
            return
        for path in self.folder.glob("local-codex--*"):
            sid = path.name[6:]
            if sid in self.owned or not ID.fullmatch(sid[7:]) or path.name.endswith(".tmp"):
                continue
            old = record(path)
            if old.get("observer") in (SOURCE, LEGACY) and old.get("sessionId") == sid:
                self.owned[sid] = old
                if len(self.owned) >= MAX_SESSIONS:
                    break

    def _prune_ended(self, now):
        for path in self.ended.glob("codex--*"):
            try:
                if path.stat().st_mtime < now - APPROVAL_TTL and record(path).get("sessionId") == path.name:
                    path.unlink(missing_ok=True)
            except OSError:
                pass

    def _sessions(self, now):
        if now >= self.next_scan:
            self._discover(now)
            self.next_scan = now + 3
        rows = {}
        for path, tail in self.tails.items():
            if self.stop.is_set():
                break
            try:
                if path.is_symlink():
                    continue
                row = tail.read(path, self.home, path.stat(), round(now * 1000))
                if "state" not in row:
                    continue
                ttl = APPROVAL_TTL if row["state"] == "permission" else TTL
                if now - row["ts"] > ttl:
                    continue
                sid = row["sessionId"]
                if row["eventMs"] >= rows.get(sid, {}).get("eventMs", 0):
                    rows[sid] = row
            except (OSError, ValueError, RecursionError, OverflowError):
                continue
        return rows

    def _publish(self, sid, row):
        if self.owned.get(sid) == row and (self.folder / ("local-" + sid)).is_file():
            return
        dest = self.folder / ("local-" + sid)
        if dest.exists():
            prev = record(dest)
            if prev.get("observer") not in (SOURCE, LEGACY) or prev.get("sessionId") != sid:
                return
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", dir=self.folder, suffix=".tmp",
                                             delete=False, encoding="utf-8") as f:
                tmp = Path(f.name)
                json.dump(row, f, separators=(",", ":"))
            os.replace(tmp, dest)
            self.owned[sid] = row
        finally:
            if tmp:
                tmp.unlink(missing_ok=True)

    def _remove(self, sid):
        try:
            dest = self.folder / ("local-" + sid)
            if record(dest) == self.owned[sid]:
                dest.unlink(missing_ok=True)
            self.owned.pop(sid, None)
        except OSError:
            pass

    def tick(self, now=None):
        now = time.time() if now is None else now
        now_ms = round(now * 1000)
        keep, memory = set(), {}
        for sid, row in self._sessions(now).items():
            if self.stop.is_set():
                return
            start = row.get("turnStartMs") or row["eventMs"]
            if number(record(self.ended / sid).get("closedMs")) >= start:
                continue
            if sid not in self.owned and sid not in self.memory:
                if now_ms - start < GRACE_MS:
                    continue
                if row["state"] in TERMINAL and now - row["ts"] > 30:
                    continue
            hook = record(self.folder / sid)
            update = dict(row)
            if hook:
                # Keep the native state while a corresponding hook is in flight.
                # A sidecar can override *only* the revision we actually saw.
                stamp = number(hook.get("eventMs")) or number(hook.get("ts")) * 1000
                # Frequent tools mustn't keep resetting the grace period.
                since = row["eventMs"] if row["state"] in TERMINAL else max(stamp, start)
                in_grace = now_ms - since < GRACE_MS
                fill = should_fill(row, hook, now_ms) and not in_grace
                if in_grace and sid in self.owned:
                    keep.add(sid)
                    continue
                update["against"] = revision(hook) if fill else "native"
            keep.add(sid)
            try:
                self._publish(sid, update)
            except OSError:
                # Read-only profiles still work in the pill without a second window.
                memory[sid] = update
        self.memory = memory
        for sid in set(self.owned) - keep:
            self._remove(sid)

    def start(self, snapshot):
        if self.thread and self.thread.is_alive():
            return
        self.stop.clear()
        self.thread = threading.Thread(target=self._run, args=(snapshot,), name="Watchwick sessions", daemon=True)
        self.thread.start()

    def _run(self, snapshot):
        prune_at = 0
        try:
            while not self.stop.is_set():
                try:
                    if time.time() >= prune_at:
                        self._prune_ended(time.time())
                        prune_at = time.time() + 900
                    self.tick()
                except (OSError, ValueError, RuntimeError, OverflowError):
                    pass  # an unavailable Codex folder must not hide native hooks
                self.latest = snapshot(list(self.memory.values()))
                self.stop.wait(0.4)
        finally:
            for sid in list(self.owned):
                self._remove(sid)

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=2)
        else:
            for sid in list(self.owned):
                self._remove(sid)


def check(home, pulse):
    """The original seven-day comparison, without printing IDs, paths or messages."""
    home = Path(home).absolute()
    cutoff = time.time() - 7 * 86400
    counts = Counter()
    for _, path in recent_files(home / "sessions", cutoff, threading.Event()):
        try:
            row = Tail().read(path, home, path.stat(), round(time.time() * 1000))
            if row.get("ts", 0) >= cutoff:
                native = (Path(pulse) / "sessions.d" / row["sessionId"]).is_file()
                counts[row["entrypoint"], native] += 1
        except (OSError, ValueError, RecursionError, OverflowError):
            continue
    print("Last seven days of supported local Codex rollouts (read only)")
    for client in ("VS Code", "Desktop", "CLI"):
        hits = counts[client, True]
        print(f"{client:10} rollouts {hits + counts[client, False]:3}    current hook records {hits:3}")
    print("SessionEnd can remove hook records. Cloud-only chats have no local feed.")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", required=True, help="read-only local activity counts")
    parser.parse_args()
    check(os.getenv("CODEX_HOME") or Path.home() / ".codex",
          os.getenv("PULSE_DIR") or Path.home() / ".claude" / "pulse")
