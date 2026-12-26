// =============================================================================
// Watchwick — shared core
// -----------------------------------------------------------------------------
// This is the one piece every renderer (web, terminal, menu bar) reuses.
//
// THE BIG IDEA (read this and you understand the whole project):
//
//   Claude Code fires "hooks" on every event of a session. Our hook scripts
//   (../hooks/*.js) turn each event into a tiny JSON file:
//
//       ~/.claude/pulse/sessions.d/<session-id>
//
//   One file per live session. Each file looks like:
//
//       { state, label, tool, project, name, cwd, sessionId,
//         transcript, entrypoint, pid, started, startedAt, ts,
//         tokens, turns }                         <- tokens/turns are our extras
//
//   Hooks own the original files. The Windows monitor can write a local-codex--
//   sidecar. Merge these by session ID before ranking or counting. You can
//   swap in any UI you like without touching the engine. That's why we can have
//   a web page, a terminal line and a Mac menu bar all at once.
//
// This module does the reading + the thinking:
//   - load()        : parse every session file
//   - aggregate()   : pick the ONE "busiest" session the main indicator follows
//   - order()       : sort sessions busiest-first (for the session list)
//   - visible()     : which sessions deserve a row (hide stale / merely-opened)
//   - displayNames(): disambiguate two folders with the same name
//
// It is deliberately dependency-free and works in Node today; the logic is
// simple enough to port to Swift/Python/C# verbatim (the Mac menu bar does).
// =============================================================================

"use strict";
const fs = require("fs");
const os = require("os");
const path = require("path");

// ---- where the state lives --------------------------------------------------
// Keep this in sync with the hooks. Everything hangs off one folder so it's
// trivial to point a fork somewhere else (e.g. an env var for tests).
const ROOT = process.env.PULSE_DIR || path.join(os.homedir(), ".claude", "pulse");
const SESSIONS_DIR = path.join(ROOT, "sessions.d");

// ---- tuning knobs ------------------------------------------------------------
const STALE_SEC = 900;             // a "working" session gone quiet this long -> treat as idle
const PERMISSION_STALE_SEC = 7200; // an approval prompt may legitimately sit for a while
const HIDE_IDLE_AFTER_SEC = 900;   // idle rows drop out of the list after this

// The status ladder. The main indicator always follows the HIGHEST number in
// view, so an approval prompt in one session beats another that's merely
// working. Tweak these numbers and you've re-ranked what grabs your attention.
const PRIORITY = { permission: 3, tool: 2, thinking: 2, error: 1, waiting: 1, idle: 0 };
// A working session that looks stuck (see stuckReason) ranks between an approval and work.
const pri = (s) => (s && s.stuck && (s.state === "tool" || s.state === "thinking") ? 2.5 : PRIORITY[s && s.state] || 0);

// ---- "looks stuck" ----------------------------------------------------------
// Heuristics, not certainty, so the wording is always "looks stuck" and a reason:
//  - the same tool failed STUCK_FAILS times in a row (the hook counts failStreak);
//  - one tool call has been running STUCK_TOOL_SEC with no other event (a hung command);
//  - thinking with no event at all for STUCK_QUIET_SEC.
// Quiet-time checks are skipped while subagents run: they work without touching this record.
// Past STALE_SEC a working session is treated as dead instead (see effective()).
const STUCK_FAILS = 3;
const STUCK_TOOL_SEC = 600;
const STUCK_QUIET_SEC = 300;
const SUBAGENT_TTL = 7200;
const minutes = (sec) => Math.max(1, Math.floor(sec / 60)) + "m";

function subagentCount(s, t = now()) {
  return (Array.isArray(s.subagents) ? s.subagents : [])
    .filter((a) => Array.isArray(a) && Number.isFinite(a[1]) && t - a[1] < SUBAGENT_TTL).length;
}

function stuckReason(s, t = now()) {
  if (s.state !== "tool" && s.state !== "thinking") return "";
  const fails = Number.isSafeInteger(s.failStreak) ? s.failStreak : 0;
  if (fails >= STUCK_FAILS) return `${String(s.failTool || "A tool").slice(0, 40)} failed ${fails}× in a row`;
  if (subagentCount(s, t)) return "";
  const quiet = t - (s.ts || 0);
  if (s.state === "tool" && quiet >= STUCK_TOOL_SEC) return `One tool call running for ${minutes(quiet)}`;
  if (s.state === "thinking" && quiet >= STUCK_QUIET_SEC) return `No activity for ${minutes(quiet)}`;
  return "";
}

const now = () => Math.floor(Date.now() / 1000);

// -----------------------------------------------------------------------------
// load(): parse every per-session file into an array of state objects.
// Unreadable / half-written files are skipped (writes are atomic renames, so a
// torn read is rare and harmless — it just gets picked up on the next poll).
// -----------------------------------------------------------------------------
function load() {
  let files = [];
  try {
    files = fs.readdirSync(SESSIONS_DIR).filter((f) => !f.endsWith(".tmp"));
  } catch {
    return []; // folder not there yet = no sessions
  }
  const out = [];
  for (const f of files) {
    try {
      const txt = fs.readFileSync(path.join(SESSIONS_DIR, f), "utf8");
      if (!txt.trim()) continue;
      const s = JSON.parse(txt);
      if (!s || typeof s !== "object" || Array.isArray(s) ||
          !["thinking","tool","idle","done","error","permission","waiting"].includes(s.state)) continue;
      if (typeof s.sessionId !== "string" || !s.sessionId) s.sessionId = f;
      if (!Number.isFinite(s.ts)) s.ts = 0; // a bad timestamp reads as stale, never "working" forever
      s.client = clientOf(s);
      out.push(s);
    } catch {}
  }
  return mergeSessions(out);
}

// -----------------------------------------------------------------------------
// clientOf(): where a session runs, for labels like "Codex · Desktop".
//  1. what the agent says about itself (Claude's entrypoint, the Codex rollout's client);
//  2. otherwise the app that launched the agent, from the Windows process chain the hook
//     records (nearest first): skip the hook's shell wrappers, take the agent, then its
//     parent. An app straight above the agent hosts it ("Desktop", "VS Code"); a shell
//     above it means a terminal, named after the app that hosts that terminal if any;
//  3. otherwise "CLI".
// -----------------------------------------------------------------------------
const SHELLS = new Set(["bash.exe","sh.exe","zsh.exe","dash.exe","pwsh.exe","powershell.exe","cmd.exe",
  "conhost.exe","openconsole.exe","wsl.exe","wslhost.exe","nu.exe","fish.exe"]);
const APPS = {
  "chatgpt.exe":"Desktop", "codex.exe":"Desktop", "claude.exe":"Desktop",
  "code.exe":"VS Code", "code - insiders.exe":"VS Code", "cursor.exe":"Cursor", "windsurf.exe":"Windsurf",
  "idea64.exe":"JetBrains", "pycharm64.exe":"JetBrains", "webstorm64.exe":"JetBrains", "rider64.exe":"JetBrains",
  "goland64.exe":"JetBrains", "clion64.exe":"JetBrains", "phpstorm64.exe":"JetBrains", "rubymine64.exe":"JetBrains",
};
const TERMINALS = {"windowsterminal.exe":"Terminal", ...APPS};
function clientOf(s) {
  const said = {"claude-desktop":"Desktop", "claude-vscode":"VS Code", "Desktop":"Desktop", "VS Code":"VS Code"}[s.entrypoint];
  if (said) return said;
  const names = (Array.isArray(s.chain) ? s.chain : []).map(c => String(Array.isArray(c) ? c[1] : "").toLowerCase());
  let i = 0;
  while (i < names.length && SHELLS.has(names[i])) i++;       // the hook's own wrapper shells
  const agent = names[i], parent = names[i + 1];
  if (agent && parent) {
    // (the Codex app is Codex.exe launching codex.exe: same name, different program)
    if (APPS[parent]) return APPS[parent];
    if (SHELLS.has(parent)) {                                   // run from a terminal
      const host = TERMINALS[names.slice(i + 1).find(n => !SHELLS.has(n))];
      if (host === "Terminal") return "Terminal";
      if (host && host !== "Desktop") return host + " terminal";  // e.g. "VS Code terminal"
    }
  }
  return "CLI";
}

// Same contract as windows/codex_monitor.py. A fallback may fill a gap only
// against the precise native revision it observed. A late hook wins even if
// both records exist and the hook is lower on the activity priority ladder.
function mergeSessions(rows) {
  const hooks = new Map(), local = new Map();
  const number = n => Number.isSafeInteger(n) && n >= 0 ? n : 0;
  for (const s of rows) {
    const index = ["watchwick-local-v1","watchwick-local-v2"].includes(s.observer) ? local : hooks;
    const old = index.get(s.sessionId);
    if (!old || s.ts >= old.ts) index.set(s.sessionId, s);
  }
  for (const [sid,row] of local) {
    const hook = hooks.get(sid);
    if (!hook) {
      if (!row.against) hooks.set(sid,row);
      continue;
    }
    const revision = (number(hook.eventMs) || number(hook.ts)*1000) + ":" + hook.state;
    const fill = row.observer === "watchwick-local-v2" && row.against === revision;
    const chosen = {...(fill ? row : hook), tokens:Math.max(number(row.tokens),number(hook.tokens))};
    if (row.entrypoint) chosen.entrypoint = row.entrypoint;
    // The hook's process chain names the app; the rollout's own client field is the fallback.
    chosen.client = hook.client && hook.client !== "CLI" ? hook.client : row.client || hook.client;
    if (!chosen.turnKey && row.state === "done" && hook.state === "done") chosen.turnKey = row.turnKey;
    if (fill && hook.chain) chosen.chain = hook.chain;
    hooks.set(sid,chosen);
  }
  return [...hooks.values()];
}

// -----------------------------------------------------------------------------
// effective(): a session's state can be stale. If it says "working" but nothing
// has touched the file in STALE_SEC, the session almost certainly died without a
// clean Stop (closed terminal, crash). Demote it to idle so the indicator
// doesn't spin forever. Same idea for a finished transcript turn.
// -----------------------------------------------------------------------------
function effective(s, t = now()) {
  if (s.state === "thinking" || s.state === "tool" || s.state === "permission") {
    const limit = s.state === "permission" ? PERMISSION_STALE_SEC : STALE_SEC;
    if (t - (s.ts || 0) > limit) return { ...s, state: "idle", label: "", startedAt: 0, turnMs: 0, waitSince: 0 };
  }
  return s;
}

// -----------------------------------------------------------------------------
// aggregate(): the heart of multi-session handling. Dedupe by session id, take
// the effective state, then return the single busiest session plus a count of
// how many are actively working/awaiting. This is what the icon/pill follow.
// -----------------------------------------------------------------------------
function aggregate(states, t = now()) {
  const bySid = new Map();
  for (const raw of states) {
    const eff = effective(raw, t);
    const key = eff.sessionId || Math.random().toString(36);
    const cur = bySid.get(key);
    // Keep the higher-priority state; ties broken by most-recent timestamp.
    if (!cur || pri(eff) > pri(cur) || (pri(eff) === pri(cur) && (eff.ts || 0) > (cur.ts || 0))) {
      bySid.set(key, eff);
    }
  }
  const all = [...bySid.values()];
  const best = all.sort((a, b) => pri(b) - pri(a) || (b.ts || 0) - (a.ts || 0))[0] || idle();
  const active = all.filter((s) => pri(s) >= 2).length; // working or awaiting
  return { best, active, count: all.length };
}

// -----------------------------------------------------------------------------
// order(): all sessions, effective state, busiest-first (for the session list).
// -----------------------------------------------------------------------------
function order(states, t = now()) {
  return states
    .map((s) => effective(s, t))
    .map((s) => ({ ...s, stuck: stuckReason(s, t), subagentCount: subagentCount(s, t) }))
    .sort((a, b) => pri(b) - pri(a) || (b.ts || 0) - (a.ts || 0));
}

// -----------------------------------------------------------------------------
// visible(): which ordered sessions earn a row.
//  - a desktop conversation that was merely OPENED (started=false) and is resting
//    stays hidden until it does real work — avoids clutter from tab-clicking;
//  - rows resting longer than HIDE_IDLE_AFTER_SEC drop off...
//  - ...but never ALL of them, so an alive-but-idle session still shows one row.
// -----------------------------------------------------------------------------
function visible(ordered, t = now()) {
  const resting = (s) => !["permission", "thinking", "tool"].includes(s.state);
  const shown = ordered.filter((s) => !(s.entrypoint === "claude-desktop" && !s.started && resting(s)));
  let vis = shown.filter((s) => !(resting(s) && t - (s.ts || 0) > HIDE_IDLE_AFTER_SEC));
  if (vis.length === 0 && shown.length > 0) {
    vis = [shown.reduce((a, b) => ((a.ts || 0) >= (b.ts || 0) ? a : b))];
  }
  return vis;
}

// -----------------------------------------------------------------------------
// displayNames(): two live sessions in folders both called "myrepo" get told
// apart by their parent ("work/myrepo" vs "tmp/myrepo"). Returns sessionId->label.
// -----------------------------------------------------------------------------
function displayNames(sessions) {
  const norm = (p) => (p || "").replace(/\\/g, "/").replace(/\/+$/, "");
  const groups = new Map();
  for (const s of sessions) {
    if (!s.project || !s.cwd) continue;
    const g = groups.get(s.project) || new Set();
    g.add(norm(s.cwd));
    groups.set(s.project, g);
  }
  const collide = new Set([...groups].filter(([, set]) => set.size > 1).map(([k]) => k));
  const names = {};
  for (const s of sessions) {
    let name = s.project || "session";
    if (s.cwd && collide.has(s.project)) {
      const parent = path.basename(path.dirname(norm(s.cwd)));
      if (parent) name = parent + "/" + name;
    }
    names[s.sessionId] = name;
  }
  return names;
}

function idle() {
  return { state: "idle", label: "", tool: "", project: "", sessionId: "", ts: now() };
}

// A convenience that renderers call once per tick: everything they need.
function snapshot(t = now()) {
  const sessions = load();
  const ordered = order(sessions, t);
  const shown = visible(ordered, t);
  const { best, active } = aggregate(shown, t);
  return {
    best,
    active,
    count: shown.length,
    sessions: shown,
    names: displayNames(shown),
    at: t,
  };
}

module.exports = {
  ROOT, SESSIONS_DIR,
  STALE_SEC, PERMISSION_STALE_SEC, HIDE_IDLE_AFTER_SEC, PRIORITY,
  STUCK_FAILS, STUCK_TOOL_SEC, STUCK_QUIET_SEC,
  load, mergeSessions, clientOf, stuckReason, subagentCount, effective, aggregate, order, visible, displayNames, snapshot, pri, idle, now,
};
