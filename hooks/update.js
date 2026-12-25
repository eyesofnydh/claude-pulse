#!/usr/bin/env node
"use strict";
// Observer only. No command, prompt, tool input or response is echoed to the host.
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { createHash } = require("node:crypto");
const { execFileSync } = require("node:child_process");
const { SESSIONS_DIR, PERMISSION_STALE_SEC, now } = require("../core/state");
const { readJSON, saveJSON, record, recordWait } = require("../core/usage");
const labels = new Map(Object.entries({
  Bash:"Running command", PowerShell:"Running command", shell:"Running command",
  shell_command:"Running command", exec_command:"Running command", run_shell_command:"Running command",
  Edit:"Editing", Write:"Writing", MultiEdit:"Editing", NotebookEdit:"Editing",
  apply_patch:"Editing files", replace:"Editing", write_file:"Writing", Read:"Reading",
  read_file:"Reading", Grep:"Searching", Glob:"Searching", search_file_content:"Searching",
  glob:"Searching", WebFetch:"Browsing web", WebSearch:"Searching web", Task:"Delegating",
  TodoWrite:"Planning", list_directory:"Reading directory", web_fetch:"Browsing web"
}));
const clean = (str,max) => String(str || "").replace(/[\x00-\x1f\x7f\s]+/g," ").trim().slice(0,max);
const basename = str => path.posix.basename(String(str).replaceAll("\\","/"));
function toolLabel(tool, input) {
  const base = labels.get(tool) || "Using tool";
  const file = input.file_path || input.notebook_path || input.path;
  if (file) return base + " " + clean(basename(file),32);
  return base === "Running command" && input.description ? clean(input.description,48) : base;
}
// Did the just-finished tool fail? Claude's PostToolUse fires only on SUCCESS; a
// real failure arrives as PostToolUseFailure (routed here as "post") carrying a
// top-level `error` string, with is_interrupt=true for a user abort (not a failure).
// Managed-settings PostToolUse can also fire on failure, so tool_response is checked
// too. Conservative elsewhere, so a normal result is never mislabelled.
function toolFailed(p) {
  if (!p || p.is_interrupt === true) return false;          // user abort ≠ failure
  if (p.hook_event_name === "PostToolUseFailure") return true;
  if (p.is_error === true || p.tool_error) return true;
  if (typeof p.error === "string" && p.error.trim() !== "") return true; // failure-event error
  const r = p.tool_response;
  if (!r || typeof r !== "object") return false;
  return r.is_error === true || r.success === false ||
    (typeof r.error === "string" && r.error.trim() !== "") ||
    (r.interrupted === true && Boolean(r.stderr || r.error));
}
function insideCodexHome(cwd) {
  if (!cwd) return false;
  const home = path.resolve(process.env.CODEX_HOME || path.join(os.homedir(),".codex"));
  const rel = path.relative(home,path.resolve(cwd));
  return !rel.startsWith("..") && !path.isAbsolute(rel);
}
// Capture the short-lived hook wrapper's ancestors for jump-to-window. Use
// the widget's Win32 snapshot, without PowerShell, WMI or a persistent helper.
function processChain() {
  if (process.platform !== "win32" || process.env.PULSE_NO_CHAIN === "1") return [];
  const script = path.join(__dirname,"..","windows","process_table.py");
  // Some Windows hook hosts disallow child stdio pipes. Redirect just the
  // process names/IDs to a private, exclusive temporary file in the profile.
  fs.mkdirSync(SESSIONS_DIR,{recursive:true,mode:0o700});
  const temp = path.join(SESSIONS_DIR,"chain-"+process.pid+".tmp");
  const fd = fs.openSync(temp,"wx",0o600);
  try {
    execFileSync("python.exe",["-I","-S",script,String(process.ppid)],
      {cwd:__dirname,timeout:500,windowsHide:true,stdio:["ignore",fd,"ignore"]});
    return JSON.parse(fs.readFileSync(temp,"utf8"));
  } finally {
    fs.closeSync(fd);
    fs.rmSync(temp,{force:true});
  }
}
// opts.chain: a function returning the process chain (see processChain). Only the
// command-line entry passes it, so tests and other callers never spawn anything.
function handle(event,provider,p,opts = {}) {
  if (!["claude","gemini","codex"].includes(provider)) return;
  const id = p?.session_id || (provider === "codex" && p?.thread_id);
  if (typeof id !== "string" || !/^[a-zA-Z0-9_-][\w.-]{0,159}$/.test(id) || id.endsWith(".")) return;
  if (provider === "codex" && p.agent_id && event === "stop") return;
  // Keep Claude's on-disk filenames compatible with existing installations.
  const sid = provider === "claude" ? id : provider + "--" + id;
  const file = path.join(SESSIONS_DIR,sid);
  const prev = readJSON(file,{});
  const eventMs = Date.now(), ts = now(), cwd = p.cwd || prev.cwd || "";
  const turnKey = provider === "codex" && typeof p.turn_id === "string" && p.turn_id
    ? createHash("sha256").update(p.turn_id).digest("hex").slice(0,24) : "";
  // Late events from an identified older turn cannot finish a newer one.
  if (turnKey && prev.turnKey && turnKey !== prev.turnKey &&
      ["stop","interrupt","post"].includes(event) && prev.startedAt) return;
  // A queued tool or duplicate Stop for a known finished turn is not new work.
  if (turnKey && turnKey === prev.turnKey && prev.started && !prev.startedAt &&
      ["idle","done","error"].includes(prev.state) && !["start","end"].includes(event)) return;
  // Codex runs its own background jobs (e.g. memory consolidation) inside its home
  // folder. They are not user tasks, so they never get a session file.
  if (provider === "codex" && insideCodexHome(cwd)) { fs.rmSync(file,{force:true}); return; }
  const transcript = p.transcript_path || prev.transcript || "";
  let tokens = prev.tokens || 0;
  if (transcript && (["start","stop","post","end","interrupt"].includes(event) ||
        (event === "prompt" && !prev.started))) {
    try { tokens = record(provider,id,transcript,event === "start" || event === "prompt") || tokens; }
    catch { /* An unavailable transcript must not block status updates. */ }
  }
  // An approval prompt was open: anything other than another permission event closes it.
  const waitSince = prev.state === "permission" ? (prev.waitSince || prev.ts || 0) : 0;
  const closeWait = () => {
    if (!waitSince) return 0;
    const ms = Math.min(Math.max(0,ts-waitSince),PERMISSION_STALE_SEC)*1000;
    try { recordWait(provider,id,ms); } catch { /* Stats must not block status updates. */ }
    return ms;
  };
  if (event === "end") {
    closeWait();
    if (provider === "codex") {
      // Prevent a stale rollout from recreating a closed session after restart.
      try {
        saveJSON(path.join(SESSIONS_DIR,"..","codex-ended.d",sid),{sessionId:sid,closedMs:eventMs});
        const local = path.join(SESSIONS_DIR,"local-"+sid);
        const row = readJSON(local,{});
        if (row.sessionId === sid && row.observer === "watchwick-local-v2" && row.eventMs <= eventMs)
          fs.rmSync(local,{force:true});
      } catch { /* Still retire the native record. */ }
    }
    fs.rmSync(file, {force:true});
    return;
  }
  const data = {
    ...prev, sessionId:sid, provider, cwd, project:clean(basename(cwd),80), transcript,
    entrypoint:provider === "claude" ? (process.env.CLAUDE_CODE_ENTRYPOINT || prev.entrypoint || "cli") : "cli",
    started:true, startedAt:prev.startedAt || 0, ts, tokens, turns:prev.turns || 0,
    turnMs:prev.turnMs || 0, tool:clean(p.tool_name,60), label:"", name:prev.name || ""
  };
  if (provider === "codex") {
    data.eventMs = eventMs;
    data.turnKey = turnKey || (["prompt","start"].includes(event) ? "" : prev.turnKey || "");
  }
  switch (event) {
    case "start":
      Object.assign(data,{started:false,state:"idle",startedAt:0,toolError:0});
      break;
    case "prompt":
      if (turnKey && turnKey === prev.turnKey && prev.started) return;
      data.state = "thinking"; data.label = "Thinking"; data.startedAt = ts; data.turns++; data.toolError = 0;
      if (!data.name && typeof p.prompt === "string" && !p.prompt.startsWith("<"))
        data.name = clean(p.prompt,60);
      break;
    case "pre":
      data.state = "tool"; data.label = toolLabel(data.tool,p.tool_input || {});
      data.startedAt ||= ts;
      break;
    case "post":
      data.state = "thinking"; data.label = "Thinking"; data.startedAt ||= ts;
      data.toolError = toolFailed(p) ? ts : 0;
      break;
    case "notify":
      if (!["ToolPermission","permission_prompt"].includes(p.notification_type) &&
          !/\b(permission|approve|allow)\b/i.test(p.message || "")) return;
      // fall through
    case "permreq":
      data.state = "permission"; data.label = "Needs approval"; data.startedAt ||= ts;
      break;
    case "stop":
    case "interrupt":
      if (event === "interrupt" || p.is_interrupt === true ||
          ["interrupted","aborted","cancelled"].includes(p.status)) {
        data.state = "idle"; data.label = "Interrupted";
      } else if (prev.toolError || p.is_error === true || ["failed","error"].includes(p.status)) {
        data.state = "error"; data.label = "Failed";
      } else {
        data.state = "done"; data.label = "Completed";
      }
      if (data.startedAt) data.turnMs = Math.max(0,ts-data.startedAt)*1000;
      // Keep the failed flag on an error-stop so a duplicate Stop can't flip it to "Completed".
      data.startedAt = 0; data.toolError = (event === "stop" && prev.toolError) ? prev.toolError : 0;
      break;
    default: return;
  }
  if (data.state === "permission") data.waitSince = waitSince || ts;
  else {
    const ms = closeWait();
    data.waitSince = 0;
    if (ms) { data.waitMs = (prev.waitMs || 0) + ms; data.waits = (prev.waits || 0) + 1; }
  }
  // A new process on every session start (including a resume); at a Stop only while none is
  // recorded yet (an older session, or a lookup that failed or timed out at start).
  if (opts.chain && (event === "start" || (event === "stop" && !prev.chain?.length))) {
    try { data.chain = opts.chain(); } catch { data.chain = prev.chain || []; }
    data.chainAt = ts;
  }
  saveJSON(file,data);
}
function run(event, provider = "claude", input = process.stdin, output = process.stdout) {
  let raw = "";
  input.setEncoding("utf8");
  input.on("data",part => { raw += part; });
  input.on("end",() => {
    try { handle(event,provider,JSON.parse(raw),{chain:processChain}); }
    catch (error) { if (process.env.PULSE_DEBUG) console.error("Watchwick",error.code || error.name); }
    if (provider === "gemini") output.write("{}\n");
  });
}
if (require.main === module) run(process.argv[2],process.argv[3]);
module.exports = {run,handle,processChain};
