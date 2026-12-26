"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs"), os = require("node:os"), path = require("node:path"), http = require("node:http");
const { execFile } = require("node:child_process");
const dir = fs.mkdtempSync(path.join(os.tmpdir(), "watchwick-light-"));
process.env.PULSE_DIR = dir;
process.env.PULSE_NO_CHAIN = "1";
const light = require("../core/light");
const t = 1_000_000;
const snap = (...sessions) => ({ sessions, active: sessions.length, count: sessions.length });
const s = (state, extra = {}) => ({ sessionId: state, provider: "codex", project: "storefront", state, ts: t - 5, ...extra });
test.after(() => fs.rmSync(dir, { recursive: true, force: true }));

test("an approval beats a failure, which beats work; finishes fade", () => {
  const name = x => light.pick(x, t).name;
  assert.equal(name(snap()), "idle");
  assert.equal(name(snap(s("done"))), "done");
  assert.equal(name(snap(s("done", { ts: t - 31 }))), "idle");              // green for 30 s, then off
  assert.equal(name(snap(s("done"), s("thinking"))), "working");
  assert.equal(name(snap(s("tool"), s("error"))), "failed");
  assert.equal(name(snap(s("tool"), s("error", { ts: t - 61 }))), "working"); // red for 60 s
  assert.equal(name(snap(s("error"), s("permission"), s("tool"))), "approval");
  assert.equal(name(snap(s("error"), s("tool", { stuck: "No activity for 6m" }))), "stuck");
  assert.equal(name(snap(s("permission"), s("tool", { stuck: "x" }))), "approval");
  assert.equal(name(snap(s("done", { stuck: "stale flag" }))), "done");      // only a working session is stuck
  assert.equal(light.pick(snap(s("done", { ts: t - 50 })), t, { states: { done: { hold: 120 } } }).name, "done");
});

test("variables carry colour and counts, never the task; project only on request", () => {
  const x = snap(s("permission", { label: "Running rm -rf", name: "secret prompt" }));
  const v = light.vars("approval", x, {}, x.sessions[0]);
  assert.deepEqual([v.r, v.g, v.b, v.hex, v.blink, v.on, v.agent, v.project], [255, 159, 10, "ff9f0a", true, true, "Codex", ""]);
  assert.ok(!JSON.stringify(v).includes("rm -rf") && !JSON.stringify(v).includes("secret"));
  assert.equal(light.vars("approval", x, { includeProject: true }, x.sessions[0]).project, "storefront");
  const off = light.vars("idle", x, {});
  assert.deepEqual([off.on, off.brightness, off.percent], [false, 0, 0]);
  assert.equal(light.vars("working", x, { states: { working: { color: "#123456", brightness: 51 } } }).percent, 20);
});

test("templates keep types for whole placeholders and leave unknown ones alone", () => {
  const v = light.vars("failed", snap(), {});
  assert.deepEqual(light.render({ rgb_color: ["{r}", "{g}", "{b}"], on: "{on}", msg: "is {state} {nope}" }, v),
    { rgb_color: [255, 59, 48], on: true, msg: "is failed {nope}" });
});

test("targets: webhook, WLED and command requests; unsafe ones are refused", () => {
  const v = light.vars("approval", snap(), {});
  const hook = light.request({ url: "http://ha.local:8123/api/webhook/w", headers: { Authorization: "Bearer x" } }, v);
  assert.equal(hook.method, "POST");assert.equal(hook.body.state, "approval");assert.equal(hook.headers.Authorization, "Bearer x");
  const ha = light.request({ url: "http://ha.local/api/services/light/turn_on", body: { entity_id: "light.desk", rgb_color: ["{r}", "{g}", "{b}"] } }, v);
  assert.deepEqual(ha.body.rgb_color, [255, 159, 10]);
  const wled = light.request({ type: "wled", url: "http://wled.local" }, v);
  assert.equal(wled.url, "http://wled.local/json/state");
  assert.deepEqual(wled.body.seg[0], { col: [[255, 159, 10]], fx: 1, sx: 200 });
  assert.deepEqual(light.request({ type: "wled", url: "http://wled.local/" }, light.vars("idle", snap(), {})).body, { on: false });
  assert.deepEqual(light.request({ type: "command", command: ["busylight", "on", "{hex}"] }, v), { command: "busylight", args: ["on", "ff9f0a"] });
  assert.throws(() => light.request({ type: "command", command: "busylight on && del *" }, v));
  assert.throws(() => light.request({ url: "file:///etc/passwd" }, v));
  assert.throws(() => light.request({ type: "laser" }, v));
  assert.deepEqual(light.targets({ url: "http://x.local" }).length, 1);
});

test("the light sends on changes only and backs off from a failing target", async () => {
  const sent = [];
  let fail = false;
  const lamp = new light.Light({ lights: [{ url: "http://x.local" }] },
    { sender: async (_, v) => { if (fail) throw Error("unreachable"); sent.push(v.state); } });
  await lamp.tick(snap(s("tool")), t);
  await lamp.tick(snap(s("thinking")), t + 1);                             // still "working": nothing sent
  await lamp.tick(snap(s("permission")), t + 2);
  assert.deepEqual(sent, ["working", "approval"]);
  fail = true;
  await lamp.tick(snap(s("tool")), t + 3);                                 // fails: retry in 2 s
  fail = false;
  assert.equal(await lamp.tick(snap(s("tool")), t + 4), null);
  await lamp.tick(snap(s("tool")), t + 5);
  assert.deepEqual(sent, ["working", "approval", "working"]);
  const again = new light.Light({ repeatSec: 60, lights: [{}] }, { sender: async (_, v) => sent.push(v.state) });
  await again.tick(snap(), t);await again.tick(snap(), t + 30);await again.tick(snap(), t + 60);
  assert.deepEqual(sent.slice(3), ["idle", "idle"]);
});

test("a real webhook receives the JSON, and the CLI drives it end to end", async () => {
  const got = [];
  const server = http.createServer((req, res) => {
    let body = ""; req.on("data", c => body += c);
    req.on("end", () => { got.push({ url: req.url, body: JSON.parse(body) }); res.end("ok"); });
  });
  await new Promise(r => server.listen(0, "127.0.0.1", r));
  const url = `http://127.0.0.1:${server.address().port}`;
  try {
    await light.send({ url: url + "/hook" }, light.vars("done", snap(), {}));
    assert.deepEqual([got[0].url, got[0].body.state, got[0].body.color], ["/hook", "done", "#30d158"]);
    // An approval on disk, the watcher in a child process, then Ctrl+C-like stop turns the light off.
    fs.mkdirSync(path.join(dir, "sessions.d"), { recursive: true });
    fs.writeFileSync(path.join(dir, "sessions.d", "w"), JSON.stringify({ ...s("permission"), ts: Math.floor(Date.now() / 1000) }));
    const cfg = path.join(dir, "light.json");
    fs.writeFileSync(cfg, JSON.stringify({ lights: [{ url: url + "/cli" }] }));
    const child = execFile(process.execPath, [path.join(__dirname, "..", "light", "watch.js"), "--parent", String(process.pid)],
      { env: { ...process.env, PULSE_DIR: dir } });
    const until = async ok => { for (let i = 0; i < 100 && !ok(); i++) await new Promise(r => setTimeout(r, 50)); };
    await until(() => got.some(g => g.url === "/cli"));
    assert.equal(got.find(g => g.url === "/cli").body.state, "approval");
    assert.ok(fs.existsSync(path.join(dir, "light.lock")));
    const second = await new Promise(r => execFile(process.execPath, [path.join(__dirname, "..", "light", "watch.js")],
      { env: { ...process.env, PULSE_DIR: dir } }, (err, out, errText) => r(errText)));
    assert.match(second, /already running/);                               // one watcher per data folder
    fs.rmSync(path.join(dir, "sessions.d", "w"));
    await until(() => got.filter(g => g.url === "/cli").length >= 2);
    assert.equal(got.filter(g => g.url === "/cli").at(-1).body.state, "idle");
    child.kill();
    await new Promise(r => child.on("exit", r));
  } finally {
    server.close();
  }
});
