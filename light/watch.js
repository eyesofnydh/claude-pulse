#!/usr/bin/env node
"use strict";
// Watchwick light — drives a busylight / smart bulb from the agents' state.
//
//   node light/watch.js            watch and update the light (Ctrl+C turns it off)
//   node light/watch.js init       write an example ~/.claude/pulse/light.json
//   node light/watch.js test       show every state for 3 seconds each
//   node light/watch.js status     print the current light state without sending
//
// Options: --config <file>  --parent <pid> (exit, turning the light off, when that
// process ends; the Windows widget uses this when it starts the watcher).
const fs = require("node:fs");
const path = require("node:path");
const core = require("../core/state");
const light = require("../core/light");

const args = process.argv.slice(2);
const opt = name => { const i = args.indexOf(name); return i >= 0 ? args[i + 1] : undefined; };
const cmd = args.find(a => !a.startsWith("--") && a !== opt("--config") && a !== opt("--parent")) || "watch";
const file = path.resolve(opt("--config") || light.CONFIG);
const parent = Number(opt("--parent")) || 0;
const LOCK = path.join(core.ROOT, "light.lock");
const log = msg => console.error(new Date().toLocaleTimeString() + "  " + msg);
const sleep = ms => new Promise(r => setTimeout(r, ms));
const alive = pid => { try { process.kill(pid, 0); return true; } catch (e) { return e.code === "EPERM"; } };

function config() {
  const cfg = light.load(file);
  if (!cfg) throw Error(`No light config at ${file}. Run: node light/watch.js init`);
  if (!light.targets(cfg).length) throw Error(`${file} has no lights. Add a "lights" list.`);
  for (const t of light.targets(cfg)) light.request(t, light.vars("working", {}, cfg));   // validate early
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
  let stopping = false;
  const stop = async why => {
    if (stopping) return;
    stopping = true;
    log(why + ": turning the light off.");
    try { await lamp.show("idle", core.snapshot(), null, core.now()); } catch {}
    unlock();
    process.exit(0);
  };
  for (const sig of ["SIGINT", "SIGTERM", "SIGHUP", "SIGBREAK"]) process.on(sig, () => stop("Stopped"));
  process.on("exit", unlock);
  log(`Watching agents. ${light.targets(cfg).length} light target(s) from ${file}`);
  for (;;) {
    if (parent && !alive(parent)) return stop("The widget closed");
    try {
      const m = fs.statSync(file).mtimeMs;
      if (m !== mtime) {                                    // edited: reload and redraw
        mtime = m;
        try { cfg = config(); lamp.cfg = cfg; lamp.last = null; log("Reloaded " + file); }
        catch (e) { log("Keeping the previous config: " + e.message); }
      }
    } catch {}
    try {
      const v = await lamp.tick(core.snapshot());
      if (v) log(`Light: ${v.state} ${v.on ? v.color : "off"}${v.agent ? "  (" + v.agent + ")" : ""}`);
    } catch (e) { log("Light error: " + e.message); }
    await sleep(1000);
  }
}

async function demo() {
  const cfg = config(), lamp = new light.Light(cfg, { log });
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

const run = { watch, test: demo, init, status }[cmd];
if (!run) {
  console.error("Usage: node light/watch.js [watch|init|test|status] [--config file] [--parent pid]");
  process.exitCode = 1;
} else {
  Promise.resolve().then(run).catch(e => { log(e.message); unlock(); process.exitCode = 1; });
}
