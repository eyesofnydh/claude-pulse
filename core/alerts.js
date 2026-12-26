"use strict";
// =============================================================================
// Watchwick — phone alerts
// -----------------------------------------------------------------------------
// A push to your phone when an agent needs you: an approval that has waited
// `after` seconds (default 60), or a session that looks stuck. Once per approval
// prompt and once per stuck spell; several at once share one push. Nothing is sent
// for ordinary progress, so it stays quiet while you're at the desk answering.
//
// Configured under "alerts" in ~/.claude/pulse/light.json and run by the light
// watcher (light/watch.js), which the Windows widget starts when that file exists:
//
//   "alerts": { "after": 60, "stuck": true, "includeProject": false,
//               "to": [ { "type": "ntfy", "topic": "watchwick-…" } ] }
//
// Destinations: ntfy (the ntfy app; no account), pushover, webhook (JSON POST, e.g.
// Home Assistant's mobile-app notify), command (an argument list, never a shell).
// What leaves this machine: the agent's name, "needs approval"/"looks stuck", how
// long, and the stuck reason (a tool name and a count). The project folder's name
// only with includeProject. Never a prompt, task label or path.
// =============================================================================
const core = require("./state");
const light = require("./light");

const NAMES = { claude: "Claude Code", codex: "Codex", gemini: "Gemini CLI" };
const BUSY = new Set(["tool", "thinking"]);

function settings(cfg = {}) {
  const a = cfg.alerts && typeof cfg.alerts === "object" ? cfg.alerts : {};
  const after = Number(a.after);
  return {
    after: Number.isFinite(after) && after >= 0 ? after : 60,
    stuck: a.stuck !== false,
    includeProject: !!a.includeProject,
    to: (Array.isArray(a.to) ? a.to : []).filter(x => x && typeof x === "object"),
  };
}

const duration = sec => sec < 60 ? `${sec}s` : sec < 3600 ? `${Math.floor(sec / 60)}m ${String(sec % 60).padStart(2, "0")}s`
  : `${Math.floor(sec / 3600)}h ${Math.floor(sec % 3600 / 60)}m`;

// Sessions that need you now: [{key, kind, session}]. The key changes with each new
// approval prompt or stuck spell, so each is announced once.
function due(snap, t = core.now(), cfg = {}) {
  const o = settings(cfg), out = [];
  for (const s of snap?.sessions || []) {
    if (s.state === "permission") {
      const since = s.waitSince || s.ts || t;
      if (t - since >= o.after) out.push({ key: `${s.sessionId}:approval:${since}`, kind: "approval", session: s, waited: t - since });
    } else if (o.stuck && s.stuck && BUSY.has(s.state)) {
      out.push({ key: `${s.sessionId}:stuck:${s.startedAt || 0}`, kind: "stuck", session: s });
    }
  }
  return out;
}

// The push for a list of due items: {title, message, priority, kind, count, agent, project}.
function message(items, cfg = {}) {
  const o = settings(cfg);
  const line = it => {
    const s = it.session, where = o.includeProject && s.project ? String(s.project).slice(0, 60) + " · " : "";
    return where + (it.kind === "approval" ? `${NAMES[s.provider] || "An agent"} waiting ${duration(it.waited)}`
      : `${NAMES[s.provider] || "An agent"}: ${String(s.stuck).slice(0, 80)}`);
  };
  const first = items[0], agent = NAMES[first.session.provider] || "An agent";
  const approval = items.some(it => it.kind === "approval");
  const title = items.length > 1 ? `${items.length} agents need you`
    : `${agent} ${first.kind === "approval" ? "needs approval" : "looks stuck"}`;
  return {
    title, message: items.slice(0, 4).map(line).join("\n"), priority: approval ? "high" : "default",
    kind: approval ? "approval" : "stuck", count: items.length, agent,
    project: o.includeProject ? String(first.session.project || "") : "",
  };
}

// What one destination receives: {url, method, headers, body} or {command, args}.
function request(target, m) {
  const type = target.type || "webhook";
  if (type === "ntfy") {
    // ntfy's JSON publishing (POST to the server root) carries any characters in the title.
    if (typeof target.topic !== "string" || !/^[\w-]{1,64}$/.test(target.topic))
      throw Error('A ntfy alert needs "topic": letters, digits, - or _ (pick something hard to guess)');
    const base = light.httpUrl(target.server || "https://ntfy.sh");
    const body = { topic: target.topic, title: m.title, message: m.message,
      priority: m.priority === "high" ? 4 : 3, tags: [m.kind === "approval" ? "raised_hand" : "warning"] };
    if (target.click) body.click = light.httpUrl(target.click).href;
    const headers = { "Content-Type": "application/json" };
    if (target.token) headers.Authorization = "Bearer " + target.token;
    return { url: base.href, method: "POST", headers, body };
  }
  if (type === "pushover") {
    if (!target.token || !target.user) throw Error('A pushover alert needs "token" and "user"');
    const body = { token: target.token, user: target.user, title: m.title, message: m.message,
      priority: m.priority === "high" ? 1 : 0 };
    if (target.click) body.url = light.httpUrl(target.click).href;
    return { url: "https://api.pushover.net/1/messages.json", method: "POST",
      headers: { "Content-Type": "application/json" }, body };
  }
  if (type === "webhook" || type === "command") return light.request(target, m);
  throw Error("Unknown alert type: " + type);
}

const send = (target, m, timeout = 6000) => light.deliver(request(target, m), timeout);

class Alerts {
  constructor(cfg, { sender = send, log = () => {} } = {}) {
    this.cfg = cfg || {};
    this.sender = sender;
    this.log = log;
    this.sent = new Set();        // keys already announced and still live
    this.failures = 0;
    this.retryAt = 0;
  }

  get enabled() { return settings(this.cfg).to.length > 0; }

  async tick(snap, t = core.now()) {
    if (!this.enabled) return null;
    const items = due(snap, t, this.cfg);
    const live = new Set(items.map(it => it.key));
    for (const k of this.sent) if (!live.has(k)) this.sent.delete(k);   // answered: forget it
    const fresh = items.filter(it => !this.sent.has(it.key));
    if (!fresh.length || t < this.retryAt) return null;
    const m = message(fresh, this.cfg);
    const results = await Promise.allSettled(settings(this.cfg).to.map(x => this.sender(x, m)));
    const failed = results.filter(r => r.status === "rejected");
    for (const f of failed) this.log("Alert failed: " + (f.reason?.message || f.reason));
    // One destination working is enough; retry only when every one failed.
    if (failed.length === results.length) {
      this.failures++;
      this.retryAt = t + Math.min(300, 5 * 2 ** this.failures);
      return null;
    }
    this.failures = 0;
    for (const it of fresh) this.sent.add(it.key);
    return m;
  }
}

module.exports = { settings, due, message, request, send, Alerts };
