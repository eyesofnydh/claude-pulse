#!/usr/bin/env node
"use strict";
// Observer only. No command, prompt, tool input or response is echoed to the host.
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { SESSIONS_DIR, now } = require("../core/state");
const { readJSON, saveJSON, record } = require("../core/usage");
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
function handle(event,provider,p) {
  if (!["claude","gemini","codex"].includes(provider)) return;
  const id = p?.session_id;
  if (typeof id !== "string" || !/^[a-zA-Z0-9_-][\w.-]{0,159}$/.test(id) || id.endsWith(".")) return;
  if (provider === "codex" && p.agent_id && event === "stop") return;
  // Keep Claude's on-disk filenames compatible with existing installations.
  const sid = provider === "claude" ? id : provider + "--" + id;
  const file = path.join(SESSIONS_DIR,sid);
  const prev = readJSON(file,{});
  const ts = now(), cwd = p.cwd || prev.cwd || "";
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
  if (event === "end") { fs.rmSync(file, {force:true}); return; }
  const data = {
    ...prev, sessionId:sid, provider, cwd, project:clean(basename(cwd),80), transcript,
    entrypoint:provider === "claude" ? (process.env.CLAUDE_CODE_ENTRYPOINT || prev.entrypoint || "cli") : "cli",
    started:true, startedAt:prev.startedAt || 0, ts, tokens, turns:prev.turns || 0,
    turnMs:prev.turnMs || 0, tool:clean(p.tool_name,60), label:"", name:prev.name || ""
  };
  switch (event) {
    case "start":
      Object.assign(data,{started:false,state:"idle",startedAt:0,toolError:0});
      break;
    case "prompt":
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
      if (event === "stop" && prev.toolError) { data.state = "error"; data.label = "Failed"; }
      else { data.state = event === "stop" ? "done" : "idle"; data.label = event === "stop" ? "Completed" : "Stopped"; }
      if (data.startedAt) data.turnMs = Math.max(0,ts-data.startedAt)*1000;
      // Keep the failed flag on an error-stop so a duplicate Stop can't flip it to "Completed".
      data.startedAt = 0; data.toolError = (event === "stop" && prev.toolError) ? prev.toolError : 0;
      break;
    default: return;
  }
  saveJSON(file,data);
}
function run(event, provider = "claude", input = process.stdin, output = process.stdout) {
  let raw = "";
  input.setEncoding("utf8");
  input.on("data",part => { raw += part; });
  input.on("end",() => {
    try { handle(event,provider,JSON.parse(raw)); }
    catch (error) { if (process.env.PULSE_DEBUG) console.error("Watchwick",error.code || error.name); }
    if (provider === "gemini") output.write("{}\n");
  });
}
if (require.main === module) run(process.argv[2],process.argv[3]);
module.exports = {run,handle};
