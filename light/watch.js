#!/usr/bin/env node
"use strict";
// Watchwick light — drives a busylight / smart bulb from the agents' state.
//
//   node light/watch.js            watch and update the light (Ctrl+C turns it off)
//   node light/watch.js init       write an example ~/.claude/pulse/light.json
//   node light/watch.js test       show every state for 3 seconds each
//   node light/watch.js status     print the current light state without sending
//   node light/watch.js alerts     set up phone alerts (ntfy) and show the topic to subscribe to
//   node light/watch.js test-alert send one test alert to every alert destination
//
// Options: --config <file>  --parent <pid> (exit, turning the light off, when that
// process ends; the Windows widget uses this when it starts the watcher).
const fs = require("node:fs");
const path = require("node:path");
const core = require("../core/state");
const crypto = require("node:crypto");
const light = require("../core/light");
const alerts = require("../core/alerts");
const qr = require("../core/qr");

const args = process.argv.slice(2);
const opt = name => { const i = args.indexOf(name); return i >= 0 ? args[i + 1] : undefined; };
const cmd = args.find(a => !a.startsWith("--") && a !== opt("--config") && a !== opt("--parent")) || "watch";
const file = path.resolve(opt("--config") || light.CONFIG);
const parent = Number(opt("--parent")) || 0;
const LOCK = path.join(core.ROOT, "light.lock");
const log = msg => console.error(new Date().toLocaleTimeString() + "  " + msg);
const sleep = ms => new Promise(r => setTimeout(r, ms));
const alive = pid => { try { process.kill(pid, 0); return true; } catch (e) { return e.code === "EPERM"; } };

const SAMPLE = { title: "Watchwick test", message: "Alerts work. You'll get one when an agent needs you.",
  priority: "high", kind: "approval", count: 1, agent: "Watchwick", project: "" };

function config() {
  const cfg = light.load(file);
  if (!cfg) throw Error(`No light config at ${file}. Run: node light/watch.js init (lights) or alerts (phone)`);
  const lights = light.targets(cfg), to = alerts.settings(cfg).to;
  if (!lights.length && !to.length) throw Error(`${file} has no lights or alerts. Add a "lights" list or "alerts".`);
  for (const t of lights) light.request(t, light.vars("working", {}, cfg));   // validate early
  for (const t of to) alerts.request(t, SAMPLE);
  return cfg;
}

// One watcher per data folder, so the widget and a terminal never fight over the bulb.
function lock() {
  fs.mkdirSync(core.ROOT, { recursive: true, mode: 0o700 });
  for (let i = 0; i < 2; i++) {
    try { fs.writeFileSync(LOCK, String(process.pid), { flag: "wx", mode: 0o600 }); return true; }
    catch (e) {
      if (e.code !== "EEXIST") throw e;
      const pid = Number(fs.readFileSync(LOCK, "utf8"));
      if (pid && pid !== process.pid && alive(pid)) return false;
      fs.rmSync(LOCK, { force: true });                      // left behind by a crash
    }
  }
  return false;
}
const unlock = () => { try { if (Number(fs.readFileSync(LOCK, "utf8")) === process.pid) fs.rmSync(LOCK); } catch {} };

async function watch() {
  let cfg = config(), mtime = fs.statSync(file).mtimeMs;
  if (!lock()) { log("Another Watchwick light watcher is already running."); return; }
  const lamp = new light.Light(cfg, { log });
  const pager = new alerts.Alerts(cfg, { log });
  let stopping = false;
  const stop = async why => {
    if (stopping) return;
    stopping = true;
    if (light.targets(lamp.cfg).length) {
      log(why + ": turning the light off.");
      try { await lamp.show("idle", core.snapshot(), null, core.now()); } catch {}
    } else log(why + ".");
    unlock();
    process.exit(0);
  };
  for (const sig of ["SIGINT", "SIGTERM", "SIGHUP", "SIGBREAK"]) process.on(sig, () => stop("Stopped"));
  process.on("exit", unlock);
  log(`Watching agents. ${light.targets(cfg).length} light target(s), ${alerts.settings(cfg).to.length} alert destination(s) from ${file}`);
  for (;;) {
    if (parent && !alive(parent)) return stop("The widget closed");
    try {
      const m = fs.statSync(file).mtimeMs;
      if (m !== mtime) {                                    // edited: reload and redraw
        mtime = m;
        try { cfg = config(); lamp.cfg = cfg; lamp.last = null; pager.cfg = cfg; log("Reloaded " + file); }
        catch (e) { log("Keeping the previous config: " + e.message); }
      }
    } catch {}
    const snap = core.snapshot();
    if (light.targets(cfg).length) {
      try {
        const v = await lamp.tick(snap);
        if (v) log(`Light: ${v.state} ${v.on ? v.color : "off"}${v.agent ? "  (" + v.agent + ")" : ""}`);
      } catch (e) { log("Light error: " + e.message); }
    }
    try {
      const m = await pager.tick(snap);
      if (m) log(`Alert sent: ${m.title}`);
    } catch (e) { log("Alert error: " + e.message); }
    await sleep(1000);
  }
}

async function demo() {
  const cfg = config(), lamp = new light.Light(cfg, { log });
  if (!light.targets(cfg).length) throw Error("No lights to test. For phone alerts run: node light/watch.js test-alert");
  for (const name of light.ORDER) {
    const v = await lamp.show(name, { active: 1, count: 1 }, null, core.now());
    log(`${name.padEnd(8)} ${v.on ? v.color : "off"}${v.blink ? " (blink)" : ""}${lamp.last ? "" : "  — a target failed"}`);
    await sleep(3000);
  }
  await lamp.show("idle", {}, null, core.now());
}

function init() {
  if (fs.existsSync(file)) { console.log(`${file} already exists. Edit it, then run: node light/watch.js test`); return; }
  fs.mkdirSync(path.dirname(file), { recursive: true, mode: 0o700 });
  fs.writeFileSync(file, JSON.stringify(light.EXAMPLE, null, 2) + "\n", { mode: 0o600, flag: "wx" });
  console.log(`Wrote ${file}. Delete the targets you don't use, then run: node light/watch.js test`);
}

function status() {
  const cfg = light.load(file) || {};
  const snap = core.snapshot();
  const { name, session } = light.pick(snap, core.now(), cfg);
  console.log(JSON.stringify(light.vars(name, snap, cfg, session), null, 2));
}

// One-step phone alerts: a ntfy topic nobody can guess, added to the config (other settings kept).
function setupAlerts() {
  const cfg = light.load(file) || {};
  const existing = alerts.settings(cfg).to.find(t => t.type === "ntfy");
  let topic = existing?.topic;
  if (!existing) {
    topic = "watchwick-" + crypto.randomBytes(8).toString("hex");
    const prev = cfg.alerts && typeof cfg.alerts === "object" ? cfg.alerts : {};
    cfg.alerts = { after: 60, stuck: true, includeProject: false, ...prev,
      to: [...(Array.isArray(prev.to) ? prev.to : []), { type: "ntfy", topic }] };
    fs.mkdirSync(path.dirname(file), { recursive: true, mode: 0o700 });
    const tmp = file + "." + process.pid + ".tmp";
    fs.writeFileSync(tmp, JSON.stringify(cfg, null, 2) + "\n", { mode: 0o600 });
    fs.renameSync(tmp, file);
  }
  const server = existing?.server || "https://ntfy.sh";
  const link = server.replace(/\/+$/, "") + "/" + topic;
  console.log(existing ? `Phone alerts are already set up in ${file}.` : `Added phone alerts to ${file}.`);
  console.log(`\n1. Install the free ntfy app (Android or iPhone).\n2. Subscribe to the topic:  ${topic}\n   or scan this to open it:\n`);
  console.log(qr.terminal(qr.encode(link)));
  console.log(`\n   ${link}\n\n3. Send a test:  node light/watch.js test-alert`);
  console.log("\nAlerts come from the light watcher, which the Windows widget starts when this file exists:");
  console.log("restart the widget, or run: npm run light");
  console.log("\nAnyone who knows the topic can read these alerts, so keep it to yourself. They name the agent and");
  console.log('say "needs approval" or "looks stuck". Never a prompt or path; the project name only with "includeProject": true.');
}

async function testAlert() {
  const cfg = config(), to = alerts.settings(cfg).to;
  if (!to.length) throw Error("No alert destinations. Run: node light/watch.js alerts");
  const results = await Promise.allSettled(to.map(t => alerts.send(t, SAMPLE)));
  results.forEach((r, i) => log(`${to[i].type.padEnd(8)} ${r.status === "fulfilled" ? "sent" : "failed: " + (r.reason?.message || r.reason)}`));
  if (results.some(r => r.status === "rejected")) process.exitCode = 1;
}

const run = { watch, test: demo, init, status, alerts: setupAlerts, "test-alert": testAlert }[cmd];
if (!run) {
  console.error("Usage: node light/watch.js [watch|init|test|status|alerts|test-alert] [--config file] [--parent pid]");
  process.exitCode = 1;
} else {
  Promise.resolve().then(run).catch(e => { log(e.message); unlock(); process.exitCode = 1; });
}
