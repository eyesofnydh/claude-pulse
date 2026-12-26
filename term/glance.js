#!/usr/bin/env node
// =============================================================================
// Watchwick — terminal renderer
// -----------------------------------------------------------------------------
// Same core, drawn as text. Two modes:
//
//   node term/glance.js            one line, then exit  (for tmux/prompt/polybar)
//   node term/glance.js --watch    live, redraws in place until Ctrl-C
//   node term/glance.js --json     raw snapshot (for scripting)
//
// tmux example — put this in ~/.tmux.conf:
//   set -g status-right '#(node /path/to/watchwick/term/glance.js) '
//   set -g status-interval 1
//
// Starship / prompt: call it in a custom command module the same way.
// =============================================================================
"use strict";
const core = require("../core/state.js");
const usage = require("../core/usage.js");

// ANSI colours (skipped when not a TTY and not forced, so tmux gets clean text
// unless you want colour — tmux has its own #[fg=...] markup anyway).
const useColor = process.stdout.isTTY || process.env.PULSE_COLOR === "1";
const c = (code, s) => (useColor ? `\x1b[${code}m${s}\x1b[0m` : s);
const ORANGE = 38, AMBER = 33, GREEN = 32, RED = 31, DIM = 90;

// Spinner frames by animation style; picked per tick in watch mode.
const SPINNERS = {orbit:[..."◴◷◶◵"], dots:[..."⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"], spark:[..."·✧✦✧"]};
const GLYPH = { permission: "!", done: "✓", error: "✗", idle: "○" };
const provider = s => s.sessionId ? ({codex:"Codex",gemini:"Gemini CLI"}[s.provider] || "Claude Code") : "Watchwick";

function fmtDur(sec) {
  if (sec <= 0) return "";
  const m = Math.floor(sec / 60), s = sec % 60;
  return m ? `${m}m ${s}s` : `${s}s`;
}
function fmtTok(n) { return !n ? "" : n >= 1000 ? (n / 1000).toFixed(n >= 10000 ? 0 : 1) + "k" : String(n); }

// Build the single status string. `frame` indexes the spinner in watch mode.
function line(frame = 0, style = "dots") {
  const snap = core.snapshot();
  const b = snap.best;
  const now = core.now();

  let icon, color, text;
  if (b.state === "permission") { icon = GLYPH.permission; color = AMBER; text = "awaiting permission"; }
  else if (b.stuck) { icon = GLYPH.permission; color = AMBER; text = "looks stuck: " + b.stuck; }
  else if (b.state === "error") { icon = GLYPH.error; color = RED; text = "failed"; }
  else if (b.state === "tool" || b.state === "thinking") {
    icon = SPINNERS[style][frame % SPINNERS[style].length];
    color = ORANGE;
    text = b.label || (b.state === "tool" ? "working" : "thinking");
  }
  else if (b.state === "done") { icon = GLYPH.done; color = GREEN; text = "done"; }
  else { icon = GLYPH.idle; color = DIM; text = b.label === "Interrupted" ? "interrupted" : "idle"; }

  const parts = [c(color, icon) + " " + c(color, text)];
  // While an approval is open, the clock shows how long it has waited on you.
  const since = b.state === "permission" ? b.waitSince || b.ts : b.startedAt;
  const dur = since ? fmtDur(now - since) : "";
  if (dur) parts.push(c(DIM, dur));
  const tok = fmtTok(b.tokens);
  if (tok) parts.push(c(DIM, tok + " tok"));
  if (b.subagentCount) parts.push(c(DIM, `${b.subagentCount} subagent${b.subagentCount === 1 ? "" : "s"}`));
  if (snap.active > 1) parts.push(c(DIM, `+${snap.active - 1} more`));

  return provider(b) + " " + parts.join(c(DIM, " · "));
}

// Full multi-line view for --watch: header + a row per session.
function block(frame, style) {
  const snap = core.snapshot();
  const now = core.now();
  const rows = snap.sessions.map((s) => {
    let icon, color;
    if (s.state === "permission" || s.stuck) { icon = "●"; color = AMBER; }
    else if (s.state === "error") { icon = "✗"; color = RED; }
    else if (s.state === "tool" || s.state === "thinking") { icon = SPINNERS[style][frame % SPINNERS[style].length]; color = ORANGE; }
    else if (s.state === "done") { icon = "✓"; color = GREEN; }
    else { icon = "·"; color = DIM; }
    const name = (s.name || s.project || "session").padEnd(28).slice(0, 28);
    const where = (snap.names[s.sessionId] || s.project || "").padEnd(14).slice(0, 14);
    const right = s.state === "permission" ? c(AMBER, ("approval " + fmtDur(now - (s.waitSince || s.ts || now))).trim())
      : s.stuck ? c(AMBER, "looks stuck")
      : s.state === "error" ? c(RED, "failed")
      : s.state === "done" ? c(GREEN, "done")
      : s.label === "Interrupted" ? "interrupted"
      : [s.label,s.startedAt ? fmtDur(now - s.startedAt) : ""].filter(Boolean).join(" ");
    const surface = provider(s) + (s.client ? " · " + s.client : "") +
      (s.subagentCount ? ` · ${s.subagentCount} subagent${s.subagentCount === 1 ? "" : "s"}` : "");
    return `  ${c(color, icon)} ${name} ${c(DIM, where)} ${right.padStart(14)} ${c(DIM, surface)}`;
  });
  const today = usage.history().at(-1);
  const waited = today.waits ? `, waited on you ${fmtDur(Math.round(today.waitMs / 1000))} today (${today.waits}×)` : "";
  const head = c(ORANGE, "Watchwick") + c(DIM, `  ${snap.count} session${snap.count === 1 ? "" : "s"}, ${snap.active} active${waited}`);
  return [head, ...(rows.length ? rows : [c(DIM, "  no live sessions")])].join("\n");
}

module.exports = { line, block }; // exported for reuse/testing

// ---- entry ------------------------------------------------------------------
const args = process.argv.slice(2);
if (require.main !== module) return; // when required, don't run the CLI
const choice = (args.find((a) => a.startsWith("--style=")) || "--style=dots").split("=")[1];

const style = Object.hasOwn(SPINNERS,choice) ? choice : "dots";
if (args.includes("--json")) {
  console.log(JSON.stringify(core.snapshot()));
} else if (args.includes("--watch")) {
  let frame = 0;
  const draw = () => {
    process.stdout.write("\x1b[H"+block(frame++, style).replaceAll("\n","\x1b[K\n")+"\x1b[J");
  };
  draw();
  const t = setInterval(draw, 400);
  process.on("SIGINT", () => { clearInterval(t); process.stdout.write("\n"); process.exit(0); });
} else {
  console.log(line(0, style));
}
