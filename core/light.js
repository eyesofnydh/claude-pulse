"use strict";
// =============================================================================
// Watchwick — busylight / smart bulb
// -----------------------------------------------------------------------------
// Turns the overall state of every agent into one light: amber (blinking) while an
// approval waits, orange while an agent looks stuck, red after a failure, blue while working, green for a moment after
// a finish, off when idle. The light is driven by "targets" in ~/.claude/pulse/
// light.json: a webhook (Home Assistant, IFTTT, Node-RED...), a WLED strip, or a
// local command for a USB busylight.
//
// What leaves this machine is a fixed state word, a colour and counts. Never a
// prompt, task label or path; the project folder's name only with includeProject.
// =============================================================================
const fs = require("node:fs");
const path = require("node:path");
const { execFile } = require("node:child_process");
const core = require("./state");

const CONFIG = path.join(core.ROOT, "light.json");
const NAMES = { claude: "Claude Code", codex: "Codex", gemini: "Gemini CLI" };

// Ranked: the first that applies wins. hold = seconds a finished state keeps the light.
const ORDER = ["approval", "stuck", "failed", "working", "done", "idle"];
const DEFAULTS = {
  approval: { color: "#ff9f0a", blink: true },
  stuck:    { color: "#ff6a00" },
  failed:   { color: "#ff3b30", hold: 60 },
  working:  { color: "#0a84ff" },
  done:     { color: "#30d158", hold: 30 },
  idle:     { color: "#000000", off: true },
};

function states(cfg = {}) {
  const out = {};
  for (const name of ORDER) out[name] = { ...DEFAULTS[name], ...(cfg.states?.[name] || {}) };
  return out;
}

// The light state for a snapshot (core.snapshot(): visible sessions, effective states).
// Returns the state name and the session that decided it.
function pick(snap, t = core.now(), cfg = {}) {
  const st = states(cfg), sessions = snap?.sessions || [];
  const fresh = (s, name) => t - (s.ts || 0) <= (st[name].hold ?? 30);
  const rules = {
    approval: s => s.state === "permission",
    stuck: s => !!s.stuck && (s.state === "tool" || s.state === "thinking"),
    failed: s => s.state === "error" && fresh(s, "failed"),
    working: s => s.state === "tool" || s.state === "thinking",
    done: s => s.state === "done" && fresh(s, "done"),
  };
  for (const name of ORDER.slice(0, -1)) {
    const hit = sessions.find(rules[name]);
    if (hit) return { name, session: hit };
  }
  return { name: "idle", session: null };
}

function rgb(hex) {
  const m = /^#?([0-9a-f]{6})$/i.exec(String(hex || ""));
  const n = m ? parseInt(m[1], 16) : 0;
  return { r: n >> 16 & 255, g: n >> 8 & 255, b: n & 255, hex: m ? m[1].toLowerCase() : "000000" };
}

// Everything a target template can use, e.g. "{r}" or "{state}".
function vars(name, snap, cfg = {}, session = null) {
  const s = states(cfg)[name];
  const c = rgb(s.color);
  const bright = s.off ? 0 : Math.max(0, Math.min(255, Number(s.brightness ?? cfg.brightness ?? 255) || 0));
  return {
    state: name, on: !s.off, blink: !!s.blink, color: "#" + c.hex, hex: c.hex, r: c.r, g: c.g, b: c.b,
    brightness: bright, percent: Math.round(bright * 100 / 255),
    agent: session ? NAMES[session.provider] || "" : "",
    project: cfg.includeProject && session ? String(session.project || "") : "",
    active: snap?.active || 0, count: snap?.count || 0,
  };
}

// Fill "{key}" placeholders in a JSON-like template. A string that is exactly one
// placeholder takes the value's type ("{r}" -> 255), so JSON bodies get real numbers.
function render(template, v) {
  if (typeof template === "string") {
    const whole = /^\{(\w+)\}$/.exec(template);
    if (whole && Object.hasOwn(v, whole[1])) return v[whole[1]];
    return template.replace(/\{(\w+)\}/g, (all, k) => Object.hasOwn(v, k) ? String(v[k]) : all);
  }
  if (Array.isArray(template)) return template.map(x => render(x, v));
  if (template && typeof template === "object")
    return Object.fromEntries(Object.entries(template).map(([k, x]) => [k, render(x, v)]));
  return template;
}

function targets(cfg = {}) {
  const list = Array.isArray(cfg.lights) ? cfg.lights : typeof cfg.url === "string" ? [{ type: "webhook", ...cfg }] : [];
  return list.filter(x => x && typeof x === "object");
}

function httpUrl(url) {
  const u = new URL(String(url));
  if (!["http:", "https:"].includes(u.protocol)) throw Error("Only http and https URLs are supported");
  return u;
}

// What one target receives for these variables: {url, method, headers, body} or {command, args}.
function request(target, v) {
  const type = target.type || "webhook";
  if (type === "webhook") {
    const body = target.body === undefined ? v : render(target.body, v);
    return { url: httpUrl(render(target.url, v)).href, method: (target.method || "POST").toUpperCase(),
      headers: { "Content-Type": "application/json", ...(target.headers || {}) }, body };
  }
  if (type === "wled") {
    // WLED's JSON API: colour, brightness, and the Blink effect for approvals.
    const base = httpUrl(target.url);
    const body = v.on ? { on: true, bri: v.brightness, seg: [{ col: [[v.r, v.g, v.b]], fx: v.blink ? 1 : 0, sx: 200 }] }
      : { on: false };
    return { url: new URL("json/state", base.href.endsWith("/") ? base : base.href + "/").href,
      method: "POST", headers: { "Content-Type": "application/json" }, body };
  }
  if (type === "command") {
    // An argument list, never a shell string: placeholders can't inject commands.
    if (!Array.isArray(target.command) || !target.command.length || typeof target.command[0] !== "string")
      throw Error('A command target needs "command": ["program", "arg", ...]');
    const [command, ...args] = target.command.map(x => String(render(String(x), v)));
    return { command, args };
  }
  throw Error("Unknown light type: " + type);
}

// Carry out a request() result: run the command, or make the HTTP call.
async function deliver(req, timeout = 4000) {
  if (req.command) {
    await new Promise((resolve, reject) => execFile(req.command, req.args,
      { timeout, windowsHide: true }, err => err ? reject(err) : resolve()));
    return;
  }
  const res = await fetch(req.url, { method: req.method, headers: req.headers,
    body: req.method === "GET" ? undefined : JSON.stringify(req.body), signal: AbortSignal.timeout(timeout) });
  if (!res.ok) throw Error(`${req.method} ${new URL(req.url).host} answered ${res.status}`);
}
const send = (target, v, timeout = 4000) => deliver(request(target, v), timeout);

function load(file = CONFIG) {
  try { return JSON.parse(fs.readFileSync(file, "utf8").replace(/^﻿/, "")); }
  catch (err) { if (err.code === "ENOENT") return null; throw err; }
}

// Sends only when the light state changes (and every repeatSec, if set). A failing
// target is retried with backoff, up to a minute apart, without blocking the others.
class Light {
  constructor(cfg, { sender = send, log = () => {} } = {}) {
    this.cfg = cfg || {};
    this.sender = sender;
    this.log = log;
    this.last = null;        // state name last shown on every target
    this.sentAt = 0;
    this.failures = 0;
    this.retryAt = 0;
  }

  async show(name, snap, session, t) {
    const v = vars(name, snap, this.cfg, session);
    const results = await Promise.allSettled(targets(this.cfg).map(x => this.sender(x, v)));
    const failed = results.filter(r => r.status === "rejected");
    for (const f of failed) this.log("Light target failed: " + (f.reason?.message || f.reason));
    if (failed.length) {
      this.failures++;
      this.retryAt = t + Math.min(60, 2 ** this.failures);
      this.last = null;      // try the whole state again after the backoff
    } else {
      this.failures = 0;
      this.last = name;
      this.sentAt = t;
    }
    return v;
  }

  async tick(snap, t = core.now()) {
    const { name, session } = pick(snap, t, this.cfg);
    const repeat = Number(this.cfg.repeatSec) > 0 && t - this.sentAt >= Number(this.cfg.repeatSec);
    if ((name === this.last && !repeat) || t < this.retryAt) return null;
    return this.show(name, snap, session, t);
  }
}

const EXAMPLE = {
  "//": "Watchwick light. Keep the targets you use. Docs: README.md, section Busylight and smart bulbs.",
  includeProject: false,
  brightness: 255,
  lights: [
    { type: "webhook", url: "http://homeassistant.local:8123/api/webhook/watchwick" },
    { type: "wled", url: "http://wled.local" },
    { type: "command", command: ["busylight", "on", "{hex}"] },
  ],
  states: {
    approval: { color: "#ff9f0a", blink: true },
    stuck: { color: "#ff6a00" },
    failed: { color: "#ff3b30", hold: 60 },
    working: { color: "#0a84ff" },
    done: { color: "#30d158", hold: 30 },
    idle: { off: true },
  },
};

module.exports = { CONFIG, ORDER, DEFAULTS, EXAMPLE, states, pick, vars, render, targets, httpUrl, request, send, deliver, load, Light };
