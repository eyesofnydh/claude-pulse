#!/usr/bin/env node
"use strict";
// =============================================================================
// Watchwick MCP server (stdio, zero-dependency)
// -----------------------------------------------------------------------------
// Exposes the SAME live snapshot the dashboard/widget use (core/state.js) to any
// MCP client — Claude Code, Claude Desktop, or another agent — as read-only tools.
// This is how you "connect Watchwick to Claude": the client calls these tools to
// ask what your local coding agents are doing and which one needs you.
//
// It is read-only and local: it reads ~/.claude/pulse only, talks to no network,
// and starts/controls nothing. Transport is newline-delimited JSON-RPC 2.0 over
// stdio, per the MCP spec — no SDK, matching the rest of the project's no-deps style.
//
//   Add to Claude Code:
//     claude mcp add watchwick -- node "<repo-or-app>/server/mcp.js"
//   Or in an mcp config (Claude Desktop etc.):
//     { "mcpServers": { "watchwick": { "command": "node", "args": ["<path>/server/mcp.js"] } } }
//
// Tools:
//   watchwick_status  — every visible session (agent, project, state, timing, tokens, stuck)
//   watchwick_attention — only the sessions that want you (approvals, stuck, failures)
// =============================================================================
const readline = require("node:readline");
const core = require("../core/state");

let pkgVersion = "0.0.0";
try { pkgVersion = require("../package.json").version || pkgVersion; } catch { /* keep default */ }

const PROTOCOL = "2024-11-05";
const AGENT = { claude: "Claude Code", codex: "Codex", gemini: "Gemini CLI" };
const agentName = (s) => AGENT[s && s.provider] || "Claude Code";

const TOOLS = [
  {
    name: "watchwick_status",
    description:
      "Live status of local coding-agent sessions observed by Watchwick (Claude Code, Codex, " +
      "Gemini CLI): each visible session's agent, project folder, state (thinking/tool/permission/" +
      "done/error/idle), current action, how long it has run, token estimate, and whether it looks " +
      "stuck. Read-only; reflects this machine only.",
    inputSchema: {
      type: "object",
      properties: {
        include_labels: {
          type: "boolean",
          description: "Include the current action/task label text (may name files or commands). Default true.",
        },
      },
      additionalProperties: false,
    },
  },
  {
    name: "watchwick_attention",
    description:
      "Only the local coding-agent sessions that need you right now: those waiting on an approval, " +
      "those that look stuck, and recent failures — most urgent first. Empty when nothing needs you.",
    inputSchema: { type: "object", properties: {}, additionalProperties: false },
  },
];

// --- shape one session for a tool result --------------------------------------
function describe(s, t, names, labels) {
  const out = {
    agent: agentName(s),
    project: (names && names[s.sessionId]) || s.project || "session",
    where: s.client || "CLI",
    state: s.state,
  };
  if (labels && s.label) out.action = s.label;
  if (s.state === "permission") {
    out.waiting = fmt(t - (s.waitSince || s.ts || 0));
  } else if ((s.state === "tool" || s.state === "thinking") && s.startedAt) {
    out.running = fmt(t - s.startedAt);
  } else if (s.state === "done" && s.turnMs) {
    out.took = fmt(Math.round(s.turnMs / 1000));
  }
  if (s.stuck) out.stuck = s.stuck;
  if (s.subagentCount) out.subagents = s.subagentCount;
  if (s.tokens) out.tokens = s.tokens;
  return out;
}

function fmt(sec) {
  sec = Math.max(0, Math.floor(sec || 0));
  if (sec < 60) return sec + "s";
  const m = Math.floor(sec / 60), h = Math.floor(m / 60);
  return h ? `${h}h ${m % 60}m` : `${m}m ${sec % 60}s`;
}

const needsAttention = (s) =>
  s.state === "permission" || s.state === "error" || (s.stuck && (s.state === "tool" || s.state === "thinking"));

function statusResult(labels) {
  const snap = core.snapshot();
  const sessions = snap.sessions.map((s) => describe(s, snap.at, snap.names, labels));
  const summary = sessions.length
    ? `${snap.count} session${snap.count === 1 ? "" : "s"}, ${snap.active} active.`
    : "No live coding-agent sessions.";
  return { summary, active: snap.active, count: snap.count, sessions };
}

function attentionResult() {
  const snap = core.snapshot();
  const sessions = snap.sessions.filter(needsAttention).map((s) => describe(s, snap.at, snap.names, true));
  return {
    summary: sessions.length ? `${sessions.length} session${sessions.length === 1 ? "" : "s"} need you.`
                             : "Nothing needs you right now.",
    sessions,
  };
}

function callTool(name, args) {
  if (name === "watchwick_status") return statusResult(args.include_labels !== false);
  if (name === "watchwick_attention") return attentionResult();
  return null; // unknown
}

// --- JSON-RPC 2.0 over stdio (newline-delimited) ------------------------------
function send(msg) {
  process.stdout.write(JSON.stringify(msg) + "\n");
}
function reply(id, result) {
  send({ jsonrpc: "2.0", id, result });
}
function fail(id, code, message) {
  send({ jsonrpc: "2.0", id, error: { code, message } });
}

function handle(msg) {
  if (!msg || msg.jsonrpc !== "2.0" || typeof msg.method !== "string") return;
  const { id, method, params = {} } = msg;
  const isRequest = id !== undefined && id !== null;

  switch (method) {
    case "initialize":
      return reply(id, {
        protocolVersion: PROTOCOL,
        capabilities: { tools: {} },
        serverInfo: { name: "watchwick", version: pkgVersion },
      });
    case "tools/list":
      return reply(id, { tools: TOOLS });
    case "tools/call": {
      const tname = params && params.name;
      let data;
      try {
        data = callTool(tname, (params && params.arguments) || {});
      } catch (e) {
        return reply(id, { content: [{ type: "text", text: "Watchwick error: " + e.message }], isError: true });
      }
      if (data === null) return fail(id, -32602, `Unknown tool: ${tname}`);
      return reply(id, { content: [{ type: "text", text: JSON.stringify(data, null, 2) }] });
    }
    case "ping":
      return reply(id, {});
    default:
      // Notifications (no id) are fire-and-forget; only error on unknown *requests*.
      if (isRequest) fail(id, -32601, `Method not found: ${method}`);
  }
}

function main() {
  const rl = readline.createInterface({ input: process.stdin });
  rl.on("line", (line) => {
    line = line.trim();
    if (!line) return;
    let msg;
    try { msg = JSON.parse(line); } catch { return; } // ignore unparseable lines
    try { handle(msg); } catch { /* never crash the server on one bad message */ }
  });
  rl.on("close", () => process.exit(0));
}

if (require.main === module) main();
module.exports = { TOOLS, statusResult, attentionResult, callTool, handle };
